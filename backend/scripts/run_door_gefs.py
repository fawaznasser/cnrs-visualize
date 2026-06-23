import json
import math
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


DATASET_ID = "61616161-6161-6161-6161-616161616161"
VARIABLE_KEY = "precip"
ME_LON_LEFT = 25.0
ME_LON_RIGHT = 65.0
ME_LAT_BOTTOM = 10.0
ME_LAT_TOP = 43.0


def build_config(config_path: Path, output_root: Path) -> None:
    forecast_hours = int(os.getenv("DOOR_GEFS_FORECAST_HOURS", "12"))
    forecast_periods = max(1, math.ceil(forecast_hours / 3))

    config = {
        "algorithm": {
            "flags": {
                "downloading_mp": False,
                "cleaning_dynamic_data_ancillary": True,
                "cleaning_dynamic_data_global": True,
                "cleaning_dynamic_data_domain": True,
                "cleaning_dynamic_data_tmp": True,
            },
            "ancillary": {
                "domain": os.getenv("DOOR_GEFS_DOMAIN", "middle_east"),
                "process_mp": 1,
                "remote_server_hit_per_min": 60,
                "ens_members": 1,
                "type": ["surface_rain"],
                "vars_in": ["tp"],
                "cdo_exec": "/usr/bin/cdo",
                "cdo_deps": [],
            },
            "general": {"title": "CNRS GEFS wrapper", "source": "c-hydro/door", "algorithm": "DOOR GEFS wrapper"},
            "template": {
                "domain": "string_domain",
                "ancillary_sub_path_time": "%Y/%m/%d/%H",
                "ancillary_datetime": "%Y%m%d%H%M",
                "outcome_sub_path_time": "%Y/%m/%d",
                "outcome_datetime": "%Y%m%d",
                "ens_member": "string_member",
                "run_hour": "{:02d}",
                "run_step": "{:03d}",
                "run_datetime": "%Y%m%d",
                "run_lon_right": "string_lr",
                "run_lon_left": "string_lf",
                "run_lat_bottom": "string_lb",
                "run_lat_top": "string_lt",
            },
        },
        "data": {
            "static": {
                "bounding_box": {
                    "lon_right": float(os.getenv("DOOR_GEFS_LON_RIGHT", str(ME_LON_RIGHT))),
                    "lon_left": float(os.getenv("DOOR_GEFS_LON_LEFT", str(ME_LON_LEFT))),
                    "lat_bottom": float(os.getenv("DOOR_GEFS_LAT_BOTTOM", str(ME_LAT_BOTTOM))),
                    "lat_top": float(os.getenv("DOOR_GEFS_LAT_TOP", str(ME_LAT_TOP))),
                }
            },
            "dynamic": {
                "time": {
                    "time_forecast_period": forecast_periods,
                    "time_forecast_frequency": "3H",
                    "time_observed_period": 0,
                    "time_observed_frequency": "H",
                    "time_rounding": "H",
                },
                "source": {
                    "url_root": ["https://nomads.ncep.noaa.gov/cgi-bin/filter_gefs_atmos_0p25s.pl?"],
                    "url_file": ["file=gep{ens_member}.t{run_hour}z.pgrb2s.0p25.f{run_step}"],
                    "url_lev": ["&lev_surface=on"],
                    "url_vars": ["&var_APCP=on"],
                    "url_bbox": ["&leftlon=0&rightlon=360&toplat=90&bottomlat=-90"],
                    "url_loc": ["&dir=%2Fgefs.{run_datetime}%2F{run_hour}%2Fatmos%2Fpgrb2sp25"],
                    "vars_standards": {
                        "source_temperature_mesurement_unit": "K",
                        "source_wind_separate_components": False,
                        "source_precipitation_is_cumulated": False,
                        "convert2standard_continuum_format": True,
                    },
                },
                "ancillary": {
                    "filename": ["gep{ens_member}.t{run_hour}z.0p25.{ancillary_datetime}_srf_rain.grib2"],
                    "folder": [str(output_root / "ancillary" / "{ancillary_sub_path_time}")],
                },
                "outcome": {
                    "global": {
                        "filename": ["gep{ens_member}.t{run_hour}z.0p25.{outcome_datetime}_srf_variables.nc"],
                        "folder": [str(output_root / "global" / "{outcome_sub_path_time}")],
                    },
                    "domain": {
                        "filename": ["{domain}_gep0{ens_member}.t{run_hour}z.0p25.{outcome_datetime}_srf_rain.nc"],
                        "folder": [str(output_root / "outcome" / "{outcome_sub_path_time}")],
                    },
                },
            },
            "log": {"filename": "door_downloader_gefs.txt", "folder": str(output_root / "logs")},
            "library": {"filename": "", "folder": ""},
            "bin": {"filename": "", "folder": ""},
        },
        "time": {"time_now": None, "time_period": 1, "time_frequency": "6H", "time_rounding": "6H"},
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")


def run_door(config_path: Path, run_time: datetime) -> None:
    script_path = Path("/app/vendor/door/gefs/door_downloader_nwp_gefs_nomads.py")
    subprocess.run(
        [sys.executable, str(script_path), "-settings_file", str(config_path), "-time", run_time.strftime("%Y-%m-%d %H:%M")],
        check=True,
    )


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    output_root = data_dir / "door" / "gefs"
    config_path = output_root / "door_gefs_config.json"
    run_time = round_cycle(datetime.now(timezone.utc), [0, 6, 12, 18], lag_hours=8)

    for stale_dir in (output_root / "outcome", output_root / "rendered", output_root / "global"):
        if stale_dir.exists():
            shutil.rmtree(stale_dir)

    build_config(config_path, output_root)
    run_door(config_path, run_time)

    assets: list[tuple[datetime, str]] = []
    for nc_path in sorted((output_root / "outcome").rglob("*_srf_rain.nc")):
        with xr.open_dataset(nc_path) as ds:
            if "tp" not in ds:
                continue
            for time_value in ds["time"].values:
                ts = datetime.fromisoformat(str(time_value).replace("Z", "+00:00")).astimezone(timezone.utc)
                tif_path = output_root / "rendered" / ts.strftime("%Y/%m/%d") / f"gefs_{ts.strftime('%Y%m%d%H%M')}.tif"
                write_dataarray_geotiff(ds["tp"].sel(time=time_value), tif_path, mask_below=0.05)
                cog_path = to_cog(tif_path, f"door_gefs_{ts.strftime('%Y%m%d%H%M')}")
                assets.append((ts, f"file://{cog_path.as_posix()}"))

    if not assets:
        raise RuntimeError("DOOR GEFS did not produce any precipitation slices")

    register_assets(database_url, DATASET_ID, VARIABLE_KEY, assets, 10800, "Direct GEFS forecast pipeline via c-hydro/door.")
    print(f"Registered {len(assets)} GEFS assets from DOOR output")


if __name__ == "__main__":
    main()
