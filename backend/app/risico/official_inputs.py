from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import numpy as np
import rasterio
import xarray as xr
import yaml
from rasterio.merge import merge
from rasterio.transform import xy
from rasterio.features import geometry_mask
from rasterio.warp import Resampling, reproject, transform_geom

from app.risico.errors import ErrorCategory, PipelineError
from app.risico.fuel import load_fuel_mapping, map_land_cover


@dataclass(frozen=True)
class OfficialStaticInputs:
    cells_path: Path
    grid_path: Path
    vegetation_path: Path
    cell_count: int


def resolve_state_prefix(
    *,
    data_root: Path,
    fuel_profile: str,
    run_key: str,
    mode: str,
) -> Path:
    """Keep unvalidated forecast states out of operational model cycles."""
    if mode == "cold_start":
        return (
            data_root
            / "state"
            / "risico-cold-start"
            / fuel_profile
            / run_key
            / "state0RISICO_"
        )
    if mode == "forecast_chain_experimental":
        return (
            data_root
            / "state"
            / "risico-experimental"
            / fuel_profile
            / "state0RISICO_"
        )
    raise PipelineError(
        ErrorCategory.CONFIGURATION_ERROR,
        f"Unsupported RISICO warm-state mode: {mode}",
    )


def mosaic_tiles(
    paths: list[Path],
    destination: Path,
    *,
    bounds: tuple[float, float, float, float] | None = None,
    resolution: float | None = None,
    resampling: Resampling = Resampling.nearest,
) -> Path:
    sources = [rasterio.open(path) for path in paths]
    try:
        data, transform = merge(
            sources,
            bounds=bounds,
            res=resolution,
            resampling=resampling,
        )
        profile = sources[0].profile.copy()
        profile.update(
            height=data.shape[1],
            width=data.shape[2],
            transform=transform,
            count=data.shape[0],
            compress="deflate",
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(destination, "w", **profile) as target:
            target.write(data)
    finally:
        for source in sources:
            source.close()
    return destination


def _read_aligned(source_path: Path, reference: rasterio.DatasetReader) -> np.ndarray:
    destination = np.full(
        (reference.height, reference.width),
        reference.nodata if reference.nodata is not None else -9999,
        dtype="float32",
    )
    with rasterio.open(source_path) as source:
        reproject(
            source=rasterio.band(source, 1),
            destination=destination,
            src_transform=source.transform,
            src_crs=source.crs,
            dst_transform=reference.transform,
            dst_crs=reference.crs,
            dst_nodata=-9999,
            resampling=Resampling.nearest,
        )
    return destination


def build_official_static_inputs(
    *,
    slope_path: Path,
    aspect_path: Path,
    land_cover_path: Path,
    fuel_mapping_path: Path,
    vegetation_path: Path,
    output_directory: Path,
    boundary_features: list[dict] | None = None,
    derived_fuel_map_path: Path | None = None,
) -> OfficialStaticInputs:
    if not vegetation_path.exists():
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "The configured RISICO vegetation parameter table does not exist",
        )
    mappings = load_fuel_mapping(fuel_mapping_path)
    output_directory.mkdir(parents=True, exist_ok=True)
    cells_path = output_directory / "risico-cells.txt"
    grid_path = output_directory / "risico-grid.txt"

    # RISICO writes its cell values back to the regular grid described below.
    # Use the geographic land-cover grid for that contract. Using the projected
    # UTM terrain grid and only transforming cell centres to lon/lat rotates the
    # lattice relative to the output grid and creates diagonal NoData seams.
    with rasterio.open(land_cover_path) as grid_source:
        if grid_source.crs is None:
            raise PipelineError(
                ErrorCategory.CRS_TRANSFORM_FAILED,
                "Land-cover raster has no CRS",
            )
        slope = _read_aligned(slope_path, grid_source)
        aspect = _read_aligned(aspect_path, grid_source)
        land_cover = grid_source.read(1).astype("int32")
        fuel_classes = map_land_cover(land_cover, mappings)
        using_derived_fuels = derived_fuel_map_path is not None
        if derived_fuel_map_path is not None:
            with rasterio.open(derived_fuel_map_path) as derived:
                if (
                    derived.crs != grid_source.crs
                    or derived.transform != grid_source.transform
                    or derived.width != grid_source.width
                    or derived.height != grid_source.height
                ):
                    raise PipelineError(
                        ErrorCategory.CONFIGURATION_ERROR,
                        "Derived fuel map must exactly match the land-cover grid",
                    )
                codes = derived.read(1)
                labels = {
                    int(key.removeprefix("class_")): value
                    for key, value in derived.tags(1).items()
                    if key.startswith("class_")
                }
                fuel_classes = np.full(codes.shape, None, dtype=object)
                for code, label in labels.items():
                    if code > 0 and label != "NON_FUEL":
                        fuel_classes[codes == code] = label
        terrain = (
            np.isfinite(slope)
            & np.isfinite(aspect)
            & (slope > -9998)
            & (aspect > -9998)
            & (land_cover > 0)
        )
        if not using_derived_fuels:
            encountered = {int(value) for value in np.unique(land_cover[terrain])}
            missing_definitions = sorted(encountered - set(mappings))
            if missing_definitions:
                raise PipelineError(
                    ErrorCategory.CONFIGURATION_ERROR,
                    "WorldCover classes are absent from the RISICO crosswalk: "
                    + ", ".join(map(str, missing_definitions)),
                )
        excluded_classes = {
            source_class
            for source_class, mapping in mappings.items()
            if mapping.risico_fuel_class is None
            and mapping.validation_status.startswith("excluded_")
        }
        if not using_derived_fuels:
            unresolved = terrain & (fuel_classes == None) & ~np.isin(  # noqa: E711
                land_cover, list(excluded_classes)
            )
            if np.any(unresolved):
                classes = sorted(int(value) for value in np.unique(land_cover[unresolved]))
                raise PipelineError(
                    ErrorCategory.CONFIGURATION_ERROR,
                    "WorldCover classes lack a RISICO fuel assignment or explicit exclusion: "
                    + ", ".join(map(str, classes)),
                )
        valid_terrain = terrain & (fuel_classes != None)  # noqa: E711
        if boundary_features:
            geometries = [
                transform_geom("EPSG:4326", grid_source.crs, feature["geometry"])
                for feature in boundary_features
                if feature.get("geometry")
            ]
            if not geometries:
                raise PipelineError(
                    ErrorCategory.CONFIGURATION_ERROR,
                    "The Lebanon boundary source contains no usable geometries",
                )
            country_mask = geometry_mask(
                geometries,
                out_shape=(grid_source.height, grid_source.width),
                transform=grid_source.transform,
                invert=True,
                all_touched=False,
            )
            valid_terrain &= country_mask
        if not np.any(valid_terrain):
            raise PipelineError(
                ErrorCategory.CONFIGURATION_ERROR,
                "The RISICO fuel crosswalk produced no combustible cells",
            )
        rows, cols = np.where(valid_terrain)
        xs, ys = xy(grid_source.transform, rows, cols, offset="center")
        if not grid_source.crs.is_geographic:
            from pyproj import Transformer

            transformer = Transformer.from_crs(
                grid_source.crs, "EPSG:4326", always_xy=True
            )
            xs, ys = transformer.transform(xs, ys)

        with cells_path.open("w", encoding="ascii", newline="\n") as target:
            target.write("# lon lat slope_degrees aspect_degrees vegetation_id\n")
            for row, col, lon, lat in zip(rows, cols, xs, ys):
                target.write(
                    f"{lon:.7f} {lat:.7f} {float(slope[row, col]):.4f} "
                    f"{float(aspect[row, col]):.4f} {fuel_classes[row, col]}\n"
                )

        bounds = grid_source.bounds
        if grid_source.crs.is_geographic:
            min_lon, min_lat, max_lon, max_lat = (
                bounds.left,
                bounds.bottom,
                bounds.right,
                bounds.top,
            )
        else:
            from pyproj import Transformer

            transformer = Transformer.from_crs(
                grid_source.crs, "EPSG:4326", always_xy=True
            )
            corners = [
                transformer.transform(bounds.left, bounds.bottom),
                transformer.transform(bounds.right, bounds.top),
            ]
            min_lon, min_lat = corners[0]
            max_lon, max_lat = corners[1]
        grid_path.write_text(
            "\n".join(
                (
                    f"GRIDNROWS={grid_source.height}",
                    f"GRIDNCOLS={grid_source.width}",
                    f"MINLAT={min_lat}",
                    f"MINLON={min_lon}",
                    f"MAXLAT={max_lat}",
                    f"MAXLON={max_lon}",
                    "",
                )
            ),
            encoding="ascii",
        )
    return OfficialStaticInputs(
        cells_path=cells_path,
        grid_path=grid_path,
        vegetation_path=vegetation_path,
        cell_count=len(rows),
    )


def write_official_config(
    *,
    static: OfficialStaticInputs,
    ppf_path: Path | None = None,
    state_prefix: Path,
    output_directory: Path,
    config_path: Path,
    output_variables: tuple[str, ...],
    model_version: str = "v2025",
    warm_state_hour: int = 0,
    warm_state_lag_days: int = 1,
    weather_spatial_sampling: Literal["nearest", "bilinear"] = "nearest",
) -> Path:
    if model_version not in {"legacy", "v2023", "v2025"}:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            f"Unsupported RISICO model version: {model_version}",
        )
    if not 0 <= warm_state_hour <= 23:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "RISICO warm_state_hour must be a UTC clock hour from 0 through 23",
        )
    if warm_state_lag_days < 1:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "RISICO warm_state_lag_days must be at least one day",
        )
    if weather_spatial_sampling not in {"nearest", "bilinear"}:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "RISICO weather spatial sampling must be nearest or bilinear",
        )
    output_directory.mkdir(parents=True, exist_ok=True)
    state_prefix.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "models": [
            {
                "type": "RISICO",
                "model_name": "RISICO2023_LEBANON",
                "cells_file_path": str(static.cells_path),
                "vegetation_file": str(static.vegetation_path),
                "warm_state_path": str(state_prefix),
                "warm_state_hour": warm_state_hour,
                "warm_state_lag_days": warm_state_lag_days,
                "ppf_file": str(ppf_path) if ppf_path else None,
                "output_types": [
                    {
                        "internal_name": "RISICO2023_LEBANON",
                        "name": "RISICO2023_LEBANON",
                        "path": str(output_directory),
                        "grid_path": str(static.grid_path),
                        "format": "NETCDF",
                        "variables": [
                            {
                                "internal_name": variable,
                                "name": variable,
                                "cluster_mode": "Max",
                                "precision": 0,
                            }
                            for variable in output_variables
                        ],
                    }
                ],
                "output_time_resolution": 1,
                "model_version": model_version,
            }
        ],
        "palettes": {},
        "netcdf_input_configuration": {
            "lat_name": "latitude",
            "lon_name": "longitude",
            "time_name": "time",
            "coords_dims": None,
            "time_units": None,
            "spatial_sampling": weather_spatial_sampling,
            "variable_map": [
                {"internal_name": "T", "name": "temperature_2m", "offset": 0},
                {"internal_name": "H", "name": "relative_humidity_2m", "offset": 0},
                {"internal_name": "U", "name": "u_wind_10m", "offset": 0},
                {"internal_name": "V", "name": "v_wind_10m", "offset": 0},
                {"internal_name": "P", "name": "total_precipitation", "offset": 0},
                {"internal_name": "SNOW", "name": "snow_depth_cm", "offset": 0},
                {"internal_name": "NDVI", "name": "ndvi", "offset": 0},
                {"internal_name": "NDWI", "name": "ndwi", "offset": 0},
                {"internal_name": "M", "name": "msi", "offset": 0},
            ],
        },
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        yaml.safe_dump(document, sort_keys=False),
        encoding="utf-8",
    )
    return config_path


def _target_grid_coordinates(grid_path: Path) -> tuple[np.ndarray, np.ndarray]:
    with rasterio.open(grid_path) as grid:
        if grid.crs is None or not grid.crs.is_geographic:
            raise PipelineError(
                ErrorCategory.CRS_TRANSFORM_FAILED,
                "RISICO weather interpolation requires a geographic target grid",
            )
        columns = np.arange(grid.width)
        rows = np.arange(grid.height)
        longitudes = np.asarray(
            xy(grid.transform, np.zeros_like(columns), columns, offset="center")[0],
            dtype="float32",
        )
        latitudes = np.asarray(
            xy(grid.transform, rows, np.zeros_like(rows), offset="center")[1],
            dtype="float32",
        )
    return latitudes, longitudes


def _interpolate_weather_to_grid(
    dataset: xr.Dataset,
    grid_path: Path,
) -> xr.Dataset:
    target_latitudes, target_longitudes = _target_grid_coordinates(grid_path)
    latitude = dataset["latitude"]
    longitude = dataset["longitude"]
    if latitude.ndim == 2 and longitude.ndim == 2:
        expected_longitude, expected_latitude = np.meshgrid(
            target_longitudes,
            target_latitudes,
        )
        coordinates_match = (
            latitude.shape == expected_latitude.shape
            and longitude.shape == expected_longitude.shape
            and np.allclose(latitude.values, expected_latitude, atol=1e-6)
            and np.allclose(longitude.values, expected_longitude, atol=1e-6)
        )
        if not coordinates_match:
            latitude_dimensions = latitude.dims
            longitude_dimensions = longitude.dims
            if (
                len(latitude_dimensions) != 2
                or latitude_dimensions != longitude_dimensions
            ):
                raise PipelineError(
                    ErrorCategory.CRS_TRANSFORM_FAILED,
                    "Stored RISICO weather coordinates are not a regular grid",
                )
            y_dimension, x_dimension = latitude_dimensions
            latitude_values = np.asarray(latitude.values, dtype="float64")
            longitude_values = np.asarray(longitude.values, dtype="float64")
            latitude_axis = latitude_values[:, 0]
            longitude_axis = longitude_values[0, :]
            rectilinear = (
                np.allclose(
                    latitude_values,
                    latitude_axis[:, None],
                    atol=1e-6,
                    equal_nan=False,
                )
                and np.allclose(
                    longitude_values,
                    longitude_axis[None, :],
                    atol=1e-6,
                    equal_nan=False,
                )
            )
            if not rectilinear:
                raise PipelineError(
                    ErrorCategory.CRS_TRANSFORM_FAILED,
                    "Curvilinear RISICO weather grids require an explicit regridding method",
                )
            dataset = dataset.drop_vars(["latitude", "longitude"])
            dataset = dataset.rename(
                {
                    y_dimension: "latitude",
                    x_dimension: "longitude",
                }
            )
            dataset = dataset.assign_coords(
                latitude=("latitude", latitude_axis),
                longitude=("longitude", longitude_axis),
            )
            latitude = dataset["latitude"]
            longitude = dataset["longitude"]
        else:
            aligned = dataset.copy()
            aligned.attrs["risico_spatial_interpolation"] = "already_aligned"
            aligned.attrs["risico_target_grid"] = str(grid_path)
            aligned.attrs["risico_target_grid_shape"] = (
                f"{len(target_latitudes)}x{len(target_longitudes)}"
            )
            return aligned
    if latitude.ndim != 1 or longitude.ndim != 1:
        raise PipelineError(
            ErrorCategory.CRS_TRANSFORM_FAILED,
            "RISICO weather interpolation requires one-dimensional latitude/longitude coordinates",
        )

    source = dataset.sortby("latitude").sortby("longitude")
    latitude_values = np.asarray(source["latitude"].values, dtype="float64")
    longitude_values = np.asarray(source["longitude"].values, dtype="float64")
    latitude_margin = float(np.median(np.diff(latitude_values))) if len(latitude_values) > 1 else 0.0
    longitude_margin = float(np.median(np.diff(longitude_values))) if len(longitude_values) > 1 else 0.0
    source = source.sel(
        latitude=slice(
            float(target_latitudes.min()) - latitude_margin,
            float(target_latitudes.max()) + latitude_margin,
        ),
        longitude=slice(
            float(target_longitudes.min()) - longitude_margin,
            float(target_longitudes.max()) + longitude_margin,
        ),
    )
    source_latitudes = np.asarray(source["latitude"].values, dtype="float64")
    source_longitudes = np.asarray(source["longitude"].values, dtype="float64")
    if len(source_latitudes) < 2 or len(source_longitudes) < 2:
        raise PipelineError(
            ErrorCategory.MISSING_FORECAST_STEPS,
            "The weather source does not contain enough grid cells for bilinear interpolation",
        )

    latitude_upper = np.searchsorted(source_latitudes, target_latitudes, side="right")
    longitude_upper = np.searchsorted(source_longitudes, target_longitudes, side="right")
    latitude_upper = np.clip(latitude_upper, 1, len(source_latitudes) - 1)
    longitude_upper = np.clip(longitude_upper, 1, len(source_longitudes) - 1)
    latitude_lower = latitude_upper - 1
    longitude_lower = longitude_upper - 1
    latitude_weight = (
        (target_latitudes - source_latitudes[latitude_lower])
        / (source_latitudes[latitude_upper] - source_latitudes[latitude_lower])
    ).reshape(-1, 1)
    longitude_weight = (
        (target_longitudes - source_longitudes[longitude_lower])
        / (source_longitudes[longitude_upper] - source_longitudes[longitude_lower])
    ).reshape(1, -1)

    data_vars = {}
    for name, array in source.data_vars.items():
        if "latitude" not in array.dims or "longitude" not in array.dims:
            data_vars[name] = array.load()
            continue
        other_dims = tuple(
            dimension
            for dimension in array.dims
            if dimension not in {"latitude", "longitude"}
        )
        ordered = array.transpose(*other_dims, "latitude", "longitude")
        values = np.asarray(ordered.values)
        lower_left = values[..., latitude_lower[:, None], longitude_lower[None, :]]
        lower_right = values[..., latitude_lower[:, None], longitude_upper[None, :]]
        upper_left = values[..., latitude_upper[:, None], longitude_lower[None, :]]
        upper_right = values[..., latitude_upper[:, None], longitude_upper[None, :]]
        lower = lower_left * (1.0 - longitude_weight) + lower_right * longitude_weight
        upper = upper_left * (1.0 - longitude_weight) + upper_right * longitude_weight
        result = lower * (1.0 - latitude_weight) + upper * latitude_weight
        data_vars[name] = xr.DataArray(
            result.astype(values.dtype, copy=False),
            dims=(*other_dims, "latitude", "longitude"),
            attrs=array.attrs,
        )

    coordinates = {
        "latitude": ("latitude", target_latitudes),
        "longitude": ("longitude", target_longitudes),
    }
    for name, coordinate in source.coords.items():
        if name in {"latitude", "longitude"}:
            continue
        if "latitude" not in coordinate.dims and "longitude" not in coordinate.dims:
            coordinates[name] = coordinate.load()
    interpolated = xr.Dataset(data_vars=data_vars, coords=coordinates)
    interpolated.attrs.update(dataset.attrs)
    interpolated.attrs.update(
        {
            "risico_spatial_interpolation": "bilinear",
            "risico_target_grid": str(grid_path),
            "risico_target_grid_shape": f"{len(target_latitudes)}x{len(target_longitudes)}",
        }
    )
    return interpolated


def _subset_weather_for_engine(
    dataset: xr.Dataset,
    grid_path: Path,
) -> xr.Dataset:
    """Crop regular weather data; RISICO performs the cell lookup itself."""
    target_latitudes, target_longitudes = _target_grid_coordinates(grid_path)
    latitude = dataset["latitude"]
    longitude = dataset["longitude"]
    if latitude.ndim == 2 and longitude.ndim == 2:
        if latitude.dims != longitude.dims or len(latitude.dims) != 2:
            raise PipelineError(
                ErrorCategory.CRS_TRANSFORM_FAILED,
                "Stored RISICO weather coordinates are not a regular grid",
            )
        y_dimension, x_dimension = latitude.dims
        latitude_values = np.asarray(latitude.values, dtype="float64")
        longitude_values = np.asarray(longitude.values, dtype="float64")
        latitude_axis = latitude_values[:, 0]
        longitude_axis = longitude_values[0, :]
        if not (
            np.allclose(latitude_values, latitude_axis[:, None], atol=1e-6)
            and np.allclose(longitude_values, longitude_axis[None, :], atol=1e-6)
        ):
            raise PipelineError(
                ErrorCategory.CRS_TRANSFORM_FAILED,
                "Curvilinear RISICO weather grids require an explicit regridding method",
            )
        dataset = dataset.drop_vars(["latitude", "longitude"])
        dataset = dataset.rename(
            {
                y_dimension: "latitude",
                x_dimension: "longitude",
            }
        )
        dataset = dataset.assign_coords(
            latitude=("latitude", latitude_axis),
            longitude=("longitude", longitude_axis),
        )
        latitude = dataset["latitude"]
        longitude = dataset["longitude"]
    if latitude.ndim != 1 or longitude.ndim != 1:
        raise PipelineError(
            ErrorCategory.CRS_TRANSFORM_FAILED,
            "RISICO native-grid sampling requires one-dimensional latitude/longitude coordinates",
        )

    source = dataset.sortby("latitude").sortby("longitude")
    latitude_values = np.asarray(source["latitude"].values, dtype="float64")
    longitude_values = np.asarray(source["longitude"].values, dtype="float64")
    latitude_margin = (
        abs(float(np.median(np.diff(latitude_values))))
        if len(latitude_values) > 1
        else 0.0
    )
    longitude_margin = (
        abs(float(np.median(np.diff(longitude_values))))
        if len(longitude_values) > 1
        else 0.0
    )
    source = source.sel(
        latitude=slice(
            float(target_latitudes.min()) - latitude_margin,
            float(target_latitudes.max()) + latitude_margin,
        ),
        longitude=slice(
            float(target_longitudes.min()) - longitude_margin,
            float(target_longitudes.max()) + longitude_margin,
        ),
    )
    if source.sizes.get("latitude", 0) < 1 or source.sizes.get("longitude", 0) < 1:
        raise PipelineError(
            ErrorCategory.MISSING_FORECAST_STEPS,
            "The weather source does not cover the RISICO fuel-grid extent",
        )

    subset = source.copy()
    subset.attrs.update(dataset.attrs)
    subset.attrs.update(
        {
            "risico_spatial_sampling": "engine_nearest_neighbor",
            "risico_target_grid": str(grid_path),
            "risico_target_grid_shape": (
                f"{len(target_latitudes)}x{len(target_longitudes)}"
            ),
            "risico_weather_grid_shape": (
                f"{source.sizes['latitude']}x{source.sizes['longitude']}"
            ),
        }
    )
    return subset


def prepare_official_weather(
    source_path: Path,
    destination: Path,
    *,
    target_grid_path: Path | None = None,
    spatial_mode: Literal["bilinear", "engine_nearest"] = "bilinear",
) -> datetime:
    with xr.open_dataset(source_path) as source:
        dataset = source
        rename = {}
        for candidate in ("lat", "y"):
            if candidate in dataset.coords and "latitude" not in dataset.coords:
                rename[candidate] = "latitude"
                break
        for candidate in ("lon", "x"):
            if candidate in dataset.coords and "longitude" not in dataset.coords:
                rename[candidate] = "longitude"
                break
        if rename:
            dataset = dataset.rename(rename)
        if target_grid_path is not None:
            if spatial_mode == "engine_nearest":
                dataset = _subset_weather_for_engine(dataset, target_grid_path)
            else:
                dataset = _interpolate_weather_to_grid(dataset, target_grid_path)
        required = {
            "time",
            "latitude",
            "longitude",
            "temperature_2m",
            "relative_humidity_2m",
            "u_wind_10m",
            "v_wind_10m",
        }
        missing = sorted(required - set(dataset.variables))
        if missing:
            raise PipelineError(
                ErrorCategory.MISSING_FORECAST_STEPS,
                "Official RISICO NetCDF is missing: " + ", ".join(missing),
            )
        if "total_precipitation" not in dataset:
            dataset["total_precipitation"] = xr.zeros_like(dataset["temperature_2m"])
            dataset["total_precipitation"].attrs["units"] = "mm"
        if "snowfall" in dataset and "snow_depth_cm" not in dataset:
            snowfall = dataset["snowfall"]
            units = str(snowfall.attrs.get("units", "")).lower()
            dataset["snow_depth_cm"] = snowfall * (
                100.0 if units in {"m", "metre"} else 0.1
            )
            dataset["snow_depth_cm"].attrs["units"] = "cm"
        engine_variables = (
            "temperature_2m",
            "relative_humidity_2m",
            "u_wind_10m",
            "v_wind_10m",
            "total_precipitation",
            "snow_depth_cm",
            "ndvi",
            "ndwi",
            "msi",
        )
        dataset = dataset[
            [name for name in engine_variables if name in dataset.data_vars]
        ].load()

    if dataset["latitude"].ndim == 1 and dataset["longitude"].ndim == 1:
        latitude_values = np.asarray(dataset["latitude"].values, dtype="float32")
        longitude_values = np.asarray(dataset["longitude"].values, dtype="float32")
        longitude_grid, latitude_grid = np.meshgrid(longitude_values, latitude_values)
        dataset = dataset.rename_dims({"latitude": "y", "longitude": "x"})
        dataset = dataset.drop_vars(["latitude", "longitude"])
        dataset = dataset.assign_coords(
            latitude=(("y", "x"), latitude_grid),
            longitude=(("y", "x"), longitude_grid),
        )
    first_time = np.asarray(dataset["time"].values).reshape(-1)[0]
    first_datetime = datetime.fromisoformat(str(first_time).replace("Z", "+00:00")).replace(
        tzinfo=timezone.utc
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    # The official RISICO reader accepts a date-only CF epoch. Encoding a 12Z
    # cycle as "hours since YYYY-MM-DDT12:00:00" makes its date parser fail.
    dataset.to_netcdf(
        destination,
        encoding={
            "time": {
                "units": f"hours since {first_datetime:%Y-%m-%d}",
                "calendar": "proleptic_gregorian",
            }
        },
    )
    return first_datetime
