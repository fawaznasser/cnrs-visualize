import json
import os
import subprocess
import sys
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

import xarray as xr

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.raster_utils import to_cog
from scripts.door_forecast_common import register_assets, round_cycle, write_dataarray_geotiff


DATASET_ID = "b2b2b2b2-b2b2-b2b2-b2b2-b2b2b2b2b2b2"
VARIABLE_KEY = "precip"
ME_LON_LEFT = 25.0
ME_LON_RIGHT = 65.0
ME_LAT_BOTTOM = 10.0
ME_LAT_TOP = 43.0


def resolve_forecast_hours(run_time: datetime) -> int:
    requested_hours = int(os.getenv("DOOR_ECMWF_FORECAST_HOURS", "48"))
    model_type = os.getenv("DOOR_ECMWF_MODEL_TYPE", "ifs")

    # Keep requests within ECMWF Open Data availability per cycle.
    if model_type == "ifs":
        max_hours = 90 if run_time.hour in {6, 18} else 144
    else:
        max_hours = 144

    return max(3, min(requested_hours, max_hours))


def resolve_run_time_for_horizon(run_time: datetime) -> datetime:
    requested_hours = int(os.getenv("DOOR_ECMWF_FORECAST_HOURS", "48"))
    model_type = os.getenv("DOOR_ECMWF_MODEL_TYPE", "ifs")

    # ECMWF IFS 06/18 runs expose shorter high-res horizons than 00/12.
    if model_type == "ifs" and requested_hours > 90 and run_time.hour in {6, 18}:
        return run_time.replace(hour=run_time.hour - 6)

    return run_time


def build_config(config_path: Path, output_root: Path, run_time: datetime) -> None:
    forecast_hours = resolve_forecast_hours(run_time)

    config = {
        "algorithm": {
            "flags": {"clean_ancillary": True},
            "domain": os.getenv("DOOR_ECMWF_DOMAIN", "middle_east"),
            "template": {
                "outcome_datetime": "%Y/%m/%d",
                "ancillary_datetime": "%Y/%m/%d",
                "filename_datetime": "%Y%m%d%H%M",
            },
        },
        "data": {
            "static": {
                "bounding_box": {
                    "lon_left": float(os.getenv("DOOR_ECMWF_LON_LEFT", str(ME_LON_LEFT))),
                    "lon_right": float(os.getenv("DOOR_ECMWF_LON_RIGHT", str(ME_LON_RIGHT))),
                    "lat_top": float(os.getenv("DOOR_ECMWF_LAT_TOP", str(ME_LAT_TOP))),
                    "lat_bottom": float(os.getenv("DOOR_ECMWF_LAT_BOTTOM", str(ME_LAT_BOTTOM))),
                }
            },
            "dynamic": {
                "input": {"model_type": os.getenv("DOOR_ECMWF_MODEL_TYPE", "ifs")},
                "time": {"time_forecast_period": forecast_hours},
                "variables": {"tp": "tp"},
                "vars_standards": {
                    "convert_temperature_to_C": False,
                    "aggregate_wind_components": False,
                    "decumulate_precipitation": True,
                    "calculate_rh_ground": False,
                    "decumulate_radiation": False,
                },
                "outcome": {
                    "folder": str(output_root / "outcome" / "{outcome_datetime}"),
                    "filename": "{filename_datetime}_ecmwf0p25-{domain}.nc",
                },
                "ancillary": {
                    "folder": str(output_root / "ancillary" / "{ancillary_datetime}"),
                    "filename": "{filename_datetime}_ecmwf0p25-{domain}.grib2",
                },
            },
            "log": {"filename": "door_downloader_ecmwf.txt", "folder": str(output_root / "logs")},
        },
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")


def run_door(config_path: Path, run_time: datetime) -> None:
    script_path = Path("/app/vendor/door/ecmwf/door_downloader_ecmwf_opendata_single_hires.py")
    command = [
        sys.executable,
        str(script_path),
        "-settings_file",
        str(config_path),
        "-time",
        run_time.strftime("%Y-%m-%d %H:%M"),
    ]

    max_attempts = max(1, int(os.getenv("DOOR_ECMWF_MAX_ATTEMPTS", "4")))
    base_backoff_seconds = max(1, int(os.getenv("DOOR_ECMWF_RETRY_BASE_SECONDS", "120")))

    for attempt in range(1, max_attempts + 1):
        result = subprocess.run(command, capture_output=True, text=True)
        if result.stdout:
            print(result.stdout, end="")
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)

        if result.returncode == 0:
            return

        combined_output = f"{result.stdout}\n{result.stderr}"
        rate_limited = "429" in combined_output or "Too Many Requests" in combined_output

        if rate_limited and attempt < max_attempts:
            delay_seconds = base_backoff_seconds * (2 ** (attempt - 1))
            print(
                f"ECMWF Open request appears rate-limited (attempt {attempt}/{max_attempts}). "
                f"Retrying in {delay_seconds} seconds..."
            )
            time.sleep(delay_seconds)
            continue

        raise subprocess.CalledProcessError(
            result.returncode,
            command,
            output=result.stdout,
            stderr=result.stderr,
        )


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    output_root = data_dir / "door" / "ecmwf_open"
    config_path = output_root / "door_ecmwf_open_config.json"
    run_time = round_cycle(datetime.now(timezone.utc), [0, 6, 12, 18], lag_hours=8)
    run_time = resolve_run_time_for_horizon(run_time)

    for stale_dir in ["outcome", "rendered", "ancillary"]:
        target = output_root / stale_dir
        if target.exists():
            shutil.rmtree(target)

    build_config(config_path, output_root, run_time)
    run_door(config_path, run_time)

    assets: list[tuple[datetime, str]] = []
    for nc_path in sorted((output_root / "outcome").rglob("*ecmwf0p25-*.nc")):
        with xr.open_dataset(nc_path) as ds:
            if "tp" not in ds:
                continue
            for time_value in ds["time"].values:
                ts = datetime.fromisoformat(str(time_value).replace("Z", "+00:00")).astimezone(timezone.utc)
                tif_path = output_root / "rendered" / ts.strftime("%Y/%m/%d") / f"ecmwf_open_{ts.strftime('%Y%m%d%H%M')}.tif"
                write_dataarray_geotiff(ds["tp"].sel(time=time_value), tif_path, mask_below=0.01)
                cog_path = to_cog(tif_path, f"door_ecmwf_open_{ts.strftime('%Y%m%d%H%M')}")
                assets.append((ts, f"file://{cog_path.as_posix()}"))

    if not assets:
        raise RuntimeError("DOOR ECMWF Open did not produce any precipitation slices")

    register_assets(
        database_url,
        DATASET_ID,
        VARIABLE_KEY,
        assets,
        3600,
        "Direct ECMWF Open forecast pipeline via c-hydro/door.",
    )
    print(f"Registered {len(assets)} ECMWF Open assets from DOOR output")


if __name__ == "__main__":
    main()
