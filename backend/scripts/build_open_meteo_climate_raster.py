import os
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import psycopg


DATASET_ID = "77777777-7777-7777-7777-777777777777"
VARIABLE_KEY = "precipitation_sum"
TABLE_NAME = "public.open_meteo_climate_precip_points"
OUTPUT_NAME = "open_meteo_climate_precip_latest.tif"


def _pg_gdal_dsn(database_url: str) -> str:
    parsed = urlparse(database_url)
    if parsed.scheme not in {"postgres", "postgresql"}:
        raise RuntimeError("DATABASE_URL must be a PostgreSQL URL")

    dbname = parsed.path.lstrip("/")
    host = parsed.hostname or "db"
    port = parsed.port or 5432
    user = parsed.username or "climate"
    password = parsed.password or "climate"
    return f"PG:host={host} port={port} dbname={dbname} user={user} password={password}"


def _run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True)


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    cog_dir = data_dir / "cog"
    cog_dir.mkdir(parents=True, exist_ok=True)
    temp_tif = cog_dir / "_open_meteo_climate_precip_tmp.tif"
    output_tif = cog_dir / OUTPUT_NAME

    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT MAX(time) FROM {TABLE_NAME}")
            latest_time = cur.fetchone()[0]
            if latest_time is None:
                raise RuntimeError(f"No rows found in {TABLE_NAME}")

            cur.execute(
                f"SELECT COUNT(*) FROM {TABLE_NAME} WHERE time = %s",
                (latest_time,),
            )
            latest_count = cur.fetchone()[0]

    print(f"Building raster for {latest_time.isoformat()} from {latest_count} points")

    dsn = _pg_gdal_dsn(database_url)
    sql = (
        "SELECT geom, value FROM public.open_meteo_climate_precip_points "
        f"WHERE time = TIMESTAMPTZ '{latest_time.isoformat()}' AND value IS NOT NULL"
    )

    _run(
        [
            "gdal_grid",
            "-of",
            "GTiff",
            "-ot",
            "Float32",
            "-a",
            "invdist:power=2.0:smoothing=1.0",
            "-zfield",
            "value",
            "-txe",
            "-180",
            "180",
            "-tye",
            "-90",
            "90",
            "-outsize",
            "1440",
            "720",
            "-a_srs",
            "EPSG:4326",
            "-sql",
            sql,
            dsn,
            str(temp_tif),
        ]
    )

    _run(
        [
            "gdal_translate",
            "-of",
            "COG",
            "-co",
            "COMPRESS=DEFLATE",
            "-co",
            "PREDICTOR=2",
            "-co",
            "LEVEL=6",
            str(temp_tif),
            str(output_tif),
        ]
    )

    if temp_tif.exists():
        temp_tif.unlink()

    uri = f"file://{output_tif}"

    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE datasets
                SET data_type = 'raster',
                    format = 'COG',
                    notes = 'Open-Meteo climate precipitation interpolated raster from sampled points'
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
                ('{"nodata":0,"rescale":[0,20],"colormap":"viridis","opacity":0.8}', DATASET_ID, VARIABLE_KEY),
            )
            cur.execute(
                """
                DELETE FROM dataset_assets
                WHERE dataset_id = %s AND variable_key = %s
                """,
                (DATASET_ID, VARIABLE_KEY),
            )
            cur.execute(
                """
                INSERT INTO dataset_assets (dataset_id, variable_key, asset_type, time, uri)
                VALUES (%s, %s, 'raster_cog', %s, %s)
                """,
                (DATASET_ID, VARIABLE_KEY, latest_time, uri),
            )
        conn.commit()

    print(f"Raster ready: {uri}")


if __name__ == "__main__":
    main()
