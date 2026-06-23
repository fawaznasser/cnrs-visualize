import json
import os
import subprocess
import sys
import shutil
from datetime import datetime, timezone
from pathlib import Path

import xarray as xr

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.raster_utils import to_cog
from scripts.door_forecast_common import register_assets, round_cycle, write_dataarray_geotiff


DATASET_ID = "c3c3c3c3-c3c3-c3c3-c3c3-c3c3c3c3c3c3"
VARIABLE_KEY = "precip"
ME_LON_LEFT = 25.0
ME_LON_RIGHT = 65.0
ME_LAT_BOTTOM = 10.0
ME_LAT_TOP = 43.0


def build_config(config_path: Path, output_root: Path) -> None:
    config = {
        "algorithm": {
            "flags": {"downloading_mp": False, "clean_ancillary": True},
            "domain": os.getenv("DOOR_GDPS_DOMAIN", "middle_east"),
            "ancillary": {"cdo_path": "/usr/bin/cdo", "process_mp": 1},
            "template": {
                "folder_datetime": "%Y/%m/%d",
                "filename_datetime": "%Y%m%d%H",
                "run_date": "%Y%m%d",
                "run_time": "%H",
            },
        },
        "data": {
            "static": {
                "bounding_box": {
                    "lon_left": float(os.getenv("DOOR_GDPS_LON_LEFT", str(ME_LON_LEFT))),
                    "lon_right": float(os.getenv("DOOR_GDPS_LON_RIGHT", str(ME_LON_RIGHT))),
                    "lat_top": float(os.getenv("DOOR_GDPS_LAT_TOP", str(ME_LAT_TOP))),
                    "lat_bottom": float(os.getenv("DOOR_GDPS_LAT_BOTTOM", str(ME_LAT_BOTTOM))),
                }
            },
            "dynamic": {
                "input": {"model_type": "GDPS0p15"},
                "time": {
                    "time_forecast_period": int(os.getenv("DOOR_GDPS_FORECAST_HOURS", "48")),
                    "time_forecast_frequency": "H",
                },
                "variables": {"APCP_SFC_0": "tp"},
                "vars_standards": {
                    "convert_temperature_to_C": False,
                    "aggregate_wind_components": False,
                    "decumulate_precipitation": True,
                    "decumulate_radiation": False,
                },
            },
            "ancillary": {
                "folder": str(output_root / "ancillary" / "{folder_datetime}"),
                "filename": "temp_{domain}_cmc-gdps0p15_{filename_datetime}.nc",
            },
            "outcome": {
                "folder": str(output_root / "outcome" / "{folder_datetime}"),
                "filename": "{domain}_cmc-gdps0p15_{filename_datetime}.nc",
            },
            "log": {"filename": "door_downloader_gdps.txt", "folder": str(output_root / "logs")},
        },
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")


def run_door(config_path: Path, run_time: datetime) -> None:
    script_path = Path("/app/vendor/door/cmc/door_downloader_nwp_cmc-gdps.py")
    subprocess.run(
        [sys.executable, str(script_path), "-settings_file", str(config_path), "-time", run_time.strftime("%Y-%m-%d %H:%M")],
        check=True,
    )


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    output_root = data_dir / "door" / "gdps"
    config_path = output_root / "door_gdps_config.json"
    run_time = round_cycle(datetime.now(timezone.utc), [0, 12], lag_hours=8)

    for stale_dir in ["outcome", "rendered", "ancillary"]:
        target = output_root / stale_dir
        if target.exists():
            shutil.rmtree(target)

    build_config(config_path, output_root)
    fallback_runs = [run_time]
    if run_time.hour == 12:
        fallback_runs.append(run_time.replace(hour=0))

    for attempt_run in fallback_runs:
        try:
            run_door(config_path, attempt_run)
            break
        except subprocess.CalledProcessError:
            continue
    else:
        raise RuntimeError("GDPS did not find an available forecast cycle on the live Datamart")

    assets: list[tuple[datetime, str]] = []
    for nc_path in sorted((output_root / "outcome").rglob("*.nc")):
        with xr.open_dataset(nc_path) as ds:
            if "tp" not in ds:
                continue
            for time_value in ds["time"].values:
                ts = datetime.fromisoformat(str(time_value).replace("Z", "+00:00")).astimezone(timezone.utc)
                tif_path = output_root / "rendered" / ts.strftime("%Y/%m/%d") / f"gdps_{ts.strftime('%Y%m%d%H%M')}.tif"
                write_dataarray_geotiff(ds["tp"].sel(time=time_value), tif_path, mask_below=0.01)
                cog_path = to_cog(tif_path, f"door_gdps_{ts.strftime('%Y%m%d%H%M')}")
                assets.append((ts, f"file://{cog_path.as_posix()}"))

    if not assets:
        raise RuntimeError("DOOR GDPS did not produce any precipitation slices")

    register_assets(database_url, DATASET_ID, VARIABLE_KEY, assets, 3600, "Direct GDPS forecast pipeline via c-hydro/door.")
    print(f"Registered {len(assets)} GDPS assets from DOOR output")


if __name__ == "__main__":
    main()
