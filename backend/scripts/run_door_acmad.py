import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import requests
import rasterio

import sys

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.raster_utils import to_cog
from scripts.door_forecast_common import env_float, register_assets


DATASET_ID = "15151515-1515-1515-1515-151515151515"
VARIABLE_KEY = "cdi"
WMS_BASE = "https://ada.acmad.org/geoserver/wms"
LAYER_PREFIX = "africa_drought_datasets:grid_01dd_cdi_"
AFRICA_LON_LEFT = -18.0
AFRICA_LON_RIGHT = 66.0
AFRICA_LAT_BOTTOM = -35.0
AFRICA_LAT_TOP = 40.0
GRID_RESOLUTION = 0.1


def latest_available_dekad(now: datetime) -> tuple[int, int]:
    if now.day <= 10:
        return now.month, 1
    if now.day <= 20:
        return now.month, 11
    return now.month, 21


def dekad_steps(now: datetime) -> list[tuple[datetime, str]]:
    latest_month, latest_dekad = latest_available_dekad(now)
    steps: list[tuple[datetime, str]] = []
    for month in range(1, latest_month + 1):
        for dekad_day in (1, 11, 21):
            if month == latest_month and dekad_day > latest_dekad:
                continue
            asset_time = datetime(now.year, month, dekad_day, tzinfo=timezone.utc)
            layer_name = f"{LAYER_PREFIX}{month:02d}{dekad_day:02d}_view"
            steps.append((asset_time, layer_name))
    return steps


def sanitize_geotiff(tif_path: Path) -> None:
    with rasterio.open(tif_path, "r+") as dataset:
        if dataset.crs is None:
            dataset.crs = "EPSG:4326"


def download_layer(layer_name: str, output_path: Path, bbox: tuple[float, float, float, float]) -> None:
    lon_left, lat_bottom, lon_right, lat_top = bbox
    width = max(1, round((lon_right - lon_left) / GRID_RESOLUTION))
    height = max(1, round((lat_top - lat_bottom) / GRID_RESOLUTION))
    params = {
        "service": "WMS",
        "version": "1.1.1",
        "request": "GetMap",
        "layers": layer_name,
        "styles": "",
        "srs": "EPSG:4326",
        "bbox": f"{lon_left},{lat_bottom},{lon_right},{lat_top}",
        "width": str(width),
        "height": str(height),
        "format": "image/geotiff",
        "transparent": "true",
    }
    url = f"{WMS_BASE}?{urlencode(params)}"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, timeout=180) as response:
        response.raise_for_status()
        output_path.write_bytes(response.content)


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    output_root = data_dir / "door" / "acmad"
    source_root = output_root / "source"

    if source_root.exists():
        shutil.rmtree(source_root)

    bbox = (
        env_float("DOOR_ACMAD_LON_LEFT", AFRICA_LON_LEFT),
        env_float("DOOR_ACMAD_LAT_BOTTOM", AFRICA_LAT_BOTTOM),
        env_float("DOOR_ACMAD_LON_RIGHT", AFRICA_LON_RIGHT),
        env_float("DOOR_ACMAD_LAT_TOP", AFRICA_LAT_TOP),
    )

    run_time = datetime.now(timezone.utc)
    assets: list[tuple[datetime, str]] = []

    for asset_time, layer_name in dekad_steps(run_time):
        tif_path = source_root / asset_time.strftime("%Y/%m") / f"acmad_cdi_{asset_time.strftime('%Y%m%d')}.tif"
        download_layer(layer_name, tif_path, bbox)
        sanitize_geotiff(tif_path)
        cog_path = to_cog(tif_path, f"door_acmad_cdi_{asset_time.strftime('%Y%m%d')}")
        assets.append((asset_time, f"file://{cog_path.as_posix()}"))

    if not assets:
        raise RuntimeError("ACMAD CDI WMS did not produce any dekadal assets")

    register_assets(
        database_url,
        DATASET_ID,
        VARIABLE_KEY,
        assets,
        864000,
        "Direct ACMAD CDI dekadal drought pipeline from ACMAD geoserver WMS layers.",
    )
    print(f"Registered {len(assets)} ACMAD CDI dekadal assets")


if __name__ == "__main__":
    main()
