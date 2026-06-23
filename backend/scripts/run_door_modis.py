import http.cookiejar
import json
import os
import re
import shutil
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from http.client import RemoteDisconnected
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin
from osgeo import gdal

import sys

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.raster_utils import to_cog
from scripts.door_forecast_common import env_float, env_int, register_assets


DATASET_ID = "13131313-1313-1313-1313-131313131313"
VARIABLE_KEY = "snow"
PRODUCT = "MOD10A1F"
ME_LON_LEFT = 25.0
ME_LON_RIGHT = 65.0
ME_LAT_BOTTOM = 10.0
ME_LAT_TOP = 43.0
DEFAULT_RESOLUTION = 0.02
SOURCE_NODATA = 255
TARGET_NODATA = -9999.0
VALID_MIN = 0
VALID_MAX = 100
MODIS_RADIUS = 6371007.181
MODIS_TILE_SIZE = 1111950.5196666666
MODIS_X_MIN = -20015109.354
MODIS_Y_MAX = 10007554.677
GRANULE_TILE_PATTERN = re.compile(r"\.h(?P<h>\d{2})v(?P<v>\d{2})\.")


def earthdata_opener() -> urllib.request.OpenerDirector:
    username = (
        os.getenv("MODIS_EARTHDATA_USERNAME")
        or os.getenv("EARTHDATA_USERNAME")
        or os.getenv("SMAP_EARTHDATA_USERNAME")
    )
    password = (
        os.getenv("MODIS_EARTHDATA_PASSWORD")
        or os.getenv("EARTHDATA_PASSWORD")
        or os.getenv("SMAP_EARTHDATA_PASSWORD")
    )
    if not username or not password:
        raise RuntimeError(
            "MODIS_EARTHDATA_USERNAME/MODIS_EARTHDATA_PASSWORD, "
            "EARTHDATA_USERNAME/EARTHDATA_PASSWORD, or "
            "SMAP_EARTHDATA_USERNAME/SMAP_EARTHDATA_PASSWORD must be set for MODIS"
        )

    password_manager = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    password_manager.add_password(None, "https://urs.earthdata.nasa.gov", username, password)
    password_manager.add_password(None, "https://data.nsidc.earthdatacloud.nasa.gov", username, password)
    password_manager.add_password(None, "https://data.lpdaac.earthdatacloud.nasa.gov", username, password)
    cookies = http.cookiejar.CookieJar()
    return urllib.request.build_opener(
        urllib.request.HTTPBasicAuthHandler(password_manager),
        urllib.request.HTTPCookieProcessor(cookies),
    )


def cmr_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=120) as response:
        return json.load(response)


def latest_available_day() -> date:
    params = [
        ("short_name", PRODUCT),
        ("page_size", "1"),
        ("sort_key[]", "-start_date"),
        ("version", "061"),
        ("version", "61"),
    ]
    url = "https://cmr.earthdata.nasa.gov/search/granules.json?" + urllib.parse.urlencode(params)
    payload = cmr_json(url)
    entries = payload.get("feed", {}).get("entry", [])
    if not entries:
        raise RuntimeError("No MODIS Snow granules returned by CMR")

    granule_id = entries[0].get("producer_granule_id", "")
    stamp = granule_id.split(".")[1]
    return datetime.strptime(stamp, "A%Y%j").date()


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
        if href.endswith(".hdf") or href.endswith(".h5"):
            return href
    return None


def day_granules(target_day: date) -> list[tuple[str, str]]:
    start = datetime.combine(target_day, datetime.min.time(), tzinfo=timezone.utc)
    end = start + timedelta(days=1) - timedelta(seconds=1)
    params = [
        ("short_name", PRODUCT),
        ("page_size", "400"),
        ("sort_key[]", "producer_granule_id"),
        ("version", "061"),
        ("version", "61"),
        ("temporal[]", f"{start.strftime('%Y-%m-%dT%H:%M:%SZ')},{end.strftime('%Y-%m-%dT%H:%M:%SZ')}"),
    ]
    url = "https://cmr.earthdata.nasa.gov/search/granules.json?" + urllib.parse.urlencode(params)
    payload = cmr_json(url)

    granules: list[tuple[str, str]] = []
    for entry in payload.get("feed", {}).get("entry", []):
        granule_id = entry.get("producer_granule_id")
        if not granule_id:
            continue
        if not intersects_middle_east(granule_id):
            continue
        data_link = pick_data_link(entry)
        if data_link:
            granules.append((granule_id, data_link))
    return granules


def download_hdf(opener: urllib.request.OpenerDirector, url: str, target_path: Path) -> Path:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if target_path.exists() and target_path.stat().st_size > 0:
        return target_path

    last_error: Exception | None = None
    for attempt in range(1, 5):
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            with opener.open(url, timeout=300) as response, open(target_path, "wb") as target:
                shutil.copyfileobj(response, target)
            return target_path
        except Exception as exc:
            last_error = exc
            if target_path.exists():
                target_path.unlink()
            print(f"MODIS download retry {attempt}/4 failed for {target_path.name}: {exc}")
            if not isinstance(exc, RemoteDisconnected):
                continue
    raise RuntimeError(f"Unable to download MODIS granule {target_path.name}") from last_error


def write_daily_mosaic(output_root: Path, hdf_paths: list[Path], asset_day: date) -> Path:
    lon_left = env_float("DOOR_MODIS_LON_LEFT", ME_LON_LEFT)
    lon_right = env_float("DOOR_MODIS_LON_RIGHT", ME_LON_RIGHT)
    lat_bottom = env_float("DOOR_MODIS_LAT_BOTTOM", ME_LAT_BOTTOM)
    lat_top = env_float("DOOR_MODIS_LAT_TOP", ME_LAT_TOP)
    resolution = env_float("DOOR_MODIS_RESOLUTION", DEFAULT_RESOLUTION)
    target_path = output_root / "rendered" / asset_day.strftime("%Y/%m/%d") / f"modis_snow_{asset_day.strftime('%Y%m%d')}.tif"
    target_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path = output_root / "tmp" / f"modis_snow_{asset_day.strftime('%Y%m%d')}_raw.tif"
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    if target_path.exists():
        target_path.unlink()
    if raw_path.exists():
        raw_path.unlink()

    subdatasets = [
        f"HDF4_EOS:EOS_GRID:{hdf_path.as_posix()}:MOD_Grid_Snow_500m:CGF_NDSI_Snow_Cover"
        for hdf_path in hdf_paths
    ]
    vrt_path = output_root / "tmp" / f"modis_snow_{asset_day.strftime('%Y%m%d')}.vrt"
    vrt_path.parent.mkdir(parents=True, exist_ok=True)
    vrt = gdal.BuildVRT(str(vrt_path), subdatasets)
    if vrt is None:
        raise RuntimeError(f"Unable to build MODIS VRT for {asset_day.isoformat()}")
    vrt = None

    warped = gdal.Warp(
        str(raw_path),
        str(vrt_path),
        format="GTiff",
        dstSRS="EPSG:4326",
        outputBounds=[lon_left, lat_bottom, lon_right, lat_top],
        xRes=resolution,
        yRes=resolution,
        srcNodata=SOURCE_NODATA,
        dstNodata=TARGET_NODATA,
        resampleAlg="near",
        creationOptions=["TILED=YES"],
        outputType=gdal.GDT_Float32,
    )
    if warped is None:
        raise RuntimeError(f"Unable to warp MODIS snow mosaic for {asset_day.isoformat()}")
    warped.FlushCache()
    warped = None
    if not raw_path.exists():
        raise RuntimeError(
            f"GDAL warp did not create the expected MODIS raster for {asset_day.isoformat()}: {raw_path}"
        )

    with rasterio.open(raw_path) as src:
        mosaic = src.read(1)
        valid = (mosaic >= VALID_MIN) & (mosaic <= VALID_MAX)
        mosaic = np.where(valid, mosaic, TARGET_NODATA).astype("float32", copy=False)
        profile = src.profile.copy()

    profile.update(
        driver="GTiff",
        dtype="float32",
        nodata=TARGET_NODATA,
        compress="deflate",
        tiled=True,
    )
    with rasterio.open(target_path, "w", **profile) as dst:
        dst.write(mosaic, 1)
    raw_path.unlink(missing_ok=True)
    return target_path


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    output_root = data_dir / "door" / "modis"
    source_root = output_root / "source"
    rendered_root = output_root / "rendered"
    for stale_dir in (source_root, rendered_root):
        if stale_dir.exists():
            shutil.rmtree(stale_dir)

    lookback_days = env_int("DOOR_MODIS_LOOKBACK_DAYS", 7)
    latest_day = latest_available_day()
    opener = earthdata_opener()

    assets: list[tuple[datetime, str]] = []
    for offset in range(lookback_days):
        asset_day = latest_day - timedelta(days=offset)
        try:
            granules = day_granules(asset_day)
            if not granules:
                continue

            hdf_paths: list[Path] = []
            for granule_id, url in granules:
                hdf_paths.append(
                    download_hdf(
                        opener,
                        url,
                        source_root / asset_day.strftime("%Y/%m/%d") / granule_id,
                    )
                )
            tif_path = write_daily_mosaic(output_root, hdf_paths, asset_day)
            cog_path = to_cog(tif_path, f"door_modis_snow_{asset_day.strftime('%Y%m%d')}")
            asset_time = datetime.combine(asset_day, datetime.min.time(), tzinfo=timezone.utc)
            assets.append((asset_time, f"file://{cog_path.as_posix()}"))
        except Exception as exc:
            print(f"Skipping MODIS day {asset_day.isoformat()} after processing error: {exc}")
            continue

    if not assets:
        raise RuntimeError("MODIS Snow did not produce any daily assets")

    register_assets(
        database_url,
        DATASET_ID,
        VARIABLE_KEY,
        assets,
        86400,
        "Direct MODIS Terra daily cloud-gap-filled snow cover via NSIDC Earthdata CMR granules.",
    )
    print(f"Registered {len(assets)} MODIS snow assets")


if __name__ == "__main__":
    main()
