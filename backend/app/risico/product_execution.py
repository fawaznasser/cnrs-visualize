from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

import numpy as np
import rasterio

from app import db
from app.risico.aggregation import daily_persistence
from app.risico.cima_wcs import (
    CimaRisicoWcsClient,
    ingest_cima_ippf,
    publish_cima_ippf_aggregates_from_catalog,
)
from app.risico.config import RisicoSettings
from app.risico.derived_products import PERSISTENCE_DEFINITIONS
from app.risico.errors import ErrorCategory, PipelineError
from app.risico.products import FireProductKey, get_product
from app.risico.publication import publish_computed_raster
from app.risico.run_tracking import (
    fail_product_run,
    finish_product_run,
    record_event,
    register_catalog_output,
    register_input,
    start_product_run,
)


def parse_utc(value: str | datetime) -> datetime:
    parsed = (
        value
        if isinstance(value, datetime)
        else datetime.fromisoformat(value.replace("Z", "+00:00"))
    )
    if parsed.tzinfo is None:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "Timestamps must include a UTC offset or Z",
        )
    return parsed.astimezone(timezone.utc)


def synchronize_risico_libano(
    settings: RisicoSettings,
    *,
    requested_run_time: datetime | None = None,
    valid_start: datetime | None = None,
    valid_end: datetime | None = None,
    execution_mode: str = "scheduled",
) -> dict:
    client = CimaRisicoWcsClient(
        settings.cima_wcs_url,
        settings.request_timeout_seconds,
    )
    coverages = client.discover_ippf()
    available_runs = sorted({item.run_time for item in coverages})
    run_time = requested_run_time or available_runs[-1]
    run = start_product_run(
        FireProductKey.RISICO_LIBANO,
        run_time,
        execution_mode=execution_mode,
        requested_valid_start=valid_start,
        requested_valid_end=valid_end,
        metadata={"service": settings.cima_wcs_url, "interface": "OGC WCS"},
    )
    try:
        record_event(run, "discovery", "complete", {"coverage_count": len(coverages)})
        result = ingest_cima_ippf(
            settings,
            requested_run_time=run_time,
            valid_start=valid_start,
            valid_end=valid_end,
            include_aggregates=False,
        )
        checks = []
        for item in result["published_coverages"]:
            valid_time = parse_utc(item["valid_time"])
            uri = f"file://{Path(item['cog_path']).as_posix()}"
            register_input(
                run,
                role="authoritative_wcs_coverage",
                source_uri=f"{settings.cima_wcs_url}#{item['coverage_id']}",
                source_time=valid_time,
                metadata={"coverage_id": item["coverage_id"]},
            )
            dataset = get_product(FireProductKey.RISICO_LIBANO)
            dataset_row = db.fetch_one(
                "SELECT id FROM datasets WHERE name = %(name)s",
                {"name": dataset.dataset_name},
            )
            if dataset_row:
                register_catalog_output(
                    run,
                    dataset_id=str(dataset_row["id"]),
                    variable_key=dataset.variable_key,
                    valid_time=valid_time,
                    uri=uri,
                    metadata={"lead_time_hours": item["lead_time_hours"]},
                )
            checks.append(
                {
                    "valid_time": item["valid_time"],
                    "valid_cells": item["valid_cells"],
                    "minimum": item["minimum"],
                    "maximum": item["maximum"],
                    "status": "green" if item["valid_cells"] > 0 else "red",
                }
            )
        quality = "green" if checks and all(item["status"] == "green" for item in checks) else "red"
        finish_product_run(
            run,
            status="complete" if quality == "green" else "partial",
            output_count=len(checks),
            quality_status=quality,
            quality_checks=checks,
        )
        return {**result, "product_run_id": str(run.id), "quality_status": quality}
    except Exception as exc:
        category = (
            exc.category.value
            if isinstance(exc, PipelineError)
            else ErrorCategory.SOURCE_UNAVAILABLE.value
        )
        fail_product_run(run, exc, category=category)
        raise


def aggregate_risico_libano(
    settings: RisicoSettings,
    *,
    model_run_time: datetime,
    local_day: str | None = None,
    execution_mode: str = "scheduled",
) -> dict:
    run = start_product_run(
        FireProductKey.RISICO_LIBANO_AGGR,
        model_run_time,
        execution_mode=execution_mode,
        metadata={"local_day": local_day, "timezone": "Asia/Beirut"},
    )
    try:
        outputs = publish_cima_ippf_aggregates_from_catalog(
            settings,
            requested_run_time=model_run_time,
            requested_local_day=local_day,
        )
        if not outputs:
            raise PipelineError(
                ErrorCategory.MISSING_FORECAST_STEPS,
                "No complete authoritative IPPF day is available for aggregation",
                retryable=True,
            )
        product = get_product(FireProductKey.RISICO_LIBANO_AGGR)
        dataset = db.fetch_one(
            "SELECT id FROM datasets WHERE name = %(name)s",
            {"name": product.dataset_name},
        )
        checks = []
        for output in outputs:
            valid_time = parse_utc(output["valid_time"])
            uri = f"file://{Path(output['cog_path']).as_posix()}"
            register_input(
                run,
                role="risico_libano_slice_set",
                source_uri=f"catalog://{get_product(FireProductKey.RISICO_LIBANO).dataset_name}",
                source_time=valid_time,
                metadata={"source_slices": output["source_slices"]},
            )
            if dataset:
                register_catalog_output(
                    run,
                    dataset_id=str(dataset["id"]),
                    variable_key=product.variable_key,
                    valid_time=valid_time,
                    uri=uri,
                    metadata={"source_slices": output["source_slices"]},
                )
            checks.append(
                {
                    "valid_time": output["valid_time"],
                    "source_slices": output["source_slices"],
                    "status": "green" if output["source_slices"] >= 4 else "yellow",
                }
            )
        quality = "green" if all(item["status"] == "green" for item in checks) else "yellow"
        finish_product_run(
            run,
            status="complete",
            output_count=len(outputs),
            quality_status=quality,
            quality_checks=checks,
        )
        return {
            "status": "complete",
            "product_run_id": str(run.id),
            "quality_status": quality,
            "published": outputs,
        }
    except Exception as exc:
        category = (
            exc.category.value
            if isinstance(exc, PipelineError)
            else ErrorCategory.OUTPUT_VALIDATION_FAILED.value
        )
        fail_product_run(run, exc, category=category)
        raise


def _local_fli_rows(model_run_time: datetime) -> list[dict]:
    return db.fetch_all(
        """
        SELECT a.time, a.uri, a.checksum
        FROM datasets d
        JOIN dataset_assets a ON a.dataset_id = d.id
        WHERE d.name = 'RISICO Local Potential Fireline Intensity'
          AND a.variable_key = 'I'
          AND a.asset_type = 'raster_cog'
          AND a.model_run_time = %(run_time)s
        ORDER BY a.time
        """,
        {"run_time": model_run_time},
    )


def _aggregate_local_day(
    settings: RisicoSettings,
    *,
    model_run_time: datetime,
    local_day: str | None,
) -> list[dict]:
    rows = _local_fli_rows(model_run_time)
    if not rows:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            f"No local FLI assets exist for run {model_run_time.isoformat()}",
        )
    zone = ZoneInfo("Asia/Beirut")
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[row["time"].astimezone(zone).date().isoformat()].append(row)
    outputs = []
    product = get_product(FireProductKey.RISICOLEBANON_AGGR)
    for day_key, day_rows in grouped.items():
        if local_day and day_key != local_day:
            continue
        if len(day_rows) < product.aggregation.minimum_slices:
            continue
        arrays = []
        profile = None
        for row in day_rows:
            path = Path(row["uri"].removeprefix("file://"))
            register_path = str(path)
            if not path.is_file():
                raise PipelineError(
                    ErrorCategory.CORRUPT_FILE,
                    f"Cataloged local FLI input does not exist: {register_path}",
                )
            with rasterio.open(path) as source:
                if profile is None:
                    profile = source.profile.copy()
                elif (
                    source.crs != profile["crs"]
                    or source.transform != profile["transform"]
                    or source.width != profile["width"]
                    or source.height != profile["height"]
                ):
                    raise PipelineError(
                        ErrorCategory.OUTPUT_VALIDATION_FAILED,
                        "Local FLI grids differ within one aggregation day",
                    )
                values = source.read(1).astype("float32")
                if source.nodata is not None:
                    values[np.isclose(values, source.nodata)] = np.nan
                arrays.append(values)
        aggregate, statistics = daily_persistence(
            np.stack(arrays),
            percentile=product.aggregation.percentile,
            tail="upper",
        )
        valid_time = max(row["time"] for row in day_rows)
        asset = publish_computed_raster(
            data=aggregate,
            profile=profile,
            definition=PERSISTENCE_DEFINITIONS["I"],
            variable_key="I_daily_persistent",
            valid_time=valid_time,
            output_directory=(
                settings.data_root
                / "derived"
                / "risicolebanon-aggr"
                / model_run_time.strftime("%Y%m%dT%H%M%SZ")
            ),
            settings=settings,
            processing_version=product.processing_version,
            model_run_time=model_run_time,
        )
        outputs.append(
            {
                "asset": asset,
                "source_rows": day_rows,
                "statistics": statistics,
                "local_day": day_key,
            }
        )
    if not outputs:
        raise PipelineError(
            ErrorCategory.MISSING_FORECAST_STEPS,
            "No local day has enough FLI slices for deterministic aggregation",
            retryable=True,
        )
    return outputs


def aggregate_risicolebanon(
    settings: RisicoSettings,
    *,
    model_run_time: datetime,
    local_day: str | None = None,
    execution_mode: str = "scheduled",
) -> dict:
    run = start_product_run(
        FireProductKey.RISICOLEBANON_AGGR,
        model_run_time,
        execution_mode=execution_mode,
        metadata={"local_day": local_day, "timezone": "Asia/Beirut"},
    )
    try:
        outputs = _aggregate_local_day(
            settings,
            model_run_time=model_run_time,
            local_day=local_day,
        )
        checks = []
        for output in outputs:
            asset = output["asset"]
            for row in output["source_rows"]:
                register_input(
                    run,
                    role="local_fli_slice",
                    source_uri=row["uri"],
                    source_time=row["time"],
                    checksum=row["checksum"],
                )
            register_catalog_output(
                run,
                dataset_id=asset.dataset_id,
                variable_key=asset.variable_key,
                valid_time=asset.valid_time,
                uri=f"file://{asset.cog_path.as_posix()}",
                metadata={
                    "local_day": output["local_day"],
                    "statistics": output["statistics"].__dict__,
                },
            )
            checks.append(
                {
                    **output["statistics"].__dict__,
                    "valid_time": asset.valid_time.isoformat(),
                    "status": "green",
                }
            )
        finish_product_run(
            run,
            status="complete",
            output_count=len(outputs),
            quality_status="green",
            quality_checks=checks,
        )
        return {
            "status": "complete",
            "product_run_id": str(run.id),
            "quality_status": "green",
            "published": [
                {
                    "valid_time": item["asset"].valid_time.isoformat(),
                    "cog_path": str(item["asset"].cog_path),
                    "statistics": item["statistics"].__dict__,
                }
                for item in outputs
            ],
        }
    except Exception as exc:
        category = (
            exc.category.value
            if isinstance(exc, PipelineError)
            else ErrorCategory.OUTPUT_VALIDATION_FAILED.value
        )
        fail_product_run(run, exc, category=category)
        raise


def execute_risicolebanon(
    settings: RisicoSettings,
    *,
    model_run_time: datetime,
    manifest_path: str,
    execution_mode: str,
    executor: Callable[[str, str], dict],
) -> dict:
    run = start_product_run(
        FireProductKey.RISICOLEBANON,
        model_run_time,
        execution_mode=execution_mode,
        metadata={
            "engine_repository": settings.risico_repository_url,
            "engine_release": settings.risico_release,
            "engine_commit": settings.risico_commit,
            "profile": settings.risico_profile,
        },
    )
    try:
        manifest = Path(manifest_path).resolve()
        data_root = settings.data_root.resolve()
        if data_root not in manifest.parents:
            raise PipelineError(
                ErrorCategory.ACCESS_FORBIDDEN,
                "Local model manifests must be stored below DATA_DIR",
            )
        register_input(
            run,
            role="normalized_weather_manifest",
            source_uri=f"file://{manifest.as_posix()}",
            source_time=model_run_time,
        )
        result = executor(model_run_time.isoformat(), str(manifest))
        product = get_product(FireProductKey.RISICOLEBANON)
        dataset = db.fetch_one(
            "SELECT id FROM datasets WHERE name = %(name)s",
            {"name": product.dataset_name},
        )
        outputs = []
        if dataset:
            rows = _local_fli_rows(model_run_time)
            for row in rows:
                register_catalog_output(
                    run,
                    dataset_id=str(dataset["id"]),
                    variable_key=product.variable_key,
                    valid_time=row["time"],
                    uri=row["uri"],
                )
                outputs.append(row)
        quality = "green" if outputs else "red"
        checks = [
            {
                "name": "local_fli_outputs",
                "status": quality,
                "count": len(outputs),
                "engine_commit": settings.risico_commit,
            }
        ]
        finish_product_run(
            run,
            status="complete" if outputs else "failed",
            output_count=len(outputs),
            quality_status=quality,
            quality_checks=checks,
        )
        return {
            **result,
            "product_run_id": str(run.id),
            "quality_status": quality,
        }
    except Exception as exc:
        category = (
            exc.category.value
            if isinstance(exc, PipelineError)
            else ErrorCategory.MODEL_EXECUTION_FAILED.value
        )
        fail_product_run(run, exc, category=category)
        raise
