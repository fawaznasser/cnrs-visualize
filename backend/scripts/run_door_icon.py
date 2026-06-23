import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import xarray as xr

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.raster_utils import to_cog
from scripts.door_forecast_common import register_assets, round_cycle, write_dataarray_geotiff


DATASET_ID = "d4d4d4d4-d4d4-d4d4-d4d4-d4d4d4d4d4d4"
VARIABLE_KEY = "precip"
ME_LON_LEFT = 25.0
ME_LON_RIGHT = 65.0
ME_LAT_BOTTOM = 10.0
ME_LAT_TOP = 43.0


def build_config(config_path: Path, output_root: Path) -> None:
    config = {
        "algorithm": {
            "flags": {"downloading_mp": False, "clean_ancillary": True},
            "domain": os.getenv("DOOR_ICON_DOMAIN", "middle_east"),
            "ancillary": {"cdo_path": "/usr/bin/cdo", "process_mp": 1},
            "template": {
                "outcome_datetime": "%Y/%m/%d",
                "ancillary_datetime": "%Y/%m/%d",
                "filename_datetime": "%Y%m%d%H%M",
                "run_date": "%Y%m%d",
                "run_time": "%H",
            },
        },
        "data": {
            "static": {
                "bounding_box": {
                    "lon_left": float(os.getenv("DOOR_ICON_LON_LEFT", str(ME_LON_LEFT))),
                    "lon_right": float(os.getenv("DOOR_ICON_LON_RIGHT", str(ME_LON_RIGHT))),
                    "lat_top": float(os.getenv("DOOR_ICON_LAT_TOP", str(ME_LAT_TOP))),
                    "lat_bottom": float(os.getenv("DOOR_ICON_LAT_BOTTOM", str(ME_LAT_BOTTOM))),
                }
            },
            "dynamic": {
                "input": {"model_type": "ICON0p125"},
                "time": {"time_forecast_period": int(os.getenv("DOOR_ICON_FORECAST_HOURS", "48"))},
                "variables": {"tot_prec": "tp"},
                "vars_standards": {
                    "decumulate_precipitation": True,
                    "convert_temperature_to_C": False,
                    "aggregate_wind_components": False,
                    "decumulate_radiation": False,
                },
            },
            "ancillary": {
                "folder": str(output_root / "ancillary" / "{ancillary_datetime}"),
                "filename": "{filename_datetime}_icon0p125-{domain}.grib2",
            },
            "outcome": {
                "folder": str(output_root / "outcome" / "{outcome_datetime}"),
                "filename": "{filename_datetime}_icon0p125-{domain}.nc",
            },
            "log": {"filename": "door_downloader_icon.txt", "folder": str(output_root / "logs")},
        },
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")


def run_door(config_path: Path, run_time: datetime) -> None:
    script_path = Path("/app/vendor/door/dwd/door_downloader_nwp_icon.py")
    subprocess.run(
        [sys.executable, str(script_path), "-settings_file", str(config_path), "-time", run_time.strftime("%Y-%m-%d %H:%M")],
        check=True,
    )


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    output_root = data_dir / "door" / "icon"
    config_path = output_root / "door_icon_config.json"
    run_time = round_cycle(datetime.now(timezone.utc), [0, 6, 12, 18], lag_hours=8)

    for stale_dir in ["outcome", "rendered", "ancillary"]:
        target = output_root / stale_dir
        if target.exists():
            shutil.rmtree(target)

    build_config(config_path, output_root)
    run_door(config_path, run_time)

    assets: list[tuple[datetime, str]] = []
    for nc_path in sorted((output_root / "outcome").rglob("*.nc")):
        with xr.open_dataset(nc_path) as ds:
            if "tp" not in ds:
                continue
            for time_value in ds["time"].values:
                ts = datetime.fromisoformat(str(time_value).replace("Z", "+00:00")).astimezone(timezone.utc)
                tif_path = output_root / "rendered" / ts.strftime("%Y/%m/%d") / f"icon_{ts.strftime('%Y%m%d%H%M')}.tif"
                write_dataarray_geotiff(ds["tp"].sel(time=time_value), tif_path, mask_below=0.01)
                cog_path = to_cog(tif_path, f"door_icon_{ts.strftime('%Y%m%d%H%M')}")
                assets.append((ts, f"file://{cog_path.as_posix()}"))

    if not assets:
        raise RuntimeError("DOOR ICON did not produce any precipitation slices")

    register_assets(database_url, DATASET_ID, VARIABLE_KEY, assets, 3600, "Direct ICON forecast pipeline via c-hydro/door.")
    print(f"Registered {len(assets)} ICON assets from DOOR output")


if __name__ == "__main__":
    main()
