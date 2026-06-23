import os
import re
import shutil
import tempfile
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import netCDF4
import numpy as np
import rasterio
import requests
from rasterio.transform import from_origin

import sys

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.raster_utils import to_cog
from scripts.door_forecast_common import env_float, env_int, register_assets


DATASET_ID = "a1a1a1a1-a1a1-a1a1-a1a1-a1a1a1a1a1a1"
VARIABLE_KEY = "precip"
ME_LON_LEFT = 25.0
ME_LON_RIGHT = 65.0
ME_LAT_BOTTOM = 10.0
ME_LAT_TOP = 43.0
SOURCE_BASE = "https://www.star.nesdis.noaa.gov/pub/smcd/emb/bobk/Enterprise_Global/"
NODATA = -9999.0
CHECKPOINT_EVERY = 4

FILE_PATTERN = re.compile(
    r"RRQPE-001HR-GLB_v1r1_blend_s(?P<stamp>\d{15})_e\d{15}_c\d{15}\.nc"
)


def list_source_files() -> dict[datetime, str]:
    html = requests.get(
        SOURCE_BASE,
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=60,
    ).text
    discovered: dict[datetime, str] = {}
    seen: set[str] = set()
    for match in FILE_PATTERN.finditer(html):
        filename = match.group(0)
        if filename in seen:
            continue
        seen.add(filename)
        # NOAA appends a trailing tenth-of-second digit; hourly alignment comes from the first 14 digits.
        stamp = datetime.strptime(match.group("stamp")[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        discovered[stamp] = f"{SOURCE_BASE}{filename}"
    return discovered


def target_hours(end_time: datetime, lookback_hours: int) -> list[datetime]:
    start = end_time - timedelta(hours=lookback_hours - 1)
    return [start + timedelta(hours=offset) for offset in range(lookback_hours)]


def crop_indices(
    lon_left: float,
    lon_right: float,
    lat_bottom: float,
    lat_top: float,
    lon_min: float,
    lon_res: float,
    lon_count: int,
    lat_max: float,
    lat_res: float,
    lat_count: int,
) -> tuple[np.ndarray, np.ndarray]:
    lon_centers = lon_min + lon_res / 2.0 + np.arange(lon_count, dtype="float64") * lon_res
    lat_centers = lat_max - lat_res / 2.0 - np.arange(lat_count, dtype="float64") * lat_res
    col_idx = np.where((lon_centers >= lon_left) & (lon_centers <= lon_right))[0]
    row_idx = np.where((lat_centers >= lat_bottom) & (lat_centers <= lat_top))[0]
    if not len(row_idx) or not len(col_idx):
        raise RuntimeError("Requested SCaMPR bbox does not intersect source grid")
    return row_idx, col_idx


def write_raster(output_path: Path, data: np.ndarray, lon_left: float, lat_top: float, resolution: float) -> Path:
    transform = from_origin(lon_left, lat_top, resolution, resolution)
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


def decode_and_crop(
    source_url: str,
    target_path: Path,
    lon_left: float,
    lon_right: float,
    lat_bottom: float,
    lat_top: float,
) -> None:
    with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as handle:
        temp_path = Path(handle.name)
    try:
        urllib.request.urlretrieve(source_url, temp_path)
        ds = netCDF4.Dataset(temp_path)
        rain = ds.variables["RRQPE"][:].astype("float32")
        fill_value = getattr(ds.variables["RRQPE"], "_FillValue", None)
        if fill_value is not None:
            rain = np.where(rain == fill_value, NODATA, rain)

        lon_min = float(getattr(ds, "geospatial_lon_min"))
        lon_max = float(getattr(ds, "geospatial_lon_max"))
        lat_min = float(getattr(ds, "geospatial_lat_min"))
        lat_max = float(getattr(ds, "geospatial_lat_max"))
        lon_res = float(getattr(ds, "geospatial_lon_resolution"))
        lat_res = float(getattr(ds, "geospatial_lat_resolution"))
        rows, cols = rain.shape
        row_idx, col_idx = crop_indices(
            lon_left,
            lon_right,
            lat_bottom,
            lat_top,
            lon_min,
            lon_res,
            cols,
            lat_max,
            lat_res,
            rows,
        )

        cropped = rain[row_idx[0] : row_idx[-1] + 1, col_idx[0] : col_idx[-1] + 1]
        cropped = np.where(np.isfinite(cropped) & (cropped >= 0.1), cropped, NODATA).astype("float32", copy=False)

        write_raster(
            target_path,
            cropped,
            lon_min + col_idx[0] * lon_res,
            lat_max - row_idx[0] * lat_res,
            lon_res,
        )
        ds.close()
    finally:
        if temp_path.exists():
            temp_path.unlink()


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    output_root = data_dir / "door" / "scampr"
    rendered_root = output_root / "rendered"
    if rendered_root.exists():
        shutil.rmtree(rendered_root)

    lon_left = env_float("DOOR_SCAMPR_LON_LEFT", ME_LON_LEFT)
    lon_right = env_float("DOOR_SCAMPR_LON_RIGHT", ME_LON_RIGHT)
    lat_bottom = env_float("DOOR_SCAMPR_LAT_BOTTOM", ME_LAT_BOTTOM)
    lat_top = env_float("DOOR_SCAMPR_LAT_TOP", ME_LAT_TOP)
    lookback_hours = env_int("DOOR_SCAMPR_LOOKBACK_HOURS", 24)
    lag_hours = env_int("DOOR_SCAMPR_LAG_HOURS", 2)
    run_time = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=lag_hours)

    available = list_source_files()
    assets: list[tuple[datetime, str]] = []

    for hour in target_hours(run_time, lookback_hours):
        source_url = available.get(hour)
        if not source_url:
            continue
        tif_path = rendered_root / hour.strftime("%Y/%m/%d") / f"scampr_{hour.strftime('%Y%m%d%H%M')}.tif"
        decode_and_crop(source_url, tif_path, lon_left, lon_right, lat_bottom, lat_top)
        cog_path = to_cog(tif_path, f"door_scampr_{hour.strftime('%Y%m%d%H%M')}")
        assets.append((hour, f"file://{cog_path.as_posix()}"))
        if len(assets) % CHECKPOINT_EVERY == 0:
            register_assets(
                database_url,
                DATASET_ID,
                VARIABLE_KEY,
                assets,
                3600,
                "Direct SCaMPR hourly precipitation via NOAA STAR RRQPE hourly blend files.",
            )
            print(f"Checkpointed {len(assets)} SCaMPR hourly assets")

    if not assets:
        raise RuntimeError("SCaMPR did not produce any hourly precipitation assets")

    register_assets(
        database_url,
        DATASET_ID,
        VARIABLE_KEY,
        assets,
        3600,
        "Direct SCaMPR hourly precipitation via NOAA STAR RRQPE hourly blend files.",
    )
    print(f"Registered {len(assets)} SCaMPR hourly assets")


if __name__ == "__main__":
    main()
