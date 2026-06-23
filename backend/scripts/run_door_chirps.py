import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import psycopg

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.raster_utils import to_cog


DATASET_ID = "11111111-1111-1111-1111-111111111111"
VARIABLE_KEY = "precip"
ME_LON_LEFT = 25.0
ME_LON_RIGHT = 65.0
ME_LAT_BOTTOM = 10.0
ME_LAT_TOP = 43.0


def env_float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


def env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def build_config(config_path: Path, output_root: Path) -> None:
    config = {
        "algorithm": {
            "flags": {
                "downloading_mp": False,
                "clean_dynamic_data_ancillary": True,
                "regrid_with_map": False,
                "crop_with_bounding_box": True,
                "fill_with_preliminary_version": True,
            },
            "ancillary": {
                "domain": os.getenv("DOOR_CHIRPS_DOMAIN", "middle_east"),
                "process_mp": 1,
            },
            "template": {
                "folder_datetime_out": "%Y/%m",
                "file_datetime_out": "%Y%m%d",
                "data_daily_time": "%Y.%m.%d",
                "data_monthly_time": "%Y.%m",
                "data_daily_year": "%Y",
            },
            "general": {
                "title": "CHIRPS direct pipeline for CNRS dashboard",
                "source": "c-hydro/door",
                "algorithm": "DOOR CHIRPS wrapper",
            },
        },
        "data": {
            "static": {
                "grid_raster": "",
                "bounding_box": {
                    "lon_right": env_float("DOOR_CHIRPS_LON_RIGHT", ME_LON_RIGHT),
                    "lon_left": env_float("DOOR_CHIRPS_LON_LEFT", ME_LON_LEFT),
                    "lat_bottom": env_float("DOOR_CHIRPS_LAT_BOTTOM", ME_LAT_BOTTOM),
                    "lat_top": env_float("DOOR_CHIRPS_LAT_TOP", ME_LAT_TOP),
                },
            },
            "dynamic": {
                "time": {
                    "time_observed_period": env_int("DOOR_CHIRPS_LOOKBACK_DAYS", 14),
                    "time_observed_frequency": "D",
                    "product_resolution": "daily",
                },
                "product": {
                    "spatial_resolution": os.getenv("DOOR_CHIRPS_SPATIAL_RESOLUTION", "p05"),
                },
                "ancillary": {
                    "folder": str(output_root / "ancillary"),
                },
                "outcome": {
                    "final": {
                        "folder": str(output_root / "final" / "{folder_datetime_out}"),
                        "file_name": "{domain}_final_CHIRPS_{file_datetime_out}.tif",
                    },
                    "preliminar": {
                        "folder": str(output_root / "preliminar" / "{folder_datetime_out}"),
                        "file_name": "{domain}_preliminar_CHIRPS_{file_datetime_out}.tif",
                    },
                },
            },
            "log": {
                "filename": "door_downloader_CHIRPS.txt",
                "folder": str(output_root / "logs"),
            },
        },
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")


def run_door(config_path: Path, run_time: str) -> None:
    script_path = Path("/app/vendor/door/chirps/door_downloader_satellite_chirps.py")
    command = [
        sys.executable,
        str(script_path),
        "-settings_file",
        str(config_path),
        "-time",
        run_time,
    ]
    subprocess.run(command, check=True)


def pick_assets(output_root: Path) -> list[tuple[datetime, Path]]:
    chosen: dict[str, Path] = {}
    for tif_path in sorted(output_root.rglob("*CHIRPS_*.tif")):
        name = tif_path.name
        if "_CHIRPS_" not in name:
            continue
        day = name.rsplit("_", 1)[-1].replace(".tif", "")
        current = chosen.get(day)
        if current is None or "_final_" in name:
            chosen[day] = tif_path

    assets: list[tuple[datetime, Path]] = []
    for day, tif_path in sorted(chosen.items()):
        asset_time = datetime.strptime(day, "%Y%m%d").replace(tzinfo=timezone.utc)
        assets.append((asset_time, tif_path))
    return assets


def register_assets(database_url: str, assets: list[tuple[datetime, str]]) -> None:
    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE datasets
                SET data_type = 'raster',
                    format = 'COG',
                    min_time = (
                        SELECT MIN(time) FROM dataset_assets
                        WHERE dataset_id = %s AND variable_key = %s
                    ),
                    max_time = (
                        SELECT MAX(time) FROM dataset_assets
                        WHERE dataset_id = %s AND variable_key = %s
                    ),
                    time_step_seconds = 86400,
                    notes = 'Direct CHIRPS pipeline via c-hydro/door.'
                WHERE id = %s
                """,
                (DATASET_ID, VARIABLE_KEY, DATASET_ID, VARIABLE_KEY, DATASET_ID),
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

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    output_root = data_dir / "door" / "chirps"
    config_path = output_root / "door_chirps_config.json"
    run_time = os.getenv("DOOR_CHIRPS_RUN_TIME") or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")

    build_config(config_path, output_root)
    run_door(config_path, run_time)

    discovered = pick_assets(output_root)
    if not discovered:
        raise RuntimeError("DOOR CHIRPS did not produce any TIFF outputs")

    registered_assets: list[tuple[datetime, str]] = []
    for asset_time, tif_path in discovered:
        cog_name = f"door_chirps_{asset_time.strftime('%Y%m%d')}"
        cog_path = to_cog(tif_path, cog_name)
        registered_assets.append((asset_time, f"file://{cog_path.as_posix()}"))

    register_assets(database_url, registered_assets)
    print(f"Registered {len(registered_assets)} CHIRPS assets from DOOR output")


if __name__ == "__main__":
    main()
