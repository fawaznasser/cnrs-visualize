import os
from datetime import datetime

import psycopg
import requests


API_ROOT = "https://floodforecasting.googleapis.com/v1"
ENDPOINT = "floodStatus:searchLatestFloodStatusByArea"
TABLE = "public.google_flood_status_points"
DATASET_ID = "88888888-8888-8888-8888-888888888888"
REQUEST_TIMEOUT = int(os.getenv("GOOGLE_FLOOD_TIMEOUT_SECONDS", "45"))
PAGE_SIZE = int(os.getenv("GOOGLE_FLOOD_PAGE_SIZE", "500"))
MAX_PAGES = int(os.getenv("GOOGLE_FLOOD_MAX_PAGES", "20"))
INCLUDE_NON_QUALITY_VERIFIED = os.getenv("GOOGLE_FLOOD_INCLUDE_NON_QUALITY_VERIFIED", "true").lower() in {"1", "true", "yes", "on"}


def parse_region_codes() -> list[str]:
    raw = os.getenv("GOOGLE_FLOOD_REGION_CODES", "US").strip()
    if not raw:
        return ["US"]

    if raw.upper() == "ALL":
        try:
            response = requests.get(
                "https://restcountries.com/v3.1/all?fields=cca2",
                timeout=REQUEST_TIMEOUT,
            )
            response.raise_for_status()
            countries = response.json()
            region_codes = sorted(
                {
                    str(item.get("cca2", "")).strip().upper()
                    for item in countries
                    if str(item.get("cca2", "")).strip()
                }
            )
            return region_codes or ["US"]
        except Exception:
            return ["US"]

    return [
        code.strip().upper()
        for code in raw.split(",")
        if code.strip()
    ]


def parse_time(value: str | None):
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def fetch_region(key: str, region_code: str) -> list[dict]:
    records: list[dict] = []
    page_token = None
    pages = 0
    url = f"{API_ROOT}/{ENDPOINT}?key={key}"

    while pages < MAX_PAGES:
        payload: dict[str, object] = {
            "regionCode": region_code,
            "pageSize": PAGE_SIZE,
            "includeNonQualityVerified": INCLUDE_NON_QUALITY_VERIFIED,
        }
        if page_token:
            payload["pageToken"] = page_token

        response = requests.post(url, json=payload, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        body = response.json()

        records.extend(body.get("floodStatuses", []))
        page_token = body.get("nextPageToken")
        pages += 1
        if not page_token:
            break

    return records


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    key = os.getenv("FLOOD_GOOGLE_API")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")
    if not key:
        raise RuntimeError("FLOOD_GOOGLE_API is not set")

    region_codes = parse_region_codes()
    all_rows: list[tuple] = []
    failed_regions: list[tuple[str, str]] = []
    successful_regions = 0
    for region_code in region_codes:
        try:
            statuses = fetch_region(key, region_code)
            successful_regions += 1
        except Exception as exc:
            failed_regions.append((region_code, str(exc)))
            continue
        for item in statuses:
            location = item.get("gaugeLocation", {})
            lat = location.get("latitude")
            lon = location.get("longitude")
            if lat is None or lon is None:
                continue

            time_range = item.get("forecastTimeRange", {})
            all_rows.append(
                (
                    item.get("gaugeId"),
                    parse_time(item.get("issuedTime")),
                    parse_time(time_range.get("start")),
                    parse_time(time_range.get("end")),
                    item.get("forecastTrend"),
                    item.get("severity"),
                    item.get("source"),
                    item.get("qualityVerified"),
                    region_code,
                    lon,
                    lat,
                )
            )

    # Avoid wiping existing data when API auth/quota/config is broken.
    if successful_regions > 0:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(f"TRUNCATE TABLE {TABLE};")
                if all_rows:
                    cur.executemany(
                        f"""
                        INSERT INTO {TABLE} (
                            gauge_id, issued_time, forecast_start, forecast_end,
                            forecast_trend, severity, source, quality_verified,
                            region_code, geom
                        )
                        VALUES (
                            %s, %s, %s, %s,
                            %s, %s, %s, %s,
                            %s, ST_SetSRID(ST_Point(%s, %s), 4326)
                        )
                        ON CONFLICT (gauge_id, issued_time) DO NOTHING
                        """,
                        all_rows,
                    )
                cur.execute(
                    f"""
                    WITH latest AS (
                        SELECT MAX(issued_time) AS max_issued
                        FROM {TABLE}
                    )
                    UPDATE datasets d
                    SET
                        max_time = latest.max_issued,
                        updated_at = NOW()
                    FROM latest
                    WHERE d.id = %s
                    """,
                    (DATASET_ID,),
                )
                cur.execute(
                    """
                    WITH latest AS (
                        SELECT max_time
                        FROM datasets
                        WHERE id = %s
                    )
                    UPDATE dataset_assets a
                    SET time = latest.max_time
                    FROM latest
                    WHERE a.dataset_id = %s
                      AND a.asset_type = 'vector_table'
                    """,
                    (DATASET_ID, DATASET_ID),
                )
            conn.commit()
    else:
        print("No successful Google Flood API calls; keeping existing rows unchanged.")

    print(
        f"Fetched {len(all_rows)} Google flood status points "
        f"for regions: {', '.join(region_codes)}"
    )
    if failed_regions:
        sample = "; ".join([f"{code}: {msg}" for code, msg in failed_regions[:5]])
        print(f"Failed regions: {len(failed_regions)}. Sample errors -> {sample}")


if __name__ == "__main__":
    main()
