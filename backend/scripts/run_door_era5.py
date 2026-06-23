import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import cdsapi
import pandas as pd
import xarray as xr

import sys

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.raster_utils import to_cog
from scripts.door_forecast_common import register_assets, write_dataarray_geotiff


DATASET_ID = "51515151-5151-5151-5151-515151515151"
VARIABLE_KEY = "precip"
ME_LON_LEFT = 25.0
ME_LON_RIGHT = 65.0
ME_LAT_BOTTOM = 10.0
ME_LAT_TOP = 43.0


def env_float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


def env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def build_client() -> cdsapi.Client:
    api_url = (
        os.getenv("ERA5_CDS_URL")
        or os.getenv("URL")
        or os.getenv("ECMWF_DATASTORES_URL")
    )
    api_key = (
        os.getenv("ERA5_CDS_KEY")
        or os.getenv("API_KEY")
        or os.getenv("ECMWF_DATASTORES_KEY")
    )
    if api_url:
        os.environ["URL"] = api_url
        os.environ["ECMWF_DATASTORES_URL"] = api_url
    if api_key:
        os.environ["KEY"] = api_key
        os.environ["API_KEY"] = api_key
        os.environ["ECMWF_DATASTORES_KEY"] = api_key
    if api_url and api_key:
        return cdsapi.Client(url=api_url, key=api_key)
    return cdsapi.Client()


def request_month(
    client: cdsapi.Client,
    output_path: Path,
    time_range: pd.DatetimeIndex,
    year: int,
    month: int,
    area: list[float],
) -> Path | None:
    month_range = time_range[(time_range.year == year) & (time_range.month == month)]
    if len(month_range) == 0:
        return None

    output_path.parent.mkdir(parents=True, exist_ok=True)
    client.retrieve(
        "reanalysis-era5-single-levels",
        {
            "product_type": "reanalysis",
            "format": "netcdf",
            "variable": ["total_precipitation"],
            "year": str(year),
            "month": f"{month:02d}",
            "day": [f"{day:02d}" for day in sorted(month_range.day.unique())],
            "time": [f"{hour:02d}:00" for hour in range(24)],
            "area": area,
        },
        target=str(output_path),
    )
    return output_path


def main() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")

    data_dir = Path(os.getenv("DATA_DIR", "/data"))
    output_root = data_dir / "door" / "era5"
    ancillary_root = output_root / "outcome"
    rendered_root = output_root / "rendered"

    for stale_dir in (ancillary_root, rendered_root):
        if stale_dir.exists():
            shutil.rmtree(stale_dir)

    run_time = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    lookback_days = env_int("DOOR_ERA5_LOOKBACK_DAYS", 7)
    time_range = pd.date_range(run_time - pd.Timedelta(days=lookback_days), run_time, freq="H")
    area = [
        env_float("DOOR_ERA5_LAT_TOP", ME_LAT_TOP),
        env_float("DOOR_ERA5_LON_LEFT", ME_LON_LEFT),
        env_float("DOOR_ERA5_LAT_BOTTOM", ME_LAT_BOTTOM),
        env_float("DOOR_ERA5_LON_RIGHT", ME_LON_RIGHT),
    ]

    client = build_client()
    requested_files: list[Path] = []
    for year in sorted(time_range.year.unique()):
        for month in sorted(time_range[time_range.year == year].month.unique()):
            target = ancillary_root / f"era5_obs_{year}{month:02d}.nc"
            output = request_month(client, target, time_range, int(year), int(month), area)
            if output is not None:
                requested_files.append(output)

    assets: list[tuple[datetime, str]] = []
    for nc_path in requested_files:
        with xr.open_dataset(nc_path) as ds:
            if "tp" not in ds:
                continue
            rain = ds["tp"] * 1000.0
            rename_map = {}
            if "latitude" in rain.coords:
                rename_map["latitude"] = "lat"
            if "longitude" in rain.coords:
                rename_map["longitude"] = "lon"
            if rename_map:
                rain = rain.rename(rename_map)
            rain.attrs["units"] = "mm"
            time_dim = next((dim for dim in rain.dims if "time" in dim.lower() or dim.lower() == "valid_time"), None)
            if time_dim is None:
                raise RuntimeError(f"ERA5 variable 'tp' does not expose a time dimension. Dims: {rain.dims}")
            for time_value in rain[time_dim].values:
                ts = pd.to_datetime(time_value).to_pydatetime()
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                else:
                    ts = ts.astimezone(timezone.utc)
                if ts < time_range[0].to_pydatetime().replace(tzinfo=timezone.utc) or ts > run_time:
                    continue
                tif_path = rendered_root / ts.strftime("%Y/%m/%d") / f"era5_{ts.strftime('%Y%m%d%H%M')}.tif"
                write_dataarray_geotiff(
                    rain.sel({time_dim: time_value}),
                    tif_path,
                    mask_below=0.1,
                )
                cog_path = to_cog(tif_path, f"door_era5_{ts.strftime('%Y%m%d%H%M')}")
                assets.append((ts, f"file://{cog_path.as_posix()}"))

    if not assets:
        raise RuntimeError("ERA5 did not produce any precipitation slices")

    register_assets(
        database_url,
        DATASET_ID,
        VARIABLE_KEY,
        assets,
        3600,
        "ERA5 reanalysis precipitation via Copernicus Data Store.",
    )
    print(f"Registered {len(assets)} ERA5 assets")


if __name__ == "__main__":
    main()
