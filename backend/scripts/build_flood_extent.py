import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
DATABASE_URL = os.getenv("DATABASE_URL")
SOURCE_TIF = DATA_DIR / "cog" / "glofas_data.tif"
THRESHOLD = float(os.getenv("FLOOD_THRESHOLD", "500"))


def _now_tag():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def main():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not set")
    if not SOURCE_TIF.exists():
        raise FileNotFoundError(f"Missing source raster: {SOURCE_TIF}")

    out_dir = DATA_DIR / "derived"
    out_dir.mkdir(parents=True, exist_ok=True)

    mask_tif = out_dir / f"flood_mask_{_now_tag()}.tif"
    geojson = out_dir / f"flood_extent_{_now_tag()}.geojson"

    # Create binary mask where discharge > threshold
    subprocess.check_call(
        [
            "gdal_calc.py",
            "-A",
            str(SOURCE_TIF),
            "--A_band=1",
            f"--outfile={mask_tif}",
            "--calc",
            f"A>{THRESHOLD}",
            "--NoDataValue=0",
            "--type=Byte",
            "--co=COMPRESS=DEFLATE",
        ]
    )

    # Polygonize mask to GeoJSON
    subprocess.check_call(
        [
            "gdal_polygonize.py",
            str(mask_tif),
            "-f",
            "GeoJSON",
            str(geojson),
        ]
    )

    # Load into PostGIS, keep only polygons where DN=1
    subprocess.check_call(
        [
            "ogr2ogr",
            "-f",
            "PostgreSQL",
            f"PG:{DATABASE_URL}",
            str(geojson),
            "-nln",
            "flood_extent",
            "-overwrite",
            "-nlt",
            "MULTIPOLYGON",
            "-where",
            "DN=1",
        ]
    )

    print("Flood extent polygons loaded into PostGIS table flood_extent")


if __name__ == "__main__":
    main()
