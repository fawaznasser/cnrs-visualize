import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

import cdsapi
from dotenv import load_dotenv

# Ensure /app is on sys.path when running as a script inside the container.
sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.tasks import ingest_dataset_asset


DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
REQUEST_PATH = Path(__file__).parent / "glofas_request.json"
DATASET_ID = "44444444-4444-4444-4444-444444444444"
VARIABLE_KEY = "river_discharge_24h"
ASSET_TYPE = "raster_cog"


def _now_tag():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _extract_zip(zip_path: Path) -> list[Path]:
    out_dir = zip_path.parent / zip_path.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    with ZipFile(zip_path, "r") as zf:
        zf.extractall(out_dir)
        for name in zf.namelist():
            if name.lower().endswith((".grib", ".grib2")):
                paths.append(out_dir / name)
    return paths


def _to_cog(src_path: Path) -> Path:
    out_dir = DATA_DIR / "cog"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"glofas_{src_path.stem}.tif"

    # Requires gdal_translate in the container image.
    subprocess.check_call(
        [
            "gdal_translate",
            "-of",
            "COG",
            "-co",
            "COMPRESS=DEFLATE",
            str(src_path),
            str(target),
        ]
    )
    return target


def main():
    load_dotenv()
    if not REQUEST_PATH.exists():
        raise FileNotFoundError(f"Missing request file: {REQUEST_PATH}")

    request = json.loads(REQUEST_PATH.read_text(encoding="utf-8-sig"))
    dataset = request.pop("dataset")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    raw_dir = DATA_DIR / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    target = raw_dir / f"glofas_{_now_tag()}.zip"

    api_url = os.getenv("URL") or os.getenv("ECMWF_DATASTORES_URL")
    api_key = os.getenv("API_KEY") or os.getenv("ECMWF_DATASTORES_KEY")
    if api_url and api_key:
        client = cdsapi.Client(url=api_url, key=api_key)
    else:
        client = cdsapi.Client()
    client.retrieve(dataset, request, target=str(target))

    grib_files = _extract_zip(target)
    if not grib_files:
        raise RuntimeError("No GRIB files extracted from archive")

    # Use the first GRIB file for now.
    cog_path = _to_cog(grib_files[0])

    payload = {
        "dataset_id": DATASET_ID,
        "variable_key": VARIABLE_KEY,
        "asset_type": ASSET_TYPE,
        "uri": f"file://{cog_path.as_posix()}",
        "time": None,
    }
    ingest_dataset_asset(payload)
    print(f"Registered asset: {payload['uri']}")


if __name__ == "__main__":
    main()
