import gzip
import os
import shutil
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

import sys

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.raster_utils import to_cog
from scripts.door_forecast_common import env_float, env_int, register_assets


DATASET_ID = "91919191-9191-9191-9191-919191919191"
VARIABLE_KEY = "precip"
ME_LON_LEFT = 25.0
ME_LON_RIGHT = 65.0
ME_LAT_BOTTOM = 10.0
ME_LAT_TOP = 43.0
GRID_RESOLUTION = 0.04
HALF_RESOLUTION = GRID_RESOLUTION / 2.0
ROWS = 3000
COLS = 9000
SOURCE_BASE = "https://persiann.eng.uci.edu/CHRSdata/PDIRNow/PDIRNow1hourly"
NODATA = -9999.0


def hour_range(end_time: datetime, lookback_hours: int) -> list[datetime]:
    start = end_time - timedelta(hours=lookback_hours - 1)
    return [start + timedelta(hours=offset) for offset in range(lookback_hours)]


def build_source_url(ts: datetime) -> str:
    year = ts.strftime("%Y")
    filename = f"pdirnow1h{ts.strftime('%y%m%d%H')}.bin.gz"
    return f"{SOURCE_BASE}/{year}/{filename}"


def download_file(url: str, target_path: Path) -> bool:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(url, timeout=120) as response:
            target_path.write_bytes(response.read())
        return True
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False
        raise


def crop_indices(lon_left: float, lon_right: float, lat_bottom: float, lat_top: float) -> tuple[np.ndarray, np.ndarray]:
    lon_centers = HALF_RESOLUTION + np.arange(COLS, dtype="float64") * GRID_RESOLUTION
    lat_centers = 59.98 - np.arange(ROWS, dtype="float64") * GRID_RESOLUTION
    col_idx = np.where((lon_centers >= lon_left) & (lon_centers <= lon_right))[0]
    row_idx = np.where((lat_centers >= lat_bottom) & (lat_centers <= lat_top))[0]
    if not len(row_idx) or not len(col_idx):
        raise RuntimeError("Requested PERSIANN bbox does not intersect source grid")
    return row_idx, col_idx


def decode_hourly_binary(source_path: Path, row_idx: np.ndarray, col_idx: np.ndarray) -> np.ndarray:
    with gzip.open(source_path, "rb") as handle:
        payload = handle.read()
    data = np.frombuffer(payload, dtype="<i2")
    if data.size != ROWS * COLS:
        raise RuntimeError(f"Unexpected PDIRNow payload size in {source_path.name}: {data.size}")
    grid = data.reshape((ROWS, COLS)).astype("float32")
    grid = grid[row_idx[0] : row_idx[-1] + 1, col_idx[0] : col_idx[-1] + 1]
    valid = grid >= 0
    grid = np.where(valid, grid / 100.0, NODATA)
    grid = np.where(grid >= 0.1, grid, NODATA)
    return grid.astype("float32", copy=False)


def write_raster(output_path: Path, data: np.ndarray, lon_left: float, lat_top: float) -> Path:
    transform = from_origin(lon_left - HALF_RESOLUTION, lat_top + HALF_RESOLUTION, GRID_RESOLUTION, GRID_RESOLUTION)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        output_path,
        "w",
        driver="GTiff",
        height=data.shape[0],
        width=data.shape[1],
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=NODATA,
        compress="deflate",
    ) as dst:
        dst.write(data, 1)
    return output_path


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    output_root = data_dir / "door" / "persiann"
    source_root = output_root / "source"
    rendered_root = output_root / "rendered"

    for stale_dir in (source_root, rendered_root):
        if stale_dir.exists():
            shutil.rmtree(stale_dir)

    lon_left = env_float("DOOR_PERSIANN_LON_LEFT", ME_LON_LEFT)
    lon_right = env_float("DOOR_PERSIANN_LON_RIGHT", ME_LON_RIGHT)
    lat_bottom = env_float("DOOR_PERSIANN_LAT_BOTTOM", ME_LAT_BOTTOM)
    lat_top = env_float("DOOR_PERSIANN_LAT_TOP", ME_LAT_TOP)
    lookback_hours = env_int("DOOR_PERSIANN_LOOKBACK_HOURS", 48)
    safe_lag_hours = env_int("DOOR_PERSIANN_LAG_HOURS", 6)

    run_time = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=safe_lag_hours)
    row_idx, col_idx = crop_indices(lon_left, lon_right, lat_bottom, lat_top)

    assets: list[tuple[datetime, str]] = []
    for ts in hour_range(run_time, lookback_hours):
        url = build_source_url(ts)
        raw_path = source_root / ts.strftime("%Y/%m/%d") / f"pdirnow1h{ts.strftime('%y%m%d%H')}.bin.gz"
        if not download_file(url, raw_path):
            continue
        grid = decode_hourly_binary(raw_path, row_idx, col_idx)
        tif_path = rendered_root / ts.strftime("%Y/%m/%d") / f"persiann_pdirnow_{ts.strftime('%Y%m%d%H%M')}.tif"
        write_raster(tif_path, grid, lon_left, lat_top)
        cog_path = to_cog(tif_path, f"door_persiann_pdirnow_{ts.strftime('%Y%m%d%H%M')}")
        assets.append((ts, f"file://{cog_path.as_posix()}"))

    if not assets:
        raise RuntimeError("PERSIANN PDIRNow did not produce any hourly assets")

    register_assets(
        database_url,
        DATASET_ID,
        VARIABLE_KEY,
        assets,
        3600,
        "Direct UCI-CHRS PDIRNow hourly precipitation pipeline from the public CHRS source.",
    )
    print(f"Registered {len(assets)} PERSIANN PDIRNow hourly assets")


if __name__ == "__main__":
    main()
