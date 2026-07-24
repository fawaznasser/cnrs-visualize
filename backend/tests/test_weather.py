from datetime import datetime, timezone

import numpy as np
import xarray as xr

from app.risico.weather import (
    normalize_weather_dataset,
    radiation_to_watts_per_square_meter,
    relative_humidity_from_dewpoint,
    validate_weather,
    wind_direction_from,
    wind_speed,
)


def test_weather_formulas():
    assert np.isclose(relative_humidity_from_dewpoint(20.0, 20.0), 100.0)
    assert np.isclose(wind_speed(3.0, 4.0), 5.0)
    assert np.isclose(wind_direction_from(0.0, -1.0), 0.0)
    assert np.isclose(radiation_to_watts_per_square_meter(3600.0, "J m**-2", 3600), 1.0)


def test_normalizes_required_weather_fields():
    times = np.array(["2026-07-16T00:00", "2026-07-16T03:00"], dtype="datetime64[m]")
    coordinates = {"time": times, "lat": [33.5, 34.0], "lon": [35.2, 36.0]}
    shape = (2, 2, 2)
    dataset = xr.Dataset(
        {
            "t2m": xr.DataArray(np.full(shape, 293.15), coords=coordinates, dims=("time", "lat", "lon"), attrs={"units": "K"}),
            "d2m": xr.DataArray(np.full(shape, 283.15), coords=coordinates, dims=("time", "lat", "lon"), attrs={"units": "K"}),
            "u10": xr.DataArray(np.full(shape, 3.0), coords=coordinates, dims=("time", "lat", "lon"), attrs={"units": "m s-1"}),
            "v10": xr.DataArray(np.full(shape, 4.0), coords=coordinates, dims=("time", "lat", "lon"), attrs={"units": "m s-1"}),
            "tp": xr.DataArray(np.full(shape, 0.001), coords=coordinates, dims=("time", "lat", "lon"), attrs={"units": "m"}),
        }
    )
    normalized = normalize_weather_dataset(
        dataset,
        model_run_time=datetime(2026, 7, 16, tzinfo=timezone.utc),
        provider="fixture",
        product="fixture",
    )
    assert np.allclose(normalized["temperature_2m"], 20.0)
    assert np.allclose(normalized["wind_speed_10m"], 5.0)
    assert np.allclose(normalized["total_precipitation"], 1.0)
    assert all(check["status"] == "green" for check in validate_weather(normalized))
