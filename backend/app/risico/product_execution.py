from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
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
    aggregate_daily_rate_of_spread_statistics,
    aggregate_definition,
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
    rows_by_day: dict[str, list[dict]] = {}
    for row in rows:
        utc_day = row["time"].astimezone(timezone.utc).date().isoformat()
        rows_by_day.setdefault(utc_day, []).append(row)
    if local_day:
        rows_by_day = {
            day: day_rows for day, day_rows in rows_by_day.items() if day == local_day
        }

    expected_hours = set(range(0, 24, 3))
    complete_days = {
        day: sorted(day_rows, key=lambda item: item["time"])
        for day, day_rows in rows_by_day.items()
        if {item["time"].astimezone(timezone.utc).hour for item in day_rows}
        == expected_hours
    }
    if not complete_days:
        requested = f" {local_day}" if local_day else ""
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            f"No complete eight-frame UTC aggregation day{requested} exists for "
            f"RISICOLEBANON run {model_run_time.isoformat()}",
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
    for utc_day, day_rows in sorted(complete_days.items()):
        frames = []
        profile = None
        for row in day_rows:
            path = Path(row["uri"].removeprefix("file://"))
            if not path.is_file():
                raise PipelineError(
                    ErrorCategory.CORRUPT_FILE,
                    f"Cataloged local Rate of Spread input does not exist: {path}",
                )
            with rasterio.open(path) as source:
                current_profile = source.profile.copy()
                values = source.read(1).astype("float32")
                if source.nodata is not None:
                    values[np.isclose(values, source.nodata)] = np.nan
            if profile is None:
                profile = current_profile
            elif (
                current_profile["height"] != profile["height"]
                or current_profile["width"] != profile["width"]
                or current_profile["crs"] != profile["crs"]
                or current_profile["transform"] != profile["transform"]
            ):
                raise PipelineError(
                    ErrorCategory.OUTPUT_VALIDATION_FAILED,
                    f"RISICOLEBANON frames for {utc_day} do not share one grid",
                )
            frames.append(values)

        stack = np.stack(frames)
        valid_time = datetime.fromisoformat(f"{utc_day}T00:00:00+00:00")
        for resolution, boundaries in boundary_sets.items():
            aggregates = aggregate_daily_rate_of_spread_statistics(
                stack,
                profile=profile,
                boundaries=boundaries,
                expected_steps=8,
            )
            for statistic_code, zonal in aggregates.items():
                variable_key = aggregate_variable_key(resolution, statistic_code)
                asset = publish_computed_raster(
                    data=zonal.raster,
                    profile=profile,
                    definition=aggregate_definition(resolution, statistic_code),
                    variable_key=variable_key,
                    valid_time=valid_time,
                    output_directory=output_root / variable_key.lower(),
                    settings=settings,
                    processing_version=product.processing_version,
                    model_run_time=model_run_time,
                )
                outputs.append(
                    {
                        "asset": asset,
                        "source_rows": day_rows,
                        "boundaries": boundaries,
                        "statistics": zonal.metadata(),
                        "aggregation_day": utc_day,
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
        metadata={"aggregation_day": local_day, "timezone": "UTC"},
    )
    try:
        outputs = _aggregate_local_rate_of_spread(
            settings,
            model_run_time=model_run_time,
            local_day=local_day,
        )
        registered_boundaries: set[str] = set()
        registered_source_times: set[datetime] = set()
        checks = []
        for output in outputs:
            asset = output["asset"]
            for row in output["source_rows"]:
                if row["time"] in registered_source_times:
                    continue
                register_input(
                    run,
                    role=f"local_rate_of_spread_{row['time'].isoformat()}",
                    source_uri=row["uri"],
                    source_time=row["time"],
                    checksum=row["checksum"],
                )
                registered_source_times.add(row["time"])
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
                    "aggregation_day": output["aggregation_day"],
                    "timezone": "UTC",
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
        published_uris = [
            f"file://{output['asset'].cog_path.as_posix()}" for output in outputs
        ]
        with db.get_conn() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    DELETE FROM dataset_assets asset
                    USING datasets dataset
                    WHERE asset.dataset_id = dataset.id
                      AND dataset.name = 'RISICOLEBANON_AGGR'
                      AND asset.model_run_time = %(run_time)s
                      AND NOT (asset.uri = ANY(%(published_uris)s))
                    """,
                    {
                        "run_time": model_run_time,
                        "published_uris": published_uris,
                    },
                )
            conn.commit()
        finish_product_run(
            run,
            status="complete",
            output_count=len(outputs),
            quality_status="yellow",
            quality_checks=checks,
            metadata={
                "temporal_method": (
                    "daily_upper_tail_mean_of_pooled_tri_hourly_zone_values"
                ),
                "timezone": "UTC",
            },
        )
        return {
            "status": "complete",
            "product_run_id": str(run.id),
            "quality_status": "yellow",
            "quality_note": (
                "The public DEWETRA temporal aggregation contract is implemented. "
                "Local values still require independent numerical calibration against "
                "an authoritative reference."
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
            "warm_state_mode": settings.risico_warm_state_mode,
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
            "warm_state_mode": settings.risico_warm_state_mode,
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
