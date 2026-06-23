import json
import os
import stat
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import psycopg
import rasterio
import requests
from rasterio.mask import mask
from rasterio.transform import from_origin

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.raster_utils import to_cog


DATASET_ID = "e5e5e5e5-e5e5-e5e5-e5e5-e5e5e5e5e5e5"
VARIABLE_KEY = "soil_moisture"
ME_LON_LEFT = 25.0
ME_LON_RIGHT = 65.0
ME_LAT_BOTTOM = 10.0
ME_LAT_TOP = 43.0


def env_float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


def env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def ensure_netrc() -> None:
    username = os.getenv("SMAP_EARTHDATA_USERNAME")
    password = os.getenv("SMAP_EARTHDATA_PASSWORD")
    if not username or not password:
        raise RuntimeError("SMAP_EARTHDATA_USERNAME and SMAP_EARTHDATA_PASSWORD must be set")

    home = Path(os.getenv("HOME", "/root"))
    netrc_path = home / ".netrc"
    netrc_path.write_text(
        f"machine urs.earthdata.nasa.gov login {username} password {password}\n",
        encoding="utf-8",
    )
    netrc_path.chmod(stat.S_IRUSR | stat.S_IWUSR)


def build_reference_raster(path: Path) -> None:
    lon_left = env_float("DOOR_SMAP_LON_LEFT", ME_LON_LEFT)
    lon_right = env_float("DOOR_SMAP_LON_RIGHT", ME_LON_RIGHT)
    lat_bottom = env_float("DOOR_SMAP_LAT_BOTTOM", ME_LAT_BOTTOM)
    lat_top = env_float("DOOR_SMAP_LAT_TOP", ME_LAT_TOP)
    resolution = env_float("DOOR_SMAP_REFERENCE_RESOLUTION", 0.05)

    width = max(1, int(round((lon_right - lon_left) / resolution)))
    height = max(1, int(round((lat_top - lat_bottom) / resolution)))
    transform = from_origin(lon_left, lat_top, resolution, resolution)
    data = np.full((height, width), 255, dtype=np.uint8)

    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=height,
        width=width,
        count=1,
        dtype="uint8",
        crs="EPSG:4326",
        transform=transform,
        nodata=0,
        compress="deflate",
    ) as dst:
        dst.write(data, 1)


def build_config(config_path: Path, output_root: Path, reference_raster: Path) -> None:
    config = {
        "algorithm": {
            "flags": {
                "downloading_mp": False,
                "cleaning_dynamic_data_source": False,
                "cleaning_dynamic_data_ancillary_global": False,
                "cleaning_dynamic_data_ancillary_domain": False,
                "cleaning_dynamic_data_outcome": False,
                "cleaning_dynamic_data_tmp": True,
            },
            "ancillary": {
                "domain": os.getenv("DOOR_SMAP_DOMAIN", "middle_east"),
                "process_mp": 1,
            },
            "general": {
                "title": "Satellite SMAP - CNRS pipeline",
                "source": "c-hydro/door",
                "algorithm": "DOOR SMAP wrapper",
            },
            "template": {
                "var_name": "string_variable",
                "group_name": "string_group",
                "file_name": "string_filename",
                "domain": "string_domain",
                "source_sub_path_time": "%Y/%m/%d/",
                "source_datetime": "%Y%m%dT%H%M%S",
                "ancillary_sub_path_time": "%Y/%m/%d/",
                "ancillary_datetime": "%Y%m%d%H%M",
                "outcome_sub_path_time": "%Y/%m/%d/",
                "outcome_datetime": "%Y%m%d%H%M",
                "run_datetime": "%Y%m%d",
            },
        },
        "product": {
            "short_name": ["SPL4SMGP"],
            "version": [os.getenv("DOOR_SMAP_VERSION", "008")],
            "template_root": ["HDF5:{file_name}://Geophysical_Data/{var_name}"],
            "template_vars_data": [["sm_rootzone"]],
            "template_group_data": [["soil_moisture"]],
        },
        "data": {
            "static": {
                "bounding_box": {
                    "lon_right": env_float("DOOR_SMAP_LON_RIGHT", ME_LON_RIGHT),
                    "lon_left": env_float("DOOR_SMAP_LON_LEFT", ME_LON_LEFT),
                    "lat_bottom": env_float("DOOR_SMAP_LAT_BOTTOM", ME_LAT_BOTTOM),
                    "lat_top": env_float("DOOR_SMAP_LAT_TOP", ME_LAT_TOP),
                },
                "geo_file": {
                    "folder": str(reference_raster.parent),
                    "filename": reference_raster.name,
                },
            },
            "dynamic": {
                "time": {
                    "time_forecast_period": 0,
                    "time_forecast_frequency": "H",
                    "time_observed_period": env_int("DOOR_SMAP_OBSERVED_PERIOD", 8),
                    "time_observed_frequency": os.getenv("DOOR_SMAP_OBSERVED_FREQUENCY", "3H"),
                    "time_rounding": os.getenv("DOOR_SMAP_TIME_ROUNDING", "3H"),
                    "time_format": "%Y-%m-%dT%H:%M:%SZ",
                },
                "url": {
                    "cmr_url": ["https://cmr.earthdata.nasa.gov"],
                    "urs_url": ["https://urs.earthdata.nasa.gov"],
                    "cmr_page_size": [2000],
                    "url_list": [[]],
                    "polygon": [""],
                    "filename_filter": [""],
                    "cmr_file_url": [
                        "{0}/search/granules.json?provider="
                        + os.getenv("DOOR_SMAP_PROVIDER", "NSIDC_CPRD")
                        + "&sort_key[]=start_date&sort_key[]=producer_granule_id&scroll=true&page_size={1}"
                    ],
                },
                "source": {
                    "filename": ["SMAP_L4_SM_gph_{source_datetime}_Vv4030_001.h5"],
                    "folder": [str(output_root / "source" / "{source_sub_path_time}")],
                },
                "ancillary": {
                    "global": {
                        "filename": ["smap_ancillary_{ancillary_datetime}_{var_name}_global.tiff"],
                        "folder": [str(output_root / "ancillary" / "global" / "{ancillary_sub_path_time}")],
                    },
                    "domain": {
                        "filename": ["smap_ancillary_{ancillary_datetime}_{var_name}_{domain}.tiff"],
                        "folder": [str(output_root / "ancillary" / "domain" / "{ancillary_sub_path_time}")],
                    },
                },
                "outcome": {
                    "filename": ["smap_{outcome_datetime}_{var_name}_{domain}.tiff"],
                    "folder": [str(output_root / "outcome" / "{group_name}" / "{outcome_sub_path_time}")],
                },
            },
            "log": {
                "filename": "door_downloader_smap.txt",
                "folder": str(output_root / "logs"),
            },
            "library": {"filename": "", "folder": ""},
            "bin": {"filename": "", "folder": ""},
        },
        "time": {
            "time_now": None,
            "time_period": env_int("DOOR_SMAP_RUN_PERIOD", 2),
            "time_frequency": os.getenv("DOOR_SMAP_RUN_FREQUENCY", "D"),
            "time_rounding": os.getenv("DOOR_SMAP_TIME_ROUNDING", "3H"),
        },
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")


def earthdata_versions(version: str) -> list[str]:
    return [version, f"{int(version):02d}", str(int(version))]


def resolve_run_time() -> str:
    explicit_run_time = os.getenv("DOOR_SMAP_RUN_TIME")
    if explicit_run_time:
        return explicit_run_time

    provider = os.getenv("DOOR_SMAP_PROVIDER", "NSIDC_CPRD")
    version = os.getenv("DOOR_SMAP_VERSION", "008")
    url = (
        "https://cmr.earthdata.nasa.gov/search/granules.json"
        f"?provider={provider}"
        "&page_size=1"
        "&sort_key[]=-start_date"
        "&short_name=SPL4SMGP"
        f"&version={version}"
        f"&version={int(version):02d}"
        f"&version={int(version)}"
    )
    with urllib.request.urlopen(url) as response:
        payload = json.load(response)

    entries = payload.get("feed", {}).get("entry", [])
    if not entries:
        raise RuntimeError("Unable to resolve latest SMAP granule from Earthdata")

    granule_id = entries[0]["producer_granule_id"]
    timestamp = granule_id.split("_")[4]
    run_time = datetime.strptime(timestamp, "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
    return run_time.strftime("%Y-%m-%d %H:%M")


def query_candidate_granules(run_time: str) -> list[tuple[str, str]]:
    provider = os.getenv("DOOR_SMAP_PROVIDER", "NSIDC_CPRD")
    version = os.getenv("DOOR_SMAP_VERSION", "008")
    run_dt = datetime.strptime(run_time, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    start_dt = run_dt.replace(hour=0, minute=0) - timedelta(days=2)
    end_dt = run_dt

    params = [
        f"provider={provider}",
        "sort_key[]=start_date",
        "sort_key[]=producer_granule_id",
        "page_size=50",
        "short_name=SPL4SMGP",
        f"temporal[]={start_dt.strftime('%Y-%m-%dT%H:%M:%SZ')},{end_dt.strftime('%Y-%m-%dT%H:%M:%SZ')}",
        (
            "bounding_box="
            f"{env_float('DOOR_SMAP_LON_LEFT', 35.0)},"
            f"{env_float('DOOR_SMAP_LAT_BOTTOM', 33.0)},"
            f"{env_float('DOOR_SMAP_LON_RIGHT', 36.7)},"
            f"{env_float('DOOR_SMAP_LAT_TOP', 34.8)}"
        ),
    ]
    for candidate in earthdata_versions(version):
        params.append(f"version={candidate}")

    url = "https://cmr.earthdata.nasa.gov/search/granules.json?" + "&".join(params)
    with urllib.request.urlopen(url) as response:
        payload = json.load(response)

    granules: list[tuple[str, str]] = []
    for entry in payload.get("feed", {}).get("entry", []):
        granule_id = entry.get("producer_granule_id")
        if not granule_id:
            continue
        for link in entry.get("links", []):
            href = link.get("href", "")
            rel = link.get("rel", "")
            if "data#" in rel and href.endswith(".h5"):
                granules.append((granule_id, href))
                break
    return granules


def prefetch_granules(output_root: Path, run_time: str) -> None:
    username = os.getenv("SMAP_EARTHDATA_USERNAME")
    password = os.getenv("SMAP_EARTHDATA_PASSWORD")
    if not username or not password:
        raise RuntimeError("SMAP_EARTHDATA_USERNAME and SMAP_EARTHDATA_PASSWORD must be set")

    granules = query_candidate_granules(run_time)
    if not granules:
        raise RuntimeError("No candidate SMAP granules were returned for prefetch")

    session = requests.Session()
    session.auth = (username, password)

    for granule_id, href in granules:
        timestamp = granule_id.split("_")[4]
        granule_dt = datetime.strptime(timestamp, "%Y%m%dT%H%M%S")
        dest = (
            output_root
            / "source"
            / granule_dt.strftime("%Y/%m/%d")
            / f"SMAP_L4_SM_gph_{timestamp}_Vv4030_001.h5"
        )
        if dest.exists() and dest.stat().st_size > 0:
            continue

        dest.parent.mkdir(parents=True, exist_ok=True)
        with session.get(href, stream=True, timeout=(30, 300)) as response:
            response.raise_for_status()
            with open(dest, "wb") as file_handle:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        file_handle.write(chunk)


def run_door(config_path: Path, run_time: str) -> None:
    script_path = Path("/app/vendor/door/smap/door_downloader_satellite_smap.py")
    subprocess.run(
        [sys.executable, str(script_path), "-settings_file", str(config_path), "-time", run_time],
        check=True,
    )


def discover_sources(output_root: Path) -> list[tuple[datetime, Path]]:
    sources: list[tuple[datetime, Path]] = []
    for source_path in sorted(output_root.rglob("SMAP_L4_SM_gph_*.h5")):
        timestamp = source_path.stem.split("_")[4]
        try:
            asset_time = datetime.strptime(timestamp, "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        sources.append((asset_time, source_path))
    return sources


def grid_source_granule(source_path: Path, output_root: Path, asset_time: datetime) -> Path:
    lon_left = env_float("DOOR_SMAP_LON_LEFT", ME_LON_LEFT)
    lon_right = env_float("DOOR_SMAP_LON_RIGHT", ME_LON_RIGHT)
    lat_bottom = env_float("DOOR_SMAP_LAT_BOTTOM", ME_LAT_BOTTOM)
    lat_top = env_float("DOOR_SMAP_LAT_TOP", ME_LAT_TOP)
    resolution = env_float("DOOR_SMAP_REFERENCE_RESOLUTION", 0.05)
    nodata_value = -9999.0

    data_subdataset = f'HDF5:{source_path.as_posix()}://Geophysical_Data/sm_rootzone'
    lat_subdataset = f'HDF5:{source_path.as_posix()}://cell_lat'
    lon_subdataset = f'HDF5:{source_path.as_posix()}://cell_lon'

    with rasterio.open(data_subdataset) as data_src, rasterio.open(lat_subdataset) as lat_src, rasterio.open(lon_subdataset) as lon_src:
        values = data_src.read(1).astype("float32", copy=False)
        latitudes = lat_src.read(1).astype("float32", copy=False)
        longitudes = lon_src.read(1).astype("float32", copy=False)

    valid = (
        np.isfinite(values)
        & (values != nodata_value)
        & np.isfinite(latitudes)
        & np.isfinite(longitudes)
        & (longitudes >= lon_left)
        & (longitudes <= lon_right)
        & (latitudes >= lat_bottom)
        & (latitudes <= lat_top)
    )
    if not np.any(valid):
        raise RuntimeError(f"No valid SMAP soil moisture pixels found for {source_path.name}")

    values = values[valid]
    latitudes = latitudes[valid]
    longitudes = longitudes[valid]

    width = max(1, int(round((lon_right - lon_left) / resolution)))
    height = max(1, int(round((lat_top - lat_bottom) / resolution)))

    col_index = np.floor((longitudes - lon_left) / resolution).astype(int)
    row_index = np.floor((lat_top - latitudes) / resolution).astype(int)
    in_bounds = (
        (col_index >= 0)
        & (col_index < width)
        & (row_index >= 0)
        & (row_index < height)
    )
    if not np.any(in_bounds):
        raise RuntimeError(f"No gridded SMAP cells landed inside the Middle East grid for {source_path.name}")

    values = values[in_bounds]
    row_index = row_index[in_bounds]
    col_index = col_index[in_bounds]

    sums = np.zeros((height, width), dtype="float64")
    counts = np.zeros((height, width), dtype="uint32")
    np.add.at(sums, (row_index, col_index), values)
    np.add.at(counts, (row_index, col_index), 1)

    grid = np.full((height, width), nodata_value, dtype="float32")
    populated = counts > 0
    grid[populated] = (sums[populated] / counts[populated]).astype("float32")

    transform = from_origin(lon_left, lat_top, resolution, resolution)
    target_path = (
        output_root
        / "processed"
        / asset_time.strftime("%Y/%m/%d")
        / f"smap_{asset_time.strftime('%Y%m%d%H%M')}_sm_rootzone_middle_east_direct.tif"
    )
    target_path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        target_path,
        "w",
        driver="GTiff",
        height=height,
        width=width,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=nodata_value,
        compress="deflate",
    ) as dst:
        dst.write(grid, 1)

    return target_path


def register_assets(database_url: str, assets: list[tuple[datetime, str]]) -> None:
    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM dataset_assets
                WHERE dataset_id = %s AND variable_key = %s
                """,
                (DATASET_ID, VARIABLE_KEY),
            )
            cur.executemany(
                """
                INSERT INTO dataset_assets (dataset_id, variable_key, asset_type, time, uri)
                VALUES (%s, %s, 'raster_cog', %s, %s)
                """,
                [(DATASET_ID, VARIABLE_KEY, asset_time, asset_uri) for asset_time, asset_uri in assets],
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
                    time_step_seconds = 10800,
                    updated_at = now()
                WHERE id = %s
                """,
                (DATASET_ID, VARIABLE_KEY, DATASET_ID, VARIABLE_KEY, DATASET_ID),
            )
        conn.commit()


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    ensure_netrc()

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    output_root = data_dir / "door" / "smap"
    reference_raster = output_root / "static" / "middle_east_mask.tif"
    config_path = output_root / "door_smap_config.json"
    run_time = resolve_run_time()

    build_reference_raster(reference_raster)
    build_config(config_path, output_root, reference_raster)
    prefetch_granules(output_root, run_time)
    discovered = discover_sources(output_root)
    if not discovered:
        raise RuntimeError("No SMAP source granules were downloaded")

    registered_assets: list[tuple[datetime, str]] = []
    for asset_time, source_path in discovered:
        gridded_path = grid_source_granule(source_path, output_root, asset_time)
        cog_name = f"door_smap_rootzone_{asset_time.strftime('%Y%m%d%H%M')}"
        cog_path = to_cog(gridded_path, cog_name)
        registered_assets.append((asset_time, f"file://{cog_path.as_posix()}"))

    register_assets(database_url, registered_assets)
    print(f"Registered {len(registered_assets)} SMAP assets from DOOR output")


if __name__ == "__main__":
    main()
