import os
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import psycopg
import rasterio
import xarray as xr
from rasterio.transform import from_origin


def env_float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


def env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def round_cycle(run_time: datetime, cycle_hours: list[int], lag_hours: int = 6) -> datetime:
    shifted = datetime.fromtimestamp(
        run_time.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0).timestamp() - lag_hours * 3600,
        tz=timezone.utc,
    )
    candidates = [shifted.replace(hour=hour) for hour in cycle_hours if hour <= shifted.hour]
    if not candidates:
        shifted = datetime.fromtimestamp(shifted.timestamp() - 86400, tz=timezone.utc)
        return shifted.replace(hour=cycle_hours[-1], minute=0, second=0, microsecond=0)
    return candidates[-1].replace(minute=0, second=0, microsecond=0)


def write_dataarray_geotiff(
    data_array: xr.DataArray,
    output_path: Path,
    nodata: float = -9999.0,
    mask_below: float | None = None,
) -> Path:
    array_2d = data_array.squeeze(drop=True)
    if "lat" not in array_2d.coords or "lon" not in array_2d.coords:
        raise RuntimeError("Forecast output is missing lat/lon coordinates")

    lat = np.asarray(array_2d["lat"].values, dtype="float64")
    lon = np.asarray(array_2d["lon"].values, dtype="float64")
    data = np.asarray(array_2d.values, dtype="float32")

    if lat.ndim != 1 or lon.ndim != 1 or data.ndim != 2:
        raise RuntimeError("Forecast output is not a regular lat/lon grid")

    if lat[0] < lat[-1]:
        lat = lat[::-1]
        data = data[::-1, :]
    if lon[0] > lon[-1]:
        lon = lon[::-1]
        data = data[:, ::-1]

    xres = abs(float(np.diff(lon).mean())) if lon.size > 1 else 0.05
    yres = abs(float(np.diff(lat).mean())) if lat.size > 1 else 0.05
    transform = from_origin(float(lon.min()) - xres / 2, float(lat.max()) + yres / 2, xres, yres)

    valid_mask = np.isfinite(data)
    if mask_below is not None:
        valid_mask &= data > mask_below
    filled = np.where(valid_mask, data, nodata).astype("float32", copy=False)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        output_path,
        "w",
        driver="GTiff",
        height=filled.shape[0],
        width=filled.shape[1],
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=nodata,
        compress="deflate",
    ) as dst:
        dst.write(filled, 1)
    return output_path


def register_assets(
    database_url: str,
    dataset_id: str,
    variable_key: str,
    assets: list[tuple[datetime, str]],
    time_step_seconds: int,
    notes: str,
) -> None:
    deduped_assets: list[tuple[datetime, str]] = []
    seen: set[tuple[datetime, str]] = set()
    for asset in assets:
        if asset in seen:
            continue
        seen.add(asset)
        deduped_assets.append(asset)

    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM dataset_assets
                WHERE dataset_id = %s AND variable_key = %s
                """,
                (dataset_id, variable_key),
            )
            cur.executemany(
                """
                INSERT INTO dataset_assets (dataset_id, variable_key, asset_type, time, uri)
                VALUES (%s, %s, 'raster_cog', %s, %s)
                """,
                [(dataset_id, variable_key, asset_time, asset_uri) for asset_time, asset_uri in deduped_assets],
            )
            cur.execute(
                """
                UPDATE datasets
                SET min_time = (
                        SELECT MIN(time) FROM dataset_assets
                        WHERE dataset_id = %s AND variable_key = %s
                    ),
                    max_time = (
                        SELECT MAX(time) FROM dataset_assets
                        WHERE dataset_id = %s AND variable_key = %s
                    ),
                    time_step_seconds = %s,
                    notes = %s,
                    updated_at = now()
                WHERE id = %s
                """,
                (dataset_id, variable_key, dataset_id, variable_key, time_step_seconds, notes, dataset_id),
            )
        conn.commit()
