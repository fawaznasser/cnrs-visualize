import os
from datetime import datetime

import psycopg
import requests


BASE_URL = os.getenv("OPEN_METEO_CLIMATE_BASE_URL", "https://climate-api.open-meteo.com/v1/climate")
DATASET_TABLE = "open_meteo_climate_precip_points"
VARIABLE = os.getenv("OPEN_METEO_CLIMATE_VARIABLE", "precipitation_sum")
START_DATE = os.getenv("OPEN_METEO_CLIMATE_START_DATE", "2020-01-01")
END_DATE = os.getenv("OPEN_METEO_CLIMATE_END_DATE", "2020-12-31")
SPACING = float(os.getenv("OPEN_METEO_CLIMATE_SPACING", "5.0"))
BBOX = os.getenv("OPEN_METEO_CLIMATE_BBOX", "90,-180,-90,180")  # north,west,south,east
MODEL = os.getenv("OPEN_METEO_CLIMATE_MODEL", "")
REQUEST_TIMEOUT = int(os.getenv("OPEN_METEO_REQUEST_TIMEOUT_SECONDS", "45"))


def grid_points():
    north, west, south, east = [float(v.strip()) for v in BBOX.split(",")]
    lat = south
    while lat <= north:
        lon = west
        while lon <= east:
            yield round(lat, 6), round(lon, 6)
            lon += SPACING
        lat += SPACING


def fetch_point(lat: float, lon: float) -> dict:
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": START_DATE,
        "end_date": END_DATE,
        "daily": VARIABLE,
        "timezone": "UTC",
    }
    if MODEL:
        params["models"] = MODEL

    response = requests.get(BASE_URL, params=params, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    return response.json()


def to_iso_ts(date_value: str) -> str:
    # Climate API daily time comes as YYYY-MM-DD. Convert to midnight UTC.
    return datetime.strptime(date_value, "%Y-%m-%d").strftime("%Y-%m-%dT00:00:00Z")


def main():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    inserted = 0
    failed_points = 0

    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(f"TRUNCATE TABLE {DATASET_TABLE};")
        conn.commit()

        for lat, lon in grid_points():
            try:
                payload = fetch_point(lat, lon)
                days = payload.get("daily", {}).get("time", [])
                values = payload.get("daily", {}).get(VARIABLE, [])
                if not days or not values:
                    failed_points += 1
                    continue

                rows = []
                for day, value in zip(days, values):
                    if value is None:
                        continue
                    rows.append((to_iso_ts(day), float(value), lon, lat))

                with conn.cursor() as cur:
                    cur.executemany(
                        f"""
                        INSERT INTO {DATASET_TABLE} (time, value, geom)
                        VALUES (%s, %s, ST_SetSRID(ST_Point(%s, %s), 4326))
                        """,
                        rows,
                    )
                conn.commit()
                inserted += len(rows)
            except Exception:
                failed_points += 1

    print(
        f"Inserted {inserted} records into {DATASET_TABLE}. "
        f"Failed grid points: {failed_points}."
    )


if __name__ == "__main__":
    main()
