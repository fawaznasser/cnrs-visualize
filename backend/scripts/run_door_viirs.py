import http.cookiejar
import json
import os
import re
import shutil
import urllib.parse
import urllib.request
from collections import OrderedDict
from datetime import datetime, timezone
from http.client import RemoteDisconnected
from pathlib import Path

import numpy as np
import rasterio
from osgeo import gdal

import sys

sys.path.append(str(Path(__file__).resolve().parents[1]))
sys.path.append(str(Path(__file__).resolve().parents[1] / "vendor" / "door" / "viirs" / "FAPAR" / "lib"))

from app.raster_utils import to_cog
from scripts.door_forecast_common import env_float, env_int, register_assets
from lib_convertviirs_gdal import createMosaicGDAL


DATASET_ID = "14141414-1414-1414-1414-141414141414"
VARIABLE_KEY = "fapar"
PRODUCT = "VNP15A2H"
VERSION = "002"
ME_LON_LEFT = 25.0
ME_LON_RIGHT = 65.0
ME_LAT_BOTTOM = 10.0
ME_LAT_TOP = 43.0
DEFAULT_RESOLUTION = 0.02
TARGET_NODATA = -9999.0
RAW_VALID_MIN = 0.0
RAW_VALID_MAX = 100.0
VALID_MIN = 0.0
VALID_MAX = 1.0
SCALE_FACTOR = 0.01
MODIS_RADIUS = 6371007.181
MODIS_TILE_SIZE = 1111950.5196666666
MODIS_X_MIN = -20015109.354
MODIS_Y_MAX = 10007554.677
GRANULE_TILE_PATTERN = re.compile(r"\.h(?P<h>\d{2})v(?P<v>\d{2})\.")


def earthdata_opener() -> urllib.request.OpenerDirector:
    username = os.getenv("SMAP_EARTHDATA_USERNAME")
    password = os.getenv("SMAP_EARTHDATA_PASSWORD")
    if not username or not password:
        raise RuntimeError("SMAP_EARTHDATA_USERNAME and SMAP_EARTHDATA_PASSWORD must be set for VIIRS")

    password_manager = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    password_manager.add_password(None, "https://urs.earthdata.nasa.gov", username, password)
    password_manager.add_password(None, "https://data.lpdaac.earthdatacloud.nasa.gov", username, password)
    cookies = http.cookiejar.CookieJar()
    return urllib.request.build_opener(
        urllib.request.HTTPBasicAuthHandler(password_manager),
        urllib.request.HTTPCookieProcessor(cookies),
    )


def cmr_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=120) as response:
        return json.load(response)


def tile_bbox_from_granule_id(granule_id: str) -> tuple[float, float, float, float] | None:
    match = GRANULE_TILE_PATTERN.search(granule_id)
    if not match:
        return None

    h = int(match.group("h"))
    v = int(match.group("v"))
    x_left = MODIS_X_MIN + h * MODIS_TILE_SIZE
    x_right = x_left + MODIS_TILE_SIZE
    y_top = MODIS_Y_MAX - v * MODIS_TILE_SIZE
    y_bottom = y_top - MODIS_TILE_SIZE

    lat_top = np.degrees(y_top / MODIS_RADIUS)
    lat_bottom = np.degrees(y_bottom / MODIS_RADIUS)

    def project_lon(x_value: float, lat_deg: float) -> float:
        return np.degrees(x_value / (MODIS_RADIUS * np.cos(np.radians(lat_deg))))

    lon_candidates = [
        project_lon(x_left, lat_top),
        project_lon(x_right, lat_top),
        project_lon(x_left, lat_bottom),
        project_lon(x_right, lat_bottom),
    ]
    return min(lon_candidates), min(lat_bottom, lat_top), max(lon_candidates), max(lat_bottom, lat_top)


def intersects_middle_east(granule_id: str) -> bool:
    bbox = tile_bbox_from_granule_id(granule_id)
    if bbox is None:
        return False
    lon_left, lat_bottom, lon_right, lat_top = bbox
    return not (
        lon_right < ME_LON_LEFT
        or lon_left > ME_LON_RIGHT
        or lat_top < ME_LAT_BOTTOM
        or lat_bottom > ME_LAT_TOP
    )


def pick_data_link(entry: dict) -> str | None:
    for link in entry.get("links", []):
        href = link.get("href", "")
        if not href:
            continue
        if link.get("inherited") is True:
            continue
        if "rel" in link and "data#" not in link["rel"]:
            continue
        title = str(link.get("title", "")).lower()
        if "opendap" in title or "browse" in title or "thumbnail" in title:
            continue
        if href.endswith(".h5") or href.endswith(".hdf"):
            return href
    return None


def latest_granule_groups() -> OrderedDict[datetime, list[tuple[str, str]]]:
    params = [
        ("short_name", PRODUCT),
        ("page_size", "300"),
        ("sort_key[]", "-start_date"),
        ("version", VERSION),
        ("version", str(int(VERSION))),
    ]
    url = "https://cmr.earthdata.nasa.gov/search/granules.json?" + urllib.parse.urlencode(params)
    payload = cmr_json(url)
    groups: OrderedDict[datetime, list[tuple[str, str]]] = OrderedDict()
    for entry in payload.get("feed", {}).get("entry", []):
        granule_id = entry.get("producer_granule_id")
        if not granule_id or not intersects_middle_east(granule_id):
            continue
        data_link = pick_data_link(entry)
        if not data_link:
            continue
        time_value = entry.get("time_start") or entry.get("start_time")
        if not time_value:
            continue
        asset_time = datetime.fromisoformat(time_value.replace("Z", "+00:00")).astimezone(timezone.utc)
        groups.setdefault(asset_time, [])
        groups[asset_time].append((granule_id, data_link))
    return groups


def download_file(opener: urllib.request.OpenerDirector, url: str, target_path: Path) -> Path:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if target_path.exists() and target_path.stat().st_size > 0:
        return target_path

    last_error: Exception | None = None
    for attempt in range(1, 5):
        try:
            with opener.open(url, timeout=300) as response, open(target_path, "wb") as target:
                shutil.copyfileobj(response, target)
            return target_path
        except Exception as exc:
            last_error = exc
            if target_path.exists():
                target_path.unlink()
            print(f"VIIRS download retry {attempt}/4 failed for {target_path.name}: {exc}")
            if not isinstance(exc, RemoteDisconnected):
                continue
    raise RuntimeError(f"Unable to download VIIRS granule {target_path.name}") from last_error


def write_fapar_mosaic(output_root: Path, h5_paths: list[Path], asset_time: datetime) -> Path:
    lon_left = env_float("DOOR_VIIRS_LON_LEFT", ME_LON_LEFT)
    lon_right = env_float("DOOR_VIIRS_LON_RIGHT", ME_LON_RIGHT)
    lat_bottom = env_float("DOOR_VIIRS_LAT_BOTTOM", ME_LAT_BOTTOM)
    lat_top = env_float("DOOR_VIIRS_LAT_TOP", ME_LAT_TOP)
    resolution = env_float("DOOR_VIIRS_RESOLUTION", DEFAULT_RESOLUTION)
    stamp = asset_time.strftime("%Y%m%d")
    target_path = output_root / "rendered" / asset_time.strftime("%Y/%m/%d") / f"viirs_fapar_{stamp}.tif"
    target_path.parent.mkdir(parents=True, exist_ok=True)

    tmp_mosaic_path = output_root / "tmp" / f"viirs_fapar_{stamp}_mosaic.tif"
    tmp_mosaic_path.parent.mkdir(parents=True, exist_ok=True)
    subset_mask = [1, 0, 0]
    mosaic = createMosaicGDAL([str(h5_path) for h5_path in h5_paths], subset_mask, "GTiff")
    mosaic.run(str(tmp_mosaic_path))

    warped = gdal.Warp(
        str(target_path),
        str(tmp_mosaic_path),
        format="GTiff",
        dstSRS="EPSG:4326",
        outputBounds=[lon_left, lat_bottom, lon_right, lat_top],
        xRes=resolution,
        yRes=resolution,
        dstNodata=TARGET_NODATA,
        resampleAlg="near",
        creationOptions=["COMPRESS=DEFLATE"],
        outputType=gdal.GDT_Float32,
    )
    if warped is None:
        raise RuntimeError(f"Unable to warp VIIRS FAPAR mosaic for {asset_time.isoformat()}")
    warped = None

    with rasterio.open(target_path, "r+") as dst:
        data = dst.read(1).astype("float32", copy=False)
        valid = np.isfinite(data) & (data >= RAW_VALID_MIN) & (data <= RAW_VALID_MAX)
        data = np.where(valid, data * SCALE_FACTOR, TARGET_NODATA).astype("float32", copy=False)
        data = np.where((data >= VALID_MIN) & (data <= VALID_MAX), data, TARGET_NODATA).astype("float32", copy=False)
        dst.write(data, 1)
    return target_path


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    output_root = data_dir / "door" / "viirs"
    source_root = output_root / "source"
    rendered_root = output_root / "rendered"
    for stale_dir in (source_root, rendered_root):
        if stale_dir.exists():
            shutil.rmtree(stale_dir)

    opener = earthdata_opener()
    lookback_assets = env_int("DOOR_VIIRS_LOOKBACK_ASSETS", 4)
    granule_groups = latest_granule_groups()

    assets: list[tuple[datetime, str]] = []
    for asset_time, granules in list(granule_groups.items())[:lookback_assets]:
        try:
            h5_paths: list[Path] = []
            for granule_id, url in granules:
                h5_paths.append(
                    download_file(
                        opener,
                        url,
                        source_root / asset_time.strftime("%Y/%m/%d") / granule_id,
                    )
                )
            tif_path = write_fapar_mosaic(output_root, h5_paths, asset_time)
            cog_path = to_cog(tif_path, f"door_viirs_fapar_{asset_time.strftime('%Y%m%d')}")
            assets.append((asset_time, f"file://{cog_path.as_posix()}"))
            print(f"Prepared VIIRS asset for {asset_time.isoformat()} using {len(h5_paths)} tiles")
        except Exception as exc:
            print(f"Skipping VIIRS asset group {asset_time.isoformat()}: {exc}")

    if not assets:
        raise RuntimeError("VIIRS FAPAR did not produce any assets")

    register_assets(
        database_url,
        DATASET_ID,
        VARIABLE_KEY,
        assets,
        8 * 24 * 3600,
        "Direct VIIRS/NPP FAPAR 8-day composites via NASA LP DAAC Earthdata CMR granules.",
    )
    print(f"Registered {len(assets)} VIIRS FAPAR assets")


if __name__ == "__main__":
    main()
