from datetime import datetime, timedelta, timezone
from pathlib import Path

import cfgrib
import numpy as np
import xarray as xr
from psycopg.types.json import Json

from app import db
from app.risico.config import RisicoSettings
from app.risico.errors import ErrorCategory, PipelineError
from app.risico.storage import sha256_file
from app.risico.weather import normalize_weather_dataset, validate_weather


ECMWF_PARAMETERS = ("2t", "2d", "10u", "10v", "10fg", "tp", "ssrd", "sp", "tcc", "sf")
ECMWF_LICENSE = "CC BY 4.0 plus ECMWF Terms of Use"
ECMWF_SOURCE_URL = "https://data.ecmwf.int/forecasts/"


def latest_ecmwf_cycle(now: datetime | None = None, lag_hours: int = 8) -> datetime:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc) - timedelta(hours=lag_hours)
    # ECMWF's 00Z/12Z IFS runs provide the full forecast horizon. The 06Z/18Z
    # short-cutoff runs are not suitable for the 120-hour RISICO request.
    cycle = max(hour for hour in (0, 12) if hour <= current.hour)
    return current.replace(hour=cycle, minute=0, second=0, microsecond=0)


def _normalize_time_axis(dataset: xr.Dataset) -> xr.Dataset:
    if "valid_time" in dataset.coords and "step" in dataset.dims:
        if "time" in dataset.coords and "time" not in dataset.dims:
            dataset = dataset.rename({"time": "forecast_reference_time"})
        dataset = dataset.assign_coords(time=("step", dataset["valid_time"].values))
        dataset = dataset.swap_dims({"step": "time"})
    elif "time" not in dataset.dims and "time" in dataset.coords and dataset["time"].ndim == 0:
        dataset = dataset.expand_dims(time=[dataset["time"].values])
    return dataset


def _merge_grib(path: Path) -> xr.Dataset:
    datasets = cfgrib.open_datasets(path, backend_kwargs={"indexpath": ""})
    if not datasets:
        raise PipelineError(ErrorCategory.CORRUPT_FILE, "ECMWF GRIB contains no readable datasets")
    normalized = [_normalize_time_axis(dataset) for dataset in datasets]
    return xr.merge(normalized, compat="override", join="outer")


class EcmwfOpenWildfireAdapter:
    name = "ecmwf_open_wildfire"

    def __init__(self, settings: RisicoSettings):
        self.settings = settings

    def retrieve(self, run_time: datetime | None = None) -> dict:
        from ecmwf.opendata import Client

        run_time = run_time or latest_ecmwf_cycle()
        run_key = run_time.strftime("%Y%m%dT%H%M%SZ")
        raw_directory = self.settings.data_root / "raw" / "ecmwf" / "ifs" / run_key
        interim_directory = self.settings.data_root / "interim" / "ecmwf" / "ifs" / run_key
        raw_directory.mkdir(parents=True, exist_ok=True)
        interim_directory.mkdir(parents=True, exist_ok=True)
        raw_path = raw_directory / "wildfire-inputs.grib2"
        part_path = raw_path.with_suffix(".grib2.part")
        normalized_path = interim_directory / "wildfire-inputs.nc"

        steps = list(range(0, self.settings.forecast_hours + 1, 3))
        selected_source = "cached"
        if not raw_path.exists():
            if part_path.exists():
                part_path.unlink()
            request = {
                "date": run_time.strftime("%Y%m%d"),
                "time": run_time.hour,
                "stream": "oper",
                "type": "fc",
                "step": steps,
                "param": list(ECMWF_PARAMETERS),
            }
            errors = []
            for source_name in self.settings.ecmwf_open_sources:
                client = Client(source=source_name, model="ifs")
                try:
                    client.retrieve(request, str(part_path))
                    selected_source = source_name
                    break
                except Exception as exc:
                    errors.append(f"{source_name}: {exc}")
                    if part_path.exists():
                        part_path.unlink()
            else:
                raise PipelineError(
                    ErrorCategory.SOURCE_UNAVAILABLE,
                    "ECMWF Open Data mirrors failed: " + " | ".join(errors),
                    retryable=True,
                )
            if not part_path.exists() or part_path.stat().st_size < 1024:
                raise PipelineError(ErrorCategory.CORRUPT_FILE, "ECMWF download is incomplete")
            part_path.replace(raw_path)

        raw_checksum = sha256_file(raw_path)
        merged = _merge_grib(raw_path)
        normalized = normalize_weather_dataset(
            merged,
            model_run_time=run_time,
            provider="ECMWF",
            product="IFS Open Data",
        )
        checks = validate_weather(normalized)
        red_checks = [check for check in checks if check["status"] == "red"]
        normalized.attrs.update({
            "source_url": ECMWF_SOURCE_URL,
            "source_checksum": raw_checksum,
            "license": ECMWF_LICENSE,
            "processing_version": "risico-weather-v1",
            "original_resolution": "IFS native/open-data grid; inspect GRIB metadata",
            "processing_note": "Any reprojection preserves the original model information content.",
        })
        normalized.to_netcdf(normalized_path)
        normalized_checksum = sha256_file(normalized_path)
        run_id = self._register_lineage(
            run_time,
            normalized,
            normalized_path,
            normalized_checksum,
            checks,
            status="partial" if red_checks else "complete",
        )
        return {
            "run_id": str(run_id),
            "run_time": run_time.isoformat(),
            "raw_path": str(raw_path),
            "raw_checksum": raw_checksum,
            "normalized_path": str(normalized_path),
            "normalized_checksum": normalized_checksum,
            "checks": checks,
            "status": "partial" if red_checks else "complete",
            "mirror": selected_source,
        }

    def _register_lineage(
        self,
        run_time: datetime,
        dataset: xr.Dataset,
        normalized_path: Path,
        checksum: str,
        checks: list[dict],
        *,
        status: str,
    ):
        expected_steps = self.settings.forecast_hours // 3 + 1
        available_steps = int(dataset.sizes.get("time", 1))
        run = db.execute_returning(
            """
            INSERT INTO model_runs (
                source_provider, source_product, model_name, model_run_time, status,
                processing_version, expected_steps, available_steps, missing_steps,
                started_at, completed_at, quality_flags, metadata
            ) VALUES (
                'ECMWF', 'IFS Open Data', 'IFS', %(run_time)s, %(status)s,
                'risico-weather-v1', %(expected)s, %(available)s, %(missing)s,
                now(), now(), %(flags)s, %(metadata)s
            )
            ON CONFLICT (source_provider, source_product, model_run_time, processing_version)
            DO UPDATE SET status = EXCLUDED.status, available_steps = EXCLUDED.available_steps,
                missing_steps = EXCLUDED.missing_steps, completed_at = now(),
                quality_flags = EXCLUDED.quality_flags, metadata = EXCLUDED.metadata
            RETURNING id
            """,
            {
                "run_time": run_time,
                "status": status,
                "expected": expected_steps,
                "available": available_steps,
                "missing": max(0, expected_steps - available_steps),
                "flags": Json([check["name"] for check in checks if check["status"] != "green"]),
                "metadata": Json({"checks": checks, "raw_source": ECMWF_SOURCE_URL}),
            },
        )
        run_id = run["id"]
        west, south, east, north = self.settings.lebanon_bbox
        valid_times = dataset["time"].values if "time" in dataset.coords else [np.datetime64(run_time)]
        retrieval_time = datetime.now(timezone.utc)
        with db.get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM forecast_fields WHERE run_id = %(run_id)s", {"run_id": run_id})
                for variable_name, data_array in dataset.data_vars.items():
                    unit = str(data_array.attrs.get("units", "unknown"))
                    original_unit = str(data_array.attrs.get("original_units", unit))
                    original_variable = str(data_array.attrs.get("original_variable_name", variable_name))
                    for value in valid_times:
                        valid_time = datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=timezone.utc)
                        lead_hours = max(0, int((valid_time - run_time).total_seconds() // 3600))
                        cur.execute(
                            """
                            INSERT INTO forecast_fields (
                                run_id, source_provider, source_product, model_name,
                                model_run_time, valid_time, lead_time_hours, variable_name,
                                original_variable_name, unit, original_unit, spatial_resolution,
                                native_crs, processing_crs, bounding_box, processing_version,
                                source_url, checksum, retrieval_time, license, quality_flags,
                                asset_uri, asset_format
                            ) VALUES (
                                %(run_id)s, 'ECMWF', 'IFS Open Data', 'IFS',
                                %(run_time)s, %(valid_time)s, %(lead)s, %(variable)s,
                                %(original_variable)s, %(unit)s, %(original_unit)s, %(resolution)s,
                                'EPSG:4326', %(processing_crs)s,
                                ST_MakeEnvelope(%(west)s, %(south)s, %(east)s, %(north)s, 4326),
                                'risico-weather-v1', %(source_url)s, %(checksum)s,
                                %(retrieval_time)s, %(license)s, %(flags)s,
                                %(asset_uri)s, 'NetCDF'
                            )
                            """,
                            {
                                "run_id": run_id,
                                "run_time": run_time,
                                "valid_time": valid_time,
                                "lead": lead_hours,
                                "variable": variable_name,
                                "original_variable": original_variable,
                                "unit": unit,
                                "original_unit": original_unit,
                                "resolution": str(data_array.attrs.get("GRIB_gridType", "source grid")),
                                "processing_crs": self.settings.processing_crs,
                                "west": west,
                                "south": south,
                                "east": east,
                                "north": north,
                                "source_url": ECMWF_SOURCE_URL,
                                "checksum": checksum,
                                "retrieval_time": retrieval_time,
                                "license": ECMWF_LICENSE,
                                "flags": Json([check["name"] for check in checks if check["status"] != "green"]),
                                "asset_uri": f"file://{normalized_path.as_posix()}",
                            },
                        )
            conn.commit()
        return run_id
