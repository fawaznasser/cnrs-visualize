import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.raster_utils import to_cog


DATASET_ID = "71717171-7171-7171-7171-717171717171"
VARIABLE_KEY = "precip"
TYPE_PRIORITY = {"early": 0, "late": 1, "final": 2}


def env_float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


def env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def build_config(config_path: Path, output_root: Path) -> None:
    username = os.getenv("IMERG_PPS_USERNAME") or os.getenv("SMAP_EARTHDATA_USERNAME")
    password = os.getenv("IMERG_PPS_PASSWORD") or os.getenv("SMAP_EARTHDATA_PASSWORD")
    if not username or not password:
        raise RuntimeError(
            "IMERG_PPS_USERNAME/IMERG_PPS_PASSWORD or SMAP_EARTHDATA_USERNAME/SMAP_EARTHDATA_PASSWORD must be set"
        )

    config = {
        "algorithm": {
            "flags": {
                "downloading_mp": False,
                "clean_dynamic_data_ancillary": True,
                "download_final_imerg": True,
                "download_late_imerg": True,
                "download_early_imerg": True,
                "use_early_to_fill_late": True,
            },
            "ancillary": {
                "domain": os.getenv("DOOR_IMERG_DOMAIN", "lebanon"),
                "process_mp": 1,
                "gpm_arthurhouhttps_user": username,
                "gpm_arthurhouhttps_pass": password,
                "gpm_jsimpsonhttps_user": username,
                "gpm_jsimpsonhttps_pass": password,
            },
            "template": {
                "folder_datetime_out_final": "%Y/%m/%d",
                "folder_datetime_out_late": "%Y/%m/%d",
                "folder_datetime_out_early": "%Y/%m/%d",
                "file_datetime_out_final": "%Y%m%d%H%M",
                "file_datetime_out_late": "%Y%m%d%H%M",
                "file_datetime_out_early": "%Y%m%d%H%M",
            },
            "general": {
                "title": "IMERG direct pipeline for CNRS dashboard",
                "source": "c-hydro/door",
                "algorithm": "DOOR IMERG wrapper",
            },
        },
        "data": {
            "static": {
                "bounding_box": {
                    "lon_right": env_float("DOOR_IMERG_LON_RIGHT", 36.7),
                    "lon_left": env_float("DOOR_IMERG_LON_LEFT", 35.0),
                    "lat_bottom": env_float("DOOR_IMERG_LAT_BOTTOM", 33.0),
                    "lat_top": env_float("DOOR_IMERG_LAT_TOP", 34.8),
                }
            },
            "dynamic": {
                "time": {
                    "time_observed_period": env_int("DOOR_IMERG_LOOKBACK_HOURS", 48),
                    "time_observed_frequency": os.getenv("DOOR_IMERG_LOOKBACK_FREQUENCY", "H"),
                    "product_frequency": os.getenv("DOOR_IMERG_PRODUCT_FREQUENCY", "30min"),
                },
                "ancillary": {
                    "folder": str(output_root / "ancillary"),
                },
                "outcome": {
                    "final": {
                        "folder": str(output_root / "final" / "{folder_datetime_out_final}"),
                        "file_name": "{domain}_final_imerg_{file_datetime_out_final}_mm_30min.tif",
                    },
                    "late": {
                        "folder": str(output_root / "late" / "{folder_datetime_out_late}"),
                        "file_name": "{domain}_late_imerg_{file_datetime_out_late}_mm_30min.tif",
                    },
                    "early": {
                        "folder": str(output_root / "early" / "{folder_datetime_out_early}"),
                        "file_name": "{domain}_early_imerg_{file_datetime_out_early}_mm_30min.tif",
                    },
                },
            },
            "log": {
                "filename": "door_downloader_imerg.txt",
                "folder": str(output_root / "logs"),
            },
        },
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")


def resolve_run_time() -> str:
    explicit = os.getenv("DOOR_IMERG_RUN_TIME")
    if explicit:
        return explicit
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    rounded_minute = 30 if now.minute >= 30 else 0
    run_time = now.replace(minute=rounded_minute) - timedelta(minutes=30)
    return run_time.strftime("%Y-%m-%d %H:%M")


def run_door(config_path: Path, run_time: str) -> None:
    script_path = Path("/app/vendor/door/imerg/door_downloader_satellite_imerg_v06.py")
    subprocess.run(
        [sys.executable, str(script_path), "-settings_file", str(config_path), "-time", run_time],
        check=True,
    )


def pick_assets(output_root: Path) -> list[tuple[datetime, Path]]:
    chosen: dict[str, tuple[int, Path]] = {}
    for tif_path in sorted(output_root.rglob("*_imerg_*_mm_30min.tif")):
        stem = tif_path.stem
        parts = stem.split("_")
        if len(parts) < 4:
            continue
        run_type = parts[1]
        timestamp = parts[3]
        try:
            datetime.strptime(timestamp, "%Y%m%d%H%M")
        except ValueError:
            continue
        current = chosen.get(timestamp)
        priority = TYPE_PRIORITY.get(run_type, -1)
        if current is None or priority > current[0]:
            chosen[timestamp] = (priority, tif_path)

    assets: list[tuple[datetime, Path]] = []
    for timestamp, (_, tif_path) in sorted(chosen.items()):
        asset_time = datetime.strptime(timestamp, "%Y%m%d%H%M").replace(tzinfo=timezone.utc)
        assets.append((asset_time, tif_path))
    return assets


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
                    time_step_seconds = 1800,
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
    output_root = data_dir / "door" / "imerg"
    config_path = output_root / "door_imerg_config.json"
    run_time = resolve_run_time()

    build_config(config_path, output_root)
    run_door(config_path, run_time)

    discovered = pick_assets(output_root)
    if not discovered:
        raise RuntimeError("DOOR IMERG did not produce any TIFF outputs")

    registered_assets: list[tuple[datetime, str]] = []
    for asset_time, tif_path in discovered:
        cog_name = f"door_imerg_{asset_time.strftime('%Y%m%d%H%M')}"
        cog_path = to_cog(tif_path, cog_name)
        registered_assets.append((asset_time, f"file://{cog_path.as_posix()}"))

    register_assets(database_url, registered_assets)
    print(f"Registered {len(registered_assets)} IMERG assets from DOOR output")


if __name__ == "__main__":
    main()
