from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import numpy as np
import rasterio
import xarray as xr
from psycopg.types.json import Json
from rasterio.features import geometry_mask
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject

from app import db
from app.raster_utils import to_cog
from app.risico.portrayal import (
    fireline_intensity_style,
    fuel_moisture_style,
    meteorological_fire_danger_style,
    rate_of_spread_style,
    wind_topography_style,
)
from app.risico.storage import sha256_file


@dataclass(frozen=True)
class PublishedRisicoAsset:
    dataset_id: str
    dataset_name: str
    variable_key: str
    valid_time: datetime
    cog_path: Path


OUTPUT_DEFINITIONS = {
    "dffm": {
        "dataset_name": "RISICO Local Dead Fine Fuel Moisture",
        "display_name": "Dead Fine Fuel Moisture",
        "default_units": "%",
        **fuel_moisture_style(),
    },
    "V": {
        "dataset_name": "RISICO Local Potential Rate of Spread",
        "display_name": "Potential Rate of Spread",
        "default_units": "m/h",
        **rate_of_spread_style(),
    },
    "I": {
        "dataset_name": "RISICO Local Potential Fireline Intensity",
        "display_name": "Potential Fireline Intensity",
        "default_units": "kW/m",
        **fireline_intensity_style(),
    },
    "W": {
        "dataset_name": "RISICO Local Wind-Topography Effect",
        "display_name": "Wind-Topography Effect",
        "default_units": "index",
        **wind_topography_style(),
    },
    "meteoIndex2": {
        "dataset_name": "RISICO Local Meteorological Fire Danger",
        "display_name": "Meteorological Fire Danger Index",
        "default_units": "index",
        **meteorological_fire_danger_style(),
    },
}


def _as_utc(value) -> datetime:
    timestamp = np.datetime_as_string(np.datetime64(value), unit="s")
    return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).replace(
        tzinfo=timezone.utc
    )


def _repair_internal_grid_gaps(
    data: np.ndarray,
    iterations: int = 2,
    allowed_mask: np.ndarray | None = None,
) -> np.ndarray:
    """Fill narrow model-grid seams while preserving broad NoData regions."""
    repaired = np.asarray(data, dtype="float32").copy()
    for _ in range(iterations):
        valid = np.isfinite(repaired)
        padded_valid = np.pad(valid, 1, constant_values=False)
        opposite_support = (
            (padded_valid[1:-1, :-2] & padded_valid[1:-1, 2:])
            | (padded_valid[:-2, 1:-1] & padded_valid[2:, 1:-1])
            | (padded_valid[:-2, :-2] & padded_valid[2:, 2:])
            | (padded_valid[:-2, 2:] & padded_valid[2:, :-2])
        )
        candidates = ~valid & opposite_support
        if allowed_mask is not None:
            candidates &= allowed_mask
        if not np.any(candidates):
            break

        padded_values = np.pad(repaired, 1, constant_values=np.nan)
        neighbours = np.stack(
            [
                padded_values[:-2, :-2],
                padded_values[:-2, 1:-1],
                padded_values[:-2, 2:],
                padded_values[1:-1, :-2],
                padded_values[1:-1, 2:],
                padded_values[2:, :-2],
                padded_values[2:, 1:-1],
                padded_values[2:, 2:],
            ]
        )
        neighbour_count = np.sum(np.isfinite(neighbours), axis=0)
        local_mean = np.zeros_like(repaired)
        np.divide(
            np.nansum(neighbours, axis=0),
            neighbour_count,
            out=local_mean,
            where=neighbour_count > 0,
        )
        repaired[candidates] = local_mean[candidates]
    return repaired


def _write_slice(
    data: np.ndarray,
    latitudes: np.ndarray,
    longitudes: np.ndarray,
    destination: Path,
    boundary_features: list[dict] | None = None,
    land_cover_path: Path | None = None,
    portrayal_enhancements: bool = False,
) -> None:
    values = np.asarray(data, dtype="float32").squeeze()
    if values.ndim != 2:
        raise ValueError(f"RISICO output slice must be two-dimensional, got {values.shape}")
    lats = np.asarray(latitudes, dtype="float64")
    lons = np.asarray(longitudes, dtype="float64")
    if lons[0] > lons[-1]:
        lons = lons[::-1]
        values = values[:, ::-1]
    if lats[0] < lats[-1]:
        lats = lats[::-1]
        values = values[::-1, :]
    x_resolution = abs(float(np.median(np.diff(lons)))) if len(lons) > 1 else 0.01
    y_resolution = abs(float(np.median(np.diff(lats)))) if len(lats) > 1 else 0.01
    transform = from_origin(
        float(lons.min()) - x_resolution / 2,
        float(lats.max()) + y_resolution / 2,
        x_resolution,
        y_resolution,
    )
    land_cover = None
    if portrayal_enhancements and land_cover_path and land_cover_path.exists():
        land_cover = np.zeros(values.shape, dtype="uint8")
        with rasterio.open(land_cover_path) as source:
            reproject(
                source=rasterio.band(source, 1),
                destination=land_cover,
                src_transform=source.transform,
                src_crs=source.crs,
                dst_transform=transform,
                dst_crs="EPSG:4326",
                src_nodata=source.nodata,
                dst_nodata=0,
                resampling=Resampling.nearest,
            )
        combustible = np.isin(land_cover, [10, 20, 30, 40])
        values = _repair_internal_grid_gaps(values, allowed_mask=combustible)
    elif portrayal_enhancements:
        values = _repair_internal_grid_gaps(values)

    if portrayal_enhancements and boundary_features:
        geometries = [
            feature["geometry"]
            for feature in boundary_features
            if feature.get("geometry")
        ]
        if geometries:
            country_mask = geometry_mask(
                geometries,
                out_shape=values.shape,
                transform=transform,
                invert=True,
                all_touched=False,
            )
            if land_cover is not None:
                non_burnable_land = country_mask & np.isin(
                    land_cover, [50, 60, 70, 90, 95, 100]
                )
                permanent_water = country_mask & (land_cover == 80)
                # Match the operational portrayal: non-burnable land is the
                # explicit 0 kW/m class, while permanent water is transparent.
                values = np.where(non_burnable_land, 0.0, values)
                values = np.where(permanent_water, np.nan, values)
    destination.parent.mkdir(parents=True, exist_ok=True)
    clean = np.where(np.isfinite(values), values, -9999).astype("float32")
    with rasterio.open(
        destination,
        "w",
        driver="GTiff",
        width=clean.shape[1],
        height=clean.shape[0],
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=-9999,
        compress="deflate",
    ) as target:
        target.write(clean, 1)


def publish_computed_raster(
    *,
    data: np.ndarray,
    profile: dict,
    definition: dict,
    variable_key: str,
    valid_time: datetime,
    output_directory: Path,
    settings,
    processing_version: str,
    model_run_time: datetime | None = None,
) -> PublishedRisicoAsset:
    stamp = valid_time.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    geotiff = output_directory / "geotiff" / f"{variable_key}-{stamp}.tif"
    geotiff.parent.mkdir(parents=True, exist_ok=True)
    clean = np.where(np.isfinite(data), data, -9999).astype("float32")
    raster_profile = {
        "driver": "GTiff",
        "height": clean.shape[0],
        "width": clean.shape[1],
        "count": 1,
        "dtype": "float32",
        "crs": profile["crs"],
        "transform": profile["transform"],
        "nodata": -9999,
        "compress": "deflate",
    }
    with rasterio.open(geotiff, "w", **raster_profile) as target:
        target.write(clean, 1)
    cog = to_cog(geotiff, f"{definition['slug']}-{stamp}")
    dataset_id = str(uuid5(NAMESPACE_URL, f"cnrs-risico:{definition['dataset_name']}"))
    west, south, east, north = settings.lebanon_bbox
    style = {
        "nodata": -9999,
        "rescale": definition["rescale"],
        "colormap": definition["colormap"],
        "opacity": 0.82,
        "class_breaks": definition.get("class_breaks", []),
        "class_labels": definition.get("class_labels", []),
        "legendMode": definition.get("legend_mode"),
    }
    with db.get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO datasets (
                    id, name, provider, category, data_type, format,
                    license, is_free, access_type, base_url, notes,
                    bbox, min_time, max_time, time_step_seconds
                ) VALUES (
                    %(id)s, %(name)s, 'CNRS Lebanon / RISICO-2023',
                    'forecast', 'raster', 'COG', 'EUPL-1.2', true,
                    'public', %(base_url)s, %(notes)s,
                    ST_MakeEnvelope(%(west)s, %(south)s, %(east)s, %(north)s, 4326),
                    %(time)s, %(time)s, %(time_step)s
                )
                ON CONFLICT (id) DO UPDATE SET
                    notes = EXCLUDED.notes,
                    bbox = EXCLUDED.bbox,
                    min_time = LEAST(datasets.min_time, EXCLUDED.min_time),
                    max_time = GREATEST(datasets.max_time, EXCLUDED.max_time),
                    time_step_seconds = EXCLUDED.time_step_seconds,
                    updated_at = now()
                """,
                {
                    "id": dataset_id,
                    "name": definition["dataset_name"],
                    "base_url": settings.risico_repository_url,
                    "notes": definition["notes"],
                    "west": west,
                    "south": south,
                    "east": east,
                    "north": north,
                    "time": valid_time,
                    "time_step": definition.get("time_step_seconds", 3600),
                },
            )
            cursor.execute(
                """
                INSERT INTO dataset_variables (
                    dataset_id, variable_key, display_name, units,
                    priority, min_value, max_value, style_default
                ) VALUES (
                    %(dataset_id)s, %(variable)s, %(display)s, %(units)s,
                    'high', %(minimum)s, %(maximum)s, %(style)s
                )
                ON CONFLICT (dataset_id, variable_key) DO UPDATE SET
                    display_name = EXCLUDED.display_name,
                    units = EXCLUDED.units,
                    min_value = EXCLUDED.min_value,
                    max_value = EXCLUDED.max_value,
                    style_default = EXCLUDED.style_default,
                    updated_at = now()
                """,
                {
                    "dataset_id": dataset_id,
                    "variable": variable_key,
                    "display": definition["display_name"],
                    "units": definition["units"],
                    "minimum": definition["rescale"][0],
                    "maximum": definition["rescale"][1],
                    "style": Json(style),
                },
            )
            cursor.execute(
                """
                INSERT INTO dataset_assets (
                    dataset_id, variable_key, asset_type, time, uri, checksum,
                    model_run_time, lead_time_hours
                ) VALUES (
                    %(dataset_id)s, %(variable)s, 'raster_cog', %(time)s,
                    %(uri)s, %(checksum)s, %(model_run_time)s, %(lead_time)s
                ) ON CONFLICT (dataset_id, variable_key, time, uri)
                DO UPDATE SET checksum = EXCLUDED.checksum,
                    model_run_time = EXCLUDED.model_run_time,
                    lead_time_hours = EXCLUDED.lead_time_hours
                """,
                {
                    "dataset_id": dataset_id,
                    "variable": variable_key,
                    "time": valid_time,
                    "uri": f"file://{cog.as_posix()}",
                    "checksum": sha256_file(cog),
                    "model_run_time": model_run_time,
                    "lead_time": (
                        int((valid_time - model_run_time).total_seconds() // 3600)
                        if model_run_time
                        else None
                    ),
                },
            )
        conn.commit()
    return PublishedRisicoAsset(
        dataset_id=dataset_id,
        dataset_name=definition["dataset_name"],
        variable_key=variable_key,
        valid_time=valid_time,
        cog_path=cog,
    )


def publish_risico_outputs(
    *,
    output_files: tuple[Path, ...],
    run_time: datetime,
    settings,
    boundary_features: list[dict] | None = None,
    land_cover_path: Path | None = None,
    portrayal_enhancements: bool = False,
) -> tuple[PublishedRisicoAsset, ...]:
    assets: list[PublishedRisicoAsset] = []
    processing_version = (
        f"risico-{settings.risico_model_version}-{settings.risico_commit[:12]}"
    )
    west, south, east, north = settings.lebanon_bbox
    if portrayal_enhancements and land_cover_path is None:
        candidate = settings.data_root / "interim" / "static" / "default" / "esa-worldcover.tif"
        land_cover_path = candidate if candidate.exists() else None
    for netcdf_path in output_files:
        if netcdf_path.suffix.lower() != ".nc":
            continue
        with xr.open_dataset(netcdf_path) as source:
            variables = [name for name in source.data_vars if name in OUTPUT_DEFINITIONS]
            if not variables and len(source.data_vars) == 1:
                variables = list(source.data_vars)
            for variable_key in variables:
                definition = OUTPUT_DEFINITIONS.get(variable_key)
                if definition is None:
                    continue
                array = source[variable_key]
                times = (
                    np.asarray(source["time"].values).reshape(-1)
                    if "time" in source.coords
                    else np.asarray([np.datetime64(run_time)])
                )
                for index, time_value in enumerate(times):
                    valid_time = _as_utc(time_value)
                    slice_data = array.isel(time=index).values if "time" in array.dims else array.values
                    stamp = valid_time.strftime("%Y%m%dT%H%M%SZ")
                    geotiff = netcdf_path.parent / "geotiff" / f"{variable_key}-{stamp}.tif"
                    _write_slice(
                        slice_data,
                        np.asarray(source["latitude"].values),
                        np.asarray(source["longitude"].values),
                        geotiff,
                        boundary_features=boundary_features,
                        land_cover_path=land_cover_path,
                        portrayal_enhancements=portrayal_enhancements,
                    )
                    run_stamp = run_time.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                    cog = to_cog(
                        geotiff,
                        f"risico-local-{variable_key.lower()}-run-{run_stamp}-valid-{stamp}",
                    )
                    dataset_id = str(
                        uuid5(NAMESPACE_URL, f"cnrs-risico:{definition['dataset_name']}")
                    )
                    units = str(array.attrs.get("units") or definition["default_units"])
                    style = {
                        "nodata": -9999,
                        "rescale": definition["rescale"],
                        "colormap": definition["colormap"],
                        "opacity": 0.82,
                        "class_breaks": definition.get("class_breaks", []),
                        "class_labels": definition.get("class_labels", []),
                        "legendMode": definition.get("legend_mode"),
                    }
                    with db.get_conn() as conn:
                        with conn.cursor() as cursor:
                            cursor.execute(
                                """
                                INSERT INTO datasets (
                                    id, name, provider, category, data_type, format,
                                    license, is_free, access_type, base_url, notes,
                                    bbox, min_time, max_time, time_step_seconds
                                ) VALUES (
                                    %(id)s, %(name)s, 'CNRS Lebanon / CIMA RISICO',
                                    'forecast', 'raster', 'COG', 'EUPL-1.2', true,
                                    'public', %(base_url)s, %(notes)s,
                                    ST_MakeEnvelope(%(west)s, %(south)s, %(east)s, %(north)s, 4326),
                                    %(time)s, %(time)s, 3600
                                )
                                ON CONFLICT (id) DO UPDATE SET
                                    notes = EXCLUDED.notes,
                                    bbox = EXCLUDED.bbox,
                                    min_time = LEAST(datasets.min_time, EXCLUDED.min_time),
                                    max_time = GREATEST(datasets.max_time, EXCLUDED.max_time),
                                    updated_at = now()
                                """,
                                {
                                    "id": dataset_id,
                                    "name": definition["dataset_name"],
                                    "base_url": settings.risico_repository_url,
                                    "notes": (
                                        "Locally generated research forecast using the open-source "
                                        f"RISICO {settings.risico_model_version} model profile. "
                                        f"Profile: {settings.risico_profile}. "
                                        "Not an official CIMA, RISICO World, or DEWETRA warning product."
                                    ),
                                    "west": west,
                                    "south": south,
                                    "east": east,
                                    "north": north,
                                    "time": valid_time,
                                },
                            )
                            cursor.execute(
                                """
                                INSERT INTO dataset_variables (
                                    dataset_id, variable_key, display_name, units,
                                    priority, min_value, max_value, style_default
                                ) VALUES (
                                    %(dataset_id)s, %(variable)s, %(display)s, %(units)s,
                                    'high', %(minimum)s, %(maximum)s, %(style)s
                                )
                                ON CONFLICT (dataset_id, variable_key) DO UPDATE SET
                                    display_name = EXCLUDED.display_name,
                                    units = EXCLUDED.units,
                                    min_value = EXCLUDED.min_value,
                                    max_value = EXCLUDED.max_value,
                                    style_default = EXCLUDED.style_default,
                                    updated_at = now()
                                """,
                                {
                                    "dataset_id": dataset_id,
                                    "variable": variable_key,
                                    "display": definition["display_name"],
                                    "units": units,
                                    "minimum": definition["rescale"][0],
                                    "maximum": definition["rescale"][1],
                                    "style": Json(style),
                                },
                            )
                            cursor.execute(
                                """
                                INSERT INTO dataset_assets (
                                    dataset_id, variable_key, asset_type, time, uri, checksum,
                                    model_run_time, lead_time_hours
                                ) VALUES (
                                    %(dataset_id)s, %(variable)s, 'raster_cog', %(time)s,
                                    %(uri)s, %(checksum)s, %(run_time)s, %(lead_time)s
                                ) ON CONFLICT (dataset_id, variable_key, time, uri)
                                DO UPDATE SET checksum = EXCLUDED.checksum,
                                              model_run_time = EXCLUDED.model_run_time,
                                              lead_time_hours = EXCLUDED.lead_time_hours
                                """,
                                {
                                    "dataset_id": dataset_id,
                                    "variable": variable_key,
                                    "time": valid_time,
                                    "uri": f"file://{cog.as_posix()}",
                                    "checksum": sha256_file(cog),
                                    "run_time": run_time,
                                    "lead_time": max(
                                        0,
                                        int((valid_time - run_time).total_seconds() // 3600),
                                    ),
                                },
                            )
                        conn.commit()
                    assets.append(
                        PublishedRisicoAsset(
                            dataset_id=dataset_id,
                            dataset_name=definition["dataset_name"],
                            variable_key=variable_key,
                            valid_time=valid_time,
                            cog_path=cog,
                        )
                    )
    return tuple(assets)
