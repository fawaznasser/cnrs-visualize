import csv
import io
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import psycopg
import rasterio
import requests
from rasterio.transform import from_origin

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.raster_utils import to_cog


DATASET_ID = "16161616-1616-1616-1616-161616161616"
VARIABLE_KEY = "precipitation_daily"
BASE_URL = os.getenv(
    "NASA_POWER_BASE_URL",
    "https://power.larc.nasa.gov/api/temporal/daily/regional",
)
POINT_URL = os.getenv(
    "NASA_POWER_POINT_BASE_URL",
    "https://power.larc.nasa.gov/api/temporal/daily/point",
)
VARIABLE = os.getenv("NASA_POWER_VARIABLE", "PRECTOTCORR")
COMMUNITY = os.getenv("NASA_POWER_COMMUNITY", "AG")
LOOKBACK_DAYS = int(os.getenv("NASA_POWER_LOOKBACK_DAYS", "14"))
REQUEST_TIMEOUT = int(os.getenv("NASA_POWER_REQUEST_TIMEOUT_SECONDS", "120"))
MAX_RETRIES = int(os.getenv("NASA_POWER_MAX_RETRIES", "6"))
WORKERS = int(os.getenv("NASA_POWER_WORKERS", "2"))
LAT_CHUNK_SIZE = float(os.getenv("NASA_POWER_LAT_CHUNK_SIZE", "10"))
LON_CHUNK_SIZE = float(os.getenv("NASA_POWER_LON_CHUNK_SIZE", "10"))
OUTPUT_NAME = os.getenv("NASA_POWER_OUTPUT_NAME", "nasa_power_precip_latest")
REFERENCE_LAT = float(os.getenv("NASA_POWER_REFERENCE_LAT", "33.9"))
REFERENCE_LON = float(os.getenv("NASA_POWER_REFERENCE_LON", "35.5"))
NODATA = float(os.getenv("NASA_POWER_NODATA", "-9999"))


def _chunk_ranges(start: float, stop: float, size: float):
    current = start
    while current < stop - 1e-9:
        upper = min(current + size, stop)
        yield current, upper
        current = upper


def _global_chunks():
    for lat_min, lat_max in _chunk_ranges(-90.0, 90.0, LAT_CHUNK_SIZE):
        for lon_min, lon_max in _chunk_ranges(-180.0, 180.0, LON_CHUNK_SIZE):
            yield lat_min, lat_max, lon_min, lon_max


def _available_days() -> list[str]:
    end_date = datetime.now(timezone.utc).date() - timedelta(days=1)
    start_date = end_date - timedelta(days=LOOKBACK_DAYS)
    params = {
        "parameters": VARIABLE,
        "latitude": REFERENCE_LAT,
        "longitude": REFERENCE_LON,
        "start": start_date.strftime("%Y%m%d"),
        "end": end_date.strftime("%Y%m%d"),
        "format": "JSON",
        "community": COMMUNITY,
        "time-standard": "UTC",
    }
    response = None
    for attempt in range(1, MAX_RETRIES + 1):
        response = requests.get(POINT_URL, params=params, timeout=REQUEST_TIMEOUT)
        if response.status_code == 429:
            time.sleep(15 * attempt)
            continue
        response.raise_for_status()
        break
    if response is None or response.status_code >= 400:
        raise RuntimeError("NASA POWER day discovery failed after retries")
    values = response.json().get("properties", {}).get("parameter", {}).get(VARIABLE, {})
    days = [
        day
        for day in sorted(values.keys())
        if values.get(day) is not None and values.get(day) > -900
    ]
    if not days:
        raise RuntimeError("NASA POWER did not return any recent precipitation values")
    return days


def _fetch_chunk(start_day: str, end_day: str, lat_min: float, lat_max: float, lon_min: float, lon_max: float):
    params = {
        "parameters": VARIABLE,
        "community": COMMUNITY,
        "longitude-min": lon_min,
        "longitude-max": lon_max,
        "latitude-min": lat_min,
        "latitude-max": lat_max,
        "start": start_day,
        "end": end_day,
        "format": "CSV",
        "time-standard": "UTC",
    }

    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = requests.get(BASE_URL, params=params, timeout=REQUEST_TIMEOUT)
            if response.status_code == 429:
                time.sleep(15 * attempt)
                continue
            response.raise_for_status()
            return _parse_csv(response.text)
        except Exception as exc:
            last_error = exc
            time.sleep(min(10, attempt * 2))
    raise RuntimeError(
        f"NASA POWER chunk failed for lat {lat_min}:{lat_max}, lon {lon_min}:{lon_max}: {last_error}"
    )


def _parse_csv(text: str):
    marker = "LAT,LON,YEAR,DOY,"
    start_idx = text.find(marker)
    if start_idx == -1:
        raise RuntimeError("Unexpected NASA POWER CSV response format")

    rows_by_day: dict[str, dict[tuple[float, float], float]] = {}
    reader = csv.DictReader(io.StringIO(text[start_idx:]))
    for row in reader:
        try:
            lat = round(float(row["LAT"]), 6)
            lon = round(float(row["LON"]), 6)
            value = float(row[VARIABLE])
            day = datetime.strptime(
                f"{int(row['YEAR'])}{int(row['DOY']):03d}", "%Y%j"
            ).strftime("%Y%m%d")
        except (KeyError, TypeError, ValueError):
            continue
        if value <= -900:
            continue
        rows_by_day.setdefault(day, {})[(lat, lon)] = value
    if not rows_by_day:
        raise RuntimeError("No valid rows parsed from NASA POWER CSV response")
    return rows_by_day


def _resolution(values: list[float]) -> float:
    diffs = sorted(
        {
            round(values[idx + 1] - values[idx], 6)
            for idx in range(len(values) - 1)
            if values[idx + 1] - values[idx] > 0
        }
    )
    if not diffs:
        raise RuntimeError("Could not infer grid resolution from NASA POWER coordinates")
    return diffs[0]


def _build_raster(day: str, rows: dict[tuple[float, float], float]) -> tuple[Path, int, int]:
    lats = sorted({lat for lat, _ in rows.keys()})
    lons = sorted({lon for _, lon in rows.keys()})
    lat_res = _resolution(lats)
    lon_res = _resolution(lons)

    data = np.full((len(lats), len(lons)), NODATA, dtype=np.float32)
    lat_index = {lat: idx for idx, lat in enumerate(reversed(lats))}
    lon_index = {lon: idx for idx, lon in enumerate(lons)}

    for (lat, lon), value in rows.items():
        data[lat_index[lat], lon_index[lon]] = value

    transform = from_origin(
        min(lons) - lon_res / 2.0,
        max(lats) + lat_res / 2.0,
        lon_res,
        lat_res,
    )

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = raw_dir / f"{OUTPUT_NAME}_{day}.tif"

    profile = {
        "driver": "GTiff",
        "height": data.shape[0],
        "width": data.shape[1],
        "count": 1,
        "dtype": "float32",
        "crs": "EPSG:4326",
        "transform": transform,
        "nodata": NODATA,
        "compress": "deflate",
    }
    with rasterio.open(tmp_path, "w", **profile) as dst:
        dst.write(data, 1)

    cog_path = to_cog(tmp_path, f"{OUTPUT_NAME}_{day}")
    return cog_path, len(lats), len(lons)


def _register_assets(database_url: str, assets: list[tuple[datetime, str]]) -> None:
    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE datasets
                SET data_type = 'raster',
                    format = 'COG',
                    notes = 'Global daily precipitation raster from NASA POWER'
                WHERE id = %s
                """,
                (DATASET_ID,),
            )
            cur.execute(
                """
                UPDATE dataset_variables
                SET style_default = %s::jsonb
                WHERE dataset_id = %s AND variable_key = %s
                """,
                (
                    '{"nodata":-9999,"rescale":[0,50],"colormap":"blues","opacity":0.82}',
                    DATASET_ID,
                    VARIABLE_KEY,
                ),
            )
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
                [
                    (DATASET_ID, VARIABLE_KEY, asset_time, asset_uri)
                    for asset_time, asset_uri in assets
                ],
            )
        conn.commit()


def main():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    days = _available_days()
    start_day = days[0]
    end_day = days[-1]
    chunks = list(_global_chunks())
    rows_by_day = {day: {} for day in days}
    failures = []

    with ThreadPoolExecutor(max_workers=WORKERS) as executor:
        futures = {
            executor.submit(_fetch_chunk, start_day, end_day, lat_min, lat_max, lon_min, lon_max): (
                lat_min,
                lat_max,
                lon_min,
                lon_max,
            )
            for lat_min, lat_max, lon_min, lon_max in chunks
        }
        for future in as_completed(futures):
            chunk = futures[future]
            try:
                chunk_rows = future.result()
                for day, values in chunk_rows.items():
                    if day in rows_by_day:
                        rows_by_day[day].update(values)
            except Exception as exc:
                failures.append(f"{chunk}: {exc}")

    if failures:
        preview = "\n".join(failures[:5])
        raise RuntimeError(
            f"NASA POWER global raster build failed for {len(failures)} chunks.\n{preview}"
        )

    assets = []
    latest_time = None
    latest_uri = None
    latest_shape = None
    for day in days:
        rows = rows_by_day.get(day) or {}
        if not rows:
            continue
        asset_time = datetime.strptime(day, "%Y%m%d").replace(tzinfo=timezone.utc)
        cog_path, height, width = _build_raster(day, rows)
        uri = f"file://{cog_path.as_posix()}"
        assets.append((asset_time, uri))
        latest_time = asset_time
        latest_uri = uri
        latest_shape = (width, height, len(rows))

    if not assets:
        raise RuntimeError("NASA POWER did not yield any raster assets")

    _register_assets(database_url, assets)

    print(
        f"Built {len(assets)} NASA POWER raster assets from {len(chunks)} chunks. "
        f"Latest: {latest_uri} @ {latest_time.isoformat()} with "
        f"{latest_shape[2]} cells ({latest_shape[0]}x{latest_shape[1]})"
    )


if __name__ == "__main__":
    main()
