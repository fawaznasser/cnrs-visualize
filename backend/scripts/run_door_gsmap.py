import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import rasterio

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.raster_utils import to_cog
from scripts.door_forecast_common import register_assets


DATASET_ID = "81818181-8181-8181-8181-818181818181"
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
                "download_full_days": False,
            },
            "ancillary": {
                "domain": os.getenv("DOOR_GSMAP_DOMAIN", "middle_east"),
                "process_mp": 1,
                "cdo_bin": "/usr/bin",
                "gsmap_ftp_user": os.getenv("DOOR_GSMAP_FTP_USER", ""),
                "gsmap_ftp_pass": os.getenv("DOOR_GSMAP_FTP_PASS", ""),
            },
            "general": {
                "title": "CNRS GSMaP wrapper",
                "source": "c-hydro/door",
                "algorithm": "DOOR GSMaP wrapper",
            },
            "template": {
                "domain": "string_domain",
                "run_datetime": "%Y%m%d",
                "outcome_sub_path_time": "%Y/%m/%d",
                "outcome_datetime": "%Y%m%d%H%M",
            },
        },
        "data": {
            "static": {
                "bounding_box": {
                    "lon_right": env_float("DOOR_GSMAP_LON_RIGHT", ME_LON_RIGHT),
                    "lon_left": env_float("DOOR_GSMAP_LON_LEFT", ME_LON_LEFT),
                    "lat_bottom": env_float("DOOR_GSMAP_LAT_BOTTOM", ME_LAT_BOTTOM),
                    "lat_top": env_float("DOOR_GSMAP_LAT_TOP", ME_LAT_TOP),
                }
            },
            "dynamic": {
                "time": {
                    "time_observed_period": env_int("DOOR_GSMAP_LOOKBACK_HOURS", 48),
                    "time_observed_frequency": "H",
                    "product_frequency": "H",
                },
                "ancillary": {
                    "folder": str(output_root / "ancillary"),
                    "ctl_file_settings": {
                        "line_01": "* GrADS control file for GSMaP_Gauge hourly rain",
                        "line_02": "DSET   {dset}",
                        "line_03": "TITLE  GSMaP_GAUGE 0.1deg Hourly",
                        "line_04": "OPTIONS YREV LITTLE_ENDIAN TEMPLATE",
                        "line_05": "UNDEF  -99.0",
                        "line_06": "XDEF   3600 LINEAR  0.05 0.1",
                        "line_07": "YDEF   1200 LINEAR -59.95 0.1",
                        "line_08": "ZDEF   1 LEVELS 1013",
                        "line_09": "TDEF   1 LINEAR {tdef} 1hr",
                        "line_10": "VARS   1",
                        "line_11": "precip  0  99 hourly averaged rain rate [mm/hr]",
                        "line_12": "ENDVARS",
                    },
                },
                "outcome": {
                    "folder": str(output_root / "outcome" / "{outcome_sub_path_time}"),
                    "file_name": "{domain}_gsmap_gauge_{outcome_datetime}.tif",
                    "format": "tif",
                },
            },
            "log": {
                "filename": "door_downloader_gsmap.txt",
                "folder": str(output_root / "logs"),
            },
        },
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")


def run_door(config_path: Path, run_time: str) -> None:
    script_path = Path("/app/vendor/door/gsmap/door_downloader_satellite_gsmap_gauge_historical.py")
    command = [sys.executable, str(script_path), "-settings_file", str(config_path), "-time", run_time]
    max_attempts = max(1, env_int("DOOR_GSMAP_MAX_ATTEMPTS", 4))
    base_backoff_seconds = max(1, env_int("DOOR_GSMAP_RETRY_BASE_SECONDS", 60))

    for attempt in range(1, max_attempts + 1):
        result = subprocess.run(command, capture_output=True, text=True)
        if result.stdout:
            print(result.stdout, end="")
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)

        if result.returncode == 0:
            return

        if attempt < max_attempts:
            delay_seconds = base_backoff_seconds * (2 ** (attempt - 1))
            print(
                f"GSMaP fetch failed (attempt {attempt}/{max_attempts}). Retrying in {delay_seconds} seconds..."
            )
            time.sleep(delay_seconds)
            continue

        raise subprocess.CalledProcessError(
            result.returncode,
            command,
            output=result.stdout,
            stderr=result.stderr,
        )


def sanitize_precip_raster(tif_path: Path) -> None:
    with rasterio.open(tif_path, "r+") as dataset:
        data = dataset.read(1)
        nodata = dataset.nodata if dataset.nodata is not None else -99.0
        data[data < 0] = nodata
        dataset.write(data, 1)
        dataset.nodata = nodata
        if dataset.crs is None:
            dataset.crs = "EPSG:4326"


def write_accumulated_raster(output_path: Path, template_path: Path, accumulated: np.ndarray, nodata: float) -> Path:
    with rasterio.open(template_path) as src:
        profile = src.profile.copy()
        profile.update(
            driver="GTiff",
            compress="deflate",
            dtype="float32",
            count=1,
            nodata=nodata,
            crs=src.crs or "EPSG:4326",
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(output_path, "w", **profile) as dst:
        dst.write(accumulated.astype("float32"), 1)
    return output_path


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    output_root = data_dir / "door" / "gsmap"
    config_path = output_root / "door_gsmap_config.json"
    if os.getenv("DOOR_GSMAP_RUN_TIME"):
        run_time = os.getenv("DOOR_GSMAP_RUN_TIME")
    else:
        # GSMaP gauge files are published on exact hourly boundaries and lag behind real time.
        aligned = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        safe_time = aligned - timedelta(hours=6)
        run_time = safe_time.strftime("%Y-%m-%d %H:%M")

    for stale_dir in (output_root / "outcome", output_root / "ancillary", output_root / "accumulated"):
        if stale_dir.exists():
            shutil.rmtree(stale_dir)

    build_config(config_path, output_root)
    run_door(config_path, run_time)

    hourly_assets: list[tuple[datetime, Path]] = []
    for tif_path in sorted((output_root / "outcome").rglob("*_gsmap_gauge_*.tif")):
        stamp = tif_path.stem.rsplit("_", 1)[-1]
        ts = datetime.strptime(stamp, "%Y%m%d%H%M").replace(tzinfo=timezone.utc)
        sanitize_precip_raster(tif_path)
        hourly_assets.append((ts, tif_path))

    if len(hourly_assets) < 24:
        raise RuntimeError("DOOR GSMaP did not produce enough hourly TIFF outputs to build 24h accumulations")

    assets: list[tuple[datetime, str]] = []
    for index in range(23, len(hourly_assets)):
        ts, template_path = hourly_assets[index]
        window = hourly_assets[index - 23 : index + 1]
        nodata = -99.0
        total: np.ndarray | None = None
        valid_count: np.ndarray | None = None

        for _, tif_path in window:
            with rasterio.open(tif_path) as src:
                arr = src.read(1).astype("float32")
                current_nodata = src.nodata if src.nodata is not None else nodata
                mask = np.isfinite(arr) & (arr != current_nodata)
                if total is None:
                    total = np.zeros_like(arr, dtype="float32")
                    valid_count = np.zeros_like(arr, dtype="uint16")
                total += np.where(mask, arr, 0.0)
                valid_count += mask.astype("uint16")

        assert total is not None and valid_count is not None
        accumulated = np.where(valid_count > 0, total, nodata).astype("float32", copy=False)
        accumulated[accumulated <= 0.5] = nodata
        accum_path = output_root / "accumulated" / ts.strftime("%Y/%m/%d") / f"middle_east_gsmap_acc24_{ts.strftime('%Y%m%d%H%M')}.tif"
        write_accumulated_raster(accum_path, template_path, accumulated, nodata)
        cog_path = to_cog(accum_path, f"door_gsmap_acc24_{ts.strftime('%Y%m%d%H%M')}")
        assets.append((ts, f"file://{cog_path.as_posix()}"))

    if not assets:
        raise RuntimeError("DOOR GSMaP did not produce any 24h accumulation outputs")

    register_assets(
        database_url,
        DATASET_ID,
        VARIABLE_KEY,
        assets,
        3600,
        "Direct GSMaP gauge pipeline via c-hydro/door and JAXA credentials. Dashboard renders rolling 24h accumulated precipitation.",
    )
    print(f"Registered {len(assets)} GSMaP 24h accumulation assets from DOOR output")


if __name__ == "__main__":
    main()
