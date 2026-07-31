from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import numpy as np
import rasterio

from app import db
from app.risico.config import RisicoSettings
from app.risico.errors import ErrorCategory, PipelineError
from app.risico.products import FireProductKey, get_product
from app.risico.publication import publish_computed_raster
from app.risico.run_tracking import (
    fail_product_run,
    finish_product_run,
    register_catalog_output,
    register_input,
    start_product_run,
)
from app.risico.storage import sha256_file
from app.risico.zonal_rate_of_spread import (
    RESOLUTIONS,
    STATISTICS,
    aggregate_definition,
    aggregate_rate_of_spread_statistics,
    aggregate_variable_key,
    load_boundary_collection,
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


def _local_asset_rows(
    model_run_time: datetime,
    *,
    dataset_name: str,
    variable_key: str,
) -> list[dict]:
    return db.fetch_all(
        """
        SELECT a.time, a.uri, a.checksum
        FROM datasets d
        JOIN dataset_assets a ON a.dataset_id = d.id
        WHERE d.name = %(dataset_name)s
          AND a.variable_key = %(variable_key)s
          AND a.asset_type = 'raster_cog'
          AND a.model_run_time = %(run_time)s
        ORDER BY a.time
        """,
        {
            "dataset_name": dataset_name,
            "variable_key": variable_key,
            "run_time": model_run_time,
        },
    )


def _local_rate_of_spread_rows(model_run_time: datetime) -> list[dict]:
    return _local_asset_rows(
        model_run_time,
        dataset_name="RISICOLEBANON",
        variable_key="V",
    )


def _aggregate_local_rate_of_spread(
    settings: RisicoSettings,
    *,
    model_run_time: datetime,
    local_day: str | None,
) -> list[dict]:
    rows = _local_rate_of_spread_rows(model_run_time)
    if not rows:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            f"No local RISICOLEBANON Rate of Spread assets exist for run "
            f"{model_run_time.isoformat()}",
        )
    zone = ZoneInfo("Asia/Beirut")
    if local_day:
        rows = [
            row
            for row in rows
            if row["time"].astimezone(zone).date().isoformat() == local_day
        ]
    if not rows:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            f"No local Rate of Spread assets exist for Lebanon day {local_day}",
        )

    boundary_sets = {
        resolution: load_boundary_collection(settings, resolution)
        for resolution in RESOLUTIONS
    }
    outputs = []
    product = get_product(FireProductKey.RISICOLEBANON_AGGR)
    output_root = (
        settings.data_root
        / "derived"
        / "risicolebanon-aggr"
        / model_run_time.strftime("%Y%m%dT%H%M%SZ")
    )
    for row in rows:
        path = Path(row["uri"].removeprefix("file://"))
        if not path.is_file():
            raise PipelineError(
                ErrorCategory.CORRUPT_FILE,
                f"Cataloged local Rate of Spread input does not exist: {path}",
            )
        with rasterio.open(path) as source:
            profile = source.profile.copy()
            values = source.read(1).astype("float32")
            if source.nodata is not None:
                values[np.isclose(values, source.nodata)] = np.nan

        for resolution, boundaries in boundary_sets.items():
            aggregates = aggregate_rate_of_spread_statistics(
                values,
                profile=profile,
                boundaries=boundaries,
            )
            for statistic_code, zonal in aggregates.items():
                variable_key = aggregate_variable_key(resolution, statistic_code)
                asset = publish_computed_raster(
                    data=zonal.raster,
                    profile=profile,
                    definition=aggregate_definition(resolution, statistic_code),
                    variable_key=variable_key,
                    valid_time=row["time"],
                    output_directory=output_root / variable_key.lower(),
                    settings=settings,
                    processing_version=product.processing_version,
                    model_run_time=model_run_time,
                )
                outputs.append(
                    {
                        "asset": asset,
                        "source_row": row,
                        "boundaries": boundaries,
                        "statistics": zonal.metadata(),
                        "local_day": row["time"].astimezone(zone).date().isoformat(),
                    }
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
        outputs = _aggregate_local_rate_of_spread(
            settings,
            model_run_time=model_run_time,
            local_day=local_day,
        )
        registered_boundaries: set[str] = set()
        checks = []
        for output in outputs:
            asset = output["asset"]
            row = output["source_row"]
            register_input(
                run,
                role=f"local_rate_of_spread_{row['time'].isoformat()}",
                source_uri=row["uri"],
                source_time=row["time"],
                checksum=row["checksum"],
            )
            boundaries = output["boundaries"]
            if boundaries.resolution not in registered_boundaries:
                register_input(
                    run,
                    role=f"{boundaries.resolution.lower()}_boundaries",
                    source_uri=f"file://{boundaries.cache_path.as_posix()}",
                    checksum=boundaries.checksum,
                    metadata={"upstream_url": boundaries.source_url},
                )
                registered_boundaries.add(boundaries.resolution)
            register_catalog_output(
                run,
                dataset_id=asset.dataset_id,
                variable_key=asset.variable_key,
                valid_time=asset.valid_time,
                uri=f"file://{asset.cog_path.as_posix()}",
                metadata={
                    "local_day": output["local_day"],
                    "statistics": output["statistics"],
                },
            )
            checks.append(
                {
                    **output["statistics"],
                    "valid_time": asset.valid_time.isoformat(),
                    "status": "green",
                }
            )
        finish_product_run(
            run,
            status="complete",
            output_count=len(outputs),
            quality_status="yellow",
            quality_checks=checks,
        )
        return {
            "status": "complete",
            "product_run_id": str(run.id),
            "quality_status": "yellow",
            "quality_note": (
                "Technically validated local output; scientific equivalence to the "
                "CIMA product remains subject to independent numerical validation."
            ),
            "published": [
                {
                    "valid_time": item["asset"].valid_time.isoformat(),
                    "cog_path": str(item["asset"].cog_path),
                    "variable_key": item["asset"].variable_key,
                    "statistics": item["statistics"],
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
    ppf_run = start_product_run(
        FireProductKey.RISICOLEBANON_LOCAL_PPF,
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
        register_input(
            ppf_run,
            role="normalized_weather_manifest",
            source_uri=f"file://{manifest.as_posix()}",
            source_time=model_run_time,
        )
        result = executor(model_run_time.isoformat(), str(manifest))
        ppf_metadata = result.get("ppf") or {}
        ppf_source = str(ppf_metadata.get("source") or "generated://unknown")
        register_input(
            run,
            role="seasonal_ppf",
            source_uri=ppf_source,
            checksum=ppf_metadata.get("checksum"),
            metadata=ppf_metadata,
        )
        register_input(
            ppf_run,
            role="seasonal_ppf",
            source_uri=ppf_source,
            checksum=ppf_metadata.get("checksum"),
            metadata=ppf_metadata,
        )
        product = get_product(FireProductKey.RISICOLEBANON)
        dataset = db.fetch_one(
            "SELECT id FROM datasets WHERE name = %(name)s",
            {"name": product.dataset_name},
        )
        outputs = []
        if dataset:
            rows = _local_asset_rows(
                model_run_time,
                dataset_name=product.dataset_name,
                variable_key=product.variable_key,
            )
            for row in rows:
                register_catalog_output(
                    run,
                    dataset_id=str(dataset["id"]),
                    variable_key=product.variable_key,
                    valid_time=row["time"],
                    uri=row["uri"],
                )
                outputs.append(row)
        ppf_product = get_product(FireProductKey.RISICOLEBANON_LOCAL_PPF)
        ppf_dataset = db.fetch_one(
            "SELECT id FROM datasets WHERE name = %(name)s",
            {"name": ppf_product.dataset_name},
        )
        ppf_outputs = []
        if ppf_dataset:
            rows = _local_asset_rows(
                model_run_time,
                dataset_name=ppf_product.dataset_name,
                variable_key=ppf_product.variable_key,
            )
            for row in rows:
                register_catalog_output(
                    ppf_run,
                    dataset_id=str(ppf_dataset["id"]),
                    variable_key=ppf_product.variable_key,
                    valid_time=row["time"],
                    uri=row["uri"],
                )
                ppf_outputs.append(row)
        profile_name = settings.risico_profile.lower()
        experimental_profile = "experimental" in profile_name or "public_reference_fitted" in profile_name
        quality = (
            "red"
            if not outputs or experimental_profile
            else "yellow"
        )
        checks = [
            {
                "name": "local_rate_of_spread_outputs",
                "status": "green" if outputs else "red",
                "count": len(outputs),
                "engine_commit": settings.risico_commit,
            },
            {
                "name": "local_scientific_calibration",
                "status": (
                    "red"
                    if experimental_profile
                    else "yellow"
                ),
                "profile": settings.risico_profile,
            },
        ]
        finish_product_run(
            run,
            status="complete" if outputs else "failed",
            output_count=len(outputs),
            quality_status=quality,
            quality_checks=checks,
            metadata={
                "ppf": ppf_metadata,
                "scientific_equivalence": (
                    "experimental_proxy_not_cima_equivalent"
                    if experimental_profile
                    else "requires_external_validation"
                ),
            },
        )
        finish_product_run(
            ppf_run,
            status="complete" if ppf_outputs else "failed",
            output_count=len(ppf_outputs),
            quality_status="red",
            quality_checks=[
                {
                    "name": "local_ppf_adjusted_fireline_intensity_outputs",
                    "status": "green" if ppf_outputs else "red",
                    "count": len(ppf_outputs),
                    "engine_commit": settings.risico_commit,
                },
                {
                    "name": "local_ppf_scientific_calibration",
                    "status": "red",
                    "profile": settings.risico_profile,
                    "reason": "requires authoritative external calibration",
                },
            ],
            metadata={
                "ppf": ppf_metadata,
                "scientific_equivalence": "proxy_not_cima_equivalent",
            },
        )
        return {
            **result,
            "product_run_id": str(run.id),
            "ppf_product_run_id": str(ppf_run.id),
            "quality_status": quality,
        }
    except Exception as exc:
        category = (
            exc.category.value
            if isinstance(exc, PipelineError)
            else ErrorCategory.MODEL_EXECUTION_FAILED.value
        )
        fail_product_run(run, exc, category=category)
        fail_product_run(ppf_run, exc, category=category)
        raise
