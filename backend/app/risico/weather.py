from datetime import datetime
from typing import Iterable

import numpy as np
import xarray as xr

from app.risico.errors import ErrorCategory, PipelineError


VARIABLE_ALIASES = {
    "temperature_2m": ("temperature_2m", "t2m", "2t", "TMP_2maboveground"),
    "dewpoint_2m": ("dewpoint_2m", "d2m", "2d", "DPT_2maboveground"),
    "relative_humidity_2m": ("relative_humidity_2m", "rh2m", "2r", "RH_2maboveground"),
    "u_wind_10m": ("u_wind_10m", "u10", "10u", "UGRD_10maboveground"),
    "v_wind_10m": ("v_wind_10m", "v10", "10v", "VGRD_10maboveground"),
    "wind_gust": ("wind_gust", "gust", "10fg", "GUST_surface"),
    "total_precipitation": ("total_precipitation", "tp", "APCP_surface"),
    "surface_solar_radiation": ("surface_solar_radiation", "ssrd", "DSWRF_surface"),
    "surface_pressure": ("surface_pressure", "sp", "PRES_surface"),
    "total_cloud_cover": ("total_cloud_cover", "tcc", "TCDC_entireatmosphere"),
    "snowfall": ("snowfall", "sf", "ASNOW_surface"),
}


def kelvin_to_celsius(values):
    return values - 273.15


def relative_humidity_from_dewpoint(temperature_c, dewpoint_c):
    temperature = np.asarray(temperature_c, dtype="float64")
    dewpoint = np.asarray(dewpoint_c, dtype="float64")
    exponent_dewpoint = (17.625 * dewpoint) / (243.04 + dewpoint)
    exponent_temperature = (17.625 * temperature) / (243.04 + temperature)
    humidity = 100.0 * np.exp(exponent_dewpoint - exponent_temperature)
    return np.clip(humidity, 0.0, 100.0)


def wind_speed(u_component, v_component):
    return np.hypot(u_component, v_component)


def wind_direction_from(u_component, v_component):
    direction = (270.0 - np.degrees(np.arctan2(v_component, u_component))) % 360.0
    calm = np.isclose(wind_speed(u_component, v_component), 0.0)
    return np.where(calm, np.nan, direction)


def precipitation_to_mm(values, unit: str):
    normalized = unit.strip().lower().replace(" ", "")
    if normalized in {"m", "metre", "meter", "mofwater"}:
        return values * 1000.0
    if normalized in {"kgm-2", "kg/m2", "mm", "millimeter", "millimetre"}:
        return values
    raise PipelineError(ErrorCategory.UNIT_CONVERSION_FAILED, f"Unsupported precipitation unit: {unit}")


def radiation_to_watts_per_square_meter(values, unit: str, interval_seconds: int | None):
    normalized = unit.strip().lower().replace(" ", "").replace("**", "")
    if normalized in {"w/m2", "wm-2", "wattm-2"}:
        return values
    if normalized in {"j/m2", "jm-2"} and interval_seconds:
        return values / interval_seconds
    raise PipelineError(ErrorCategory.UNIT_CONVERSION_FAILED, f"Unsupported radiation unit: {unit}")


def _time_interval_seconds(array: xr.DataArray, time_dimension: str = "time") -> xr.DataArray:
    if time_dimension not in array.dims:
        default = float(array.attrs.get("interval_seconds", 3600))
        return xr.DataArray(default)
    times = np.asarray(array[time_dimension].values)
    if len(times) < 2:
        default = float(array.attrs.get("interval_seconds", 3600))
        return xr.DataArray(
            [default],
            coords={time_dimension: array[time_dimension]},
            dims=(time_dimension,),
        )
    differences = np.diff(times) / np.timedelta64(1, "s")
    if np.any(differences <= 0):
        raise PipelineError(
            ErrorCategory.MISSING_FORECAST_STEPS,
            "Accumulated weather fields require strictly increasing forecast times",
        )
    intervals = np.concatenate(([differences[0]], differences)).astype("float64")
    return xr.DataArray(
        intervals,
        coords={time_dimension: array[time_dimension]},
        dims=(time_dimension,),
    )


def deaccumulate_forecast_field(
    array: xr.DataArray,
    *,
    time_dimension: str = "time",
) -> xr.DataArray:
    """Convert a forecast accumulation into per-step amounts.

    A negative difference indicates that the provider reset the accumulation;
    in that case the current value is already the amount since the reset.
    """
    if time_dimension not in array.dims or array.sizes[time_dimension] < 2:
        return array.copy()
    first = array.isel({time_dimension: slice(0, 1)})
    differences = array.diff(time_dimension)
    current = array.isel({time_dimension: slice(1, None)})
    differences = differences.assign_coords(
        {time_dimension: current[time_dimension]}
    )
    increments = xr.where(differences >= 0, differences, current)
    result = xr.concat([first, increments], dim=time_dimension)
    result = result.assign_coords({time_dimension: array[time_dimension]})
    result.attrs = dict(array.attrs)
    result.attrs["accumulation_processing"] = "deaccumulated_to_interval"
    return result


def _is_accumulated(array: xr.DataArray) -> bool:
    return str(array.attrs.get("GRIB_stepType", "")).strip().lower() == "accum"


def accumulated_precipitation(
    precipitation: xr.DataArray,
    window_hours: int,
    *,
    time_dimension: str = "time",
) -> xr.DataArray:
    if time_dimension not in precipitation.dims:
        raise PipelineError(ErrorCategory.MISSING_FORECAST_STEPS, f"Missing {time_dimension} dimension")
    times = precipitation[time_dimension].values
    if len(times) < 2:
        raise PipelineError(ErrorCategory.MISSING_FORECAST_STEPS, "At least two forecast steps are required")
    step_hours = float((times[1] - times[0]) / np.timedelta64(1, "h"))
    if step_hours <= 0:
        raise PipelineError(ErrorCategory.MISSING_FORECAST_STEPS, "Forecast times are not increasing")
    periods = max(1, int(round(window_hours / step_hours)))
    return precipitation.rolling({time_dimension: periods}, min_periods=1).sum()


def _find_variable(dataset: xr.Dataset, canonical_name: str) -> xr.DataArray | None:
    for candidate in VARIABLE_ALIASES[canonical_name]:
        if candidate in dataset:
            return dataset[candidate]
    return None


def _temperature_celsius(array: xr.DataArray) -> xr.DataArray:
    unit = str(array.attrs.get("units", "")).lower()
    if unit in {"k", "kelvin"} or float(array.mean(skipna=True)) > 150:
        converted = array - 273.15
        converted.attrs = dict(array.attrs)
        converted.attrs["original_units"] = str(array.attrs.get("units", "K"))
        converted.attrs["units"] = "degC"
        return converted
    return array


def normalize_weather_dataset(
    dataset: xr.Dataset,
    *,
    model_run_time: datetime,
    provider: str,
    product: str,
) -> xr.Dataset:
    if model_run_time.tzinfo is None or model_run_time.utcoffset() is None:
        raise ValueError("model_run_time must be timezone-aware")

    output = xr.Dataset(attrs={
        "source_provider": provider,
        "source_product": product,
        "model_run_time": model_run_time.isoformat(),
    })

    temperature = _find_variable(dataset, "temperature_2m")
    dewpoint = _find_variable(dataset, "dewpoint_2m")
    humidity = _find_variable(dataset, "relative_humidity_2m")
    u_wind = _find_variable(dataset, "u_wind_10m")
    v_wind = _find_variable(dataset, "v_wind_10m")

    if temperature is None or u_wind is None or v_wind is None:
        raise PipelineError(
            ErrorCategory.MISSING_FORECAST_STEPS,
            "Mandatory temperature and 10 m wind components are missing",
        )

    output["temperature_2m"] = _temperature_celsius(temperature)
    output["temperature_2m"].attrs["original_variable_name"] = temperature.name or "temperature_2m"
    if humidity is not None:
        output["relative_humidity_2m"] = humidity.clip(0, 100)
        output["relative_humidity_2m"].attrs["original_variable_name"] = humidity.name or "relative_humidity_2m"
        output["relative_humidity_2m"].attrs["original_units"] = str(humidity.attrs.get("units", "%"))
        output["relative_humidity_2m"].attrs["units"] = "%"
    elif dewpoint is not None:
        temperature_c = output["temperature_2m"]
        dewpoint_c = _temperature_celsius(dewpoint)
        output["dewpoint_2m"] = dewpoint_c
        output["dewpoint_2m"].attrs["original_variable_name"] = dewpoint.name or "dewpoint_2m"
        output["relative_humidity_2m"] = xr.apply_ufunc(
            relative_humidity_from_dewpoint,
            temperature_c,
            dewpoint_c,
        )
        output["relative_humidity_2m"].attrs["units"] = "%"
        output["relative_humidity_2m"].attrs["original_variable_name"] = "derived_from_temperature_and_dewpoint"
        output["relative_humidity_2m"].attrs["original_units"] = "%"
    else:
        raise PipelineError(
            ErrorCategory.MISSING_FORECAST_STEPS,
            "Relative humidity cannot be calculated without humidity or dew point",
        )

    output["u_wind_10m"] = u_wind
    output["v_wind_10m"] = v_wind
    output["u_wind_10m"].attrs["original_variable_name"] = u_wind.name or "u_wind_10m"
    output["v_wind_10m"].attrs["original_variable_name"] = v_wind.name or "v_wind_10m"
    output["wind_speed_10m"] = xr.apply_ufunc(wind_speed, u_wind, v_wind)
    output["wind_speed_10m"].attrs["units"] = "m s-1"
    output["wind_speed_10m"].attrs["original_variable_name"] = "derived_from_u_v_wind"
    output["wind_speed_10m"].attrs["original_units"] = "m s-1"
    output["wind_direction_10m"] = xr.apply_ufunc(wind_direction_from, u_wind, v_wind)
    output["wind_direction_10m"].attrs["units"] = "degree"
    output["wind_direction_10m"].attrs["original_variable_name"] = "derived_from_u_v_wind"
    output["wind_direction_10m"].attrs["original_units"] = "degree"

    for canonical in (
        "wind_gust",
        "surface_pressure",
        "total_cloud_cover",
        "snowfall",
    ):
        source = _find_variable(dataset, canonical)
        if source is not None:
            output[canonical] = source
            output[canonical].attrs["original_variable_name"] = source.name or canonical
            output[canonical].attrs["original_units"] = str(source.attrs.get("units", "unknown"))

    precipitation = _find_variable(dataset, "total_precipitation")
    if precipitation is not None:
        unit = str(precipitation.attrs.get("units", "mm"))
        interval_precipitation = (
            deaccumulate_forecast_field(precipitation)
            if _is_accumulated(precipitation)
            else precipitation
        )
        output["total_precipitation"] = precipitation_to_mm(
            interval_precipitation,
            unit,
        )
        output["total_precipitation"].attrs["original_variable_name"] = precipitation.name or "total_precipitation"
        output["total_precipitation"].attrs["original_units"] = unit
        output["total_precipitation"].attrs["units"] = "mm"
        output["total_precipitation"].attrs["accumulation_processing"] = (
            interval_precipitation.attrs.get("accumulation_processing", "source_interval")
        )

    radiation = _find_variable(dataset, "surface_solar_radiation")
    if radiation is not None:
        unit = str(radiation.attrs.get("units", "W m-2"))
        interval_radiation = (
            deaccumulate_forecast_field(radiation)
            if _is_accumulated(radiation)
            else radiation
        )
        normalized_unit = unit.strip().lower().replace(" ", "").replace("**", "")
        if normalized_unit in {"j/m2", "jm-2"} and _is_accumulated(radiation):
            converted_radiation = interval_radiation / _time_interval_seconds(radiation)
        else:
            interval_seconds = int(radiation.attrs.get("interval_seconds", 3600))
            converted_radiation = radiation_to_watts_per_square_meter(
                interval_radiation,
                unit,
                interval_seconds,
            )
        output["surface_solar_radiation"] = converted_radiation
        output["surface_solar_radiation"].attrs["original_variable_name"] = radiation.name or "surface_solar_radiation"
        output["surface_solar_radiation"].attrs["original_units"] = unit
        output["surface_solar_radiation"].attrs["units"] = "W m-2"
        output["surface_solar_radiation"].attrs["accumulation_processing"] = (
            interval_radiation.attrs.get("accumulation_processing", "source_interval")
        )

    snowfall = output.get("snowfall")
    if snowfall is not None and _is_accumulated(snowfall):
        output["snowfall"] = deaccumulate_forecast_field(snowfall)
        output["snowfall"].attrs["original_variable_name"] = snowfall.attrs.get(
            "original_variable_name",
            snowfall.name or "snowfall",
        )
        output["snowfall"].attrs["original_units"] = snowfall.attrs.get(
            "original_units",
            snowfall.attrs.get("units", "unknown"),
        )

    return output


def validate_weather(dataset: xr.Dataset, expected_times: Iterable[np.datetime64] | None = None) -> list[dict]:
    checks: list[dict] = []

    def range_check(name: str, minimum: float, maximum: float) -> None:
        if name not in dataset:
            checks.append({"name": name, "status": "red", "message": "Variable missing"})
            return
        values = np.asarray(dataset[name].values)
        invalid = int(np.count_nonzero(np.isfinite(values) & ((values < minimum) | (values > maximum))))
        checks.append({
            "name": name,
            "status": "green" if invalid == 0 else "red",
            "message": "Physical range valid" if invalid == 0 else f"{invalid} values outside physical range",
        })

    range_check("temperature_2m", -90, 65)
    range_check("relative_humidity_2m", 0, 100)
    range_check("wind_speed_10m", 0, 150)
    if "total_precipitation" in dataset:
        range_check("total_precipitation", 0, 5000)
    if "surface_solar_radiation" in dataset:
        range_check("surface_solar_radiation", 0, 1600)

    if "time" in dataset.coords:
        times = np.asarray(dataset["time"].values)
        monotonic = bool(np.all(np.diff(times) > np.timedelta64(0, "ns"))) if len(times) > 1 else True
        duplicate_count = int(len(times) - len(np.unique(times)))
        checks.append({
            "name": "forecast_times",
            "status": "green" if monotonic and duplicate_count == 0 else "red",
            "message": "Forecast times complete and ordered" if monotonic and duplicate_count == 0 else "Duplicate or non-monotonic times",
            "duplicate_count": duplicate_count,
        })
        if expected_times is not None:
            missing = sorted(set(expected_times) - set(times))
            checks.append({
                "name": "expected_forecast_steps",
                "status": "green" if not missing else "yellow",
                "message": "All expected forecast steps are present" if not missing else f"{len(missing)} steps missing",
                "missing_count": len(missing),
            })
    return checks
