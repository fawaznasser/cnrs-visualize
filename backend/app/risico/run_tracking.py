from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

from psycopg.types.json import Json

from app import db
from app.risico.products import FireProduct, FireProductKey, get_product
from app.risico.storage import sha256_file


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("Execution timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class ProductRun:
    id: UUID
    product: FireProduct
    model_run_time: datetime
    execution_mode: str


def start_product_run(
    product_key: str | FireProductKey,
    model_run_time: datetime,
    *,
    execution_mode: str,
    requested_valid_start: datetime | None = None,
    requested_valid_end: datetime | None = None,
    metadata: dict[str, Any] | None = None,
) -> ProductRun:
    product = get_product(product_key)
    model_run_time = _utc(model_run_time)
    row = db.execute_returning(
        """
        INSERT INTO wildfire_product_runs (
            product_key, model_run_time, execution_mode, status,
            processing_version, configuration_checksum,
            requested_valid_start, requested_valid_end, started_at, metadata
        ) VALUES (
            %(product_key)s, %(model_run_time)s, %(execution_mode)s, 'running',
            %(processing_version)s, %(configuration_checksum)s,
            %(valid_start)s, %(valid_end)s, now(), %(metadata)s
        )
        ON CONFLICT (
            product_key, model_run_time, execution_mode,
            processing_version, configuration_checksum
        ) DO UPDATE SET
            status = 'running', requested_valid_start = EXCLUDED.requested_valid_start,
            requested_valid_end = EXCLUDED.requested_valid_end,
            started_at = now(), completed_at = NULL, error_category = NULL,
            error_message = NULL, metadata = wildfire_product_runs.metadata || EXCLUDED.metadata
        RETURNING id
        """,
        {
            "product_key": product.key.value,
            "model_run_time": model_run_time,
            "execution_mode": execution_mode,
            "processing_version": product.processing_version,
            "configuration_checksum": product.configuration_checksum,
            "valid_start": _utc(requested_valid_start) if requested_valid_start else None,
            "valid_end": _utc(requested_valid_end) if requested_valid_end else None,
            "metadata": Json(metadata or {}),
        },
    )
    run = ProductRun(UUID(str(row["id"])), product, model_run_time, execution_mode)
    record_event(run, "execution", "started", {"mode": execution_mode})
    return run


def record_event(
    run: ProductRun,
    stage: str,
    status: str,
    details: dict[str, Any] | None = None,
) -> None:
    db.execute(
        """
        INSERT INTO wildfire_product_run_events (run_id, stage, status, details)
        VALUES (%(run_id)s, %(stage)s, %(status)s, %(details)s)
        """,
        {
            "run_id": run.id,
            "stage": stage,
            "status": status,
            "details": Json(details or {}),
        },
    )


def register_input(
    run: ProductRun,
    *,
    role: str,
    source_uri: str,
    source_time: datetime | None = None,
    checksum: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    local_path = Path(source_uri.removeprefix("file://"))
    if checksum is None and source_uri.startswith("file://") and local_path.is_file():
        checksum = sha256_file(local_path)
    db.execute(
        """
        INSERT INTO wildfire_product_run_inputs (
            run_id, role, source_uri, source_time, checksum, metadata
        ) VALUES (
            %(run_id)s, %(role)s, %(source_uri)s, %(source_time)s, %(checksum)s, %(metadata)s
        )
        ON CONFLICT (run_id, role, source_uri) DO UPDATE SET
            source_time = EXCLUDED.source_time, checksum = EXCLUDED.checksum,
            metadata = EXCLUDED.metadata
        """,
        {
            "run_id": run.id,
            "role": role,
            "source_uri": source_uri,
            "source_time": _utc(source_time) if source_time else None,
            "checksum": checksum,
            "metadata": Json(metadata or {}),
        },
    )


def register_catalog_output(
    run: ProductRun,
    *,
    dataset_id: str,
    variable_key: str,
    valid_time: datetime,
    uri: str,
    role: str = "primary",
    metadata: dict[str, Any] | None = None,
) -> None:
    row = db.fetch_one(
        """
        SELECT id, checksum
        FROM dataset_assets
        WHERE dataset_id = %(dataset_id)s::uuid
          AND variable_key = %(variable_key)s
          AND time = %(valid_time)s
          AND uri = %(uri)s
        ORDER BY created_at DESC
        LIMIT 1
        """,
        {
            "dataset_id": dataset_id,
            "variable_key": variable_key,
            "valid_time": _utc(valid_time),
            "uri": uri,
        },
    )
    db.execute(
        """
        INSERT INTO wildfire_product_run_outputs (
            run_id, dataset_asset_id, role, variable_key, valid_time,
            uri, checksum, metadata
        ) VALUES (
            %(run_id)s, %(asset_id)s, %(role)s, %(variable_key)s,
            %(valid_time)s, %(uri)s, %(checksum)s, %(metadata)s
        )
        ON CONFLICT (run_id, role, variable_key, valid_time) DO UPDATE SET
            dataset_asset_id = EXCLUDED.dataset_asset_id, uri = EXCLUDED.uri,
            checksum = EXCLUDED.checksum, metadata = EXCLUDED.metadata
        """,
        {
            "run_id": run.id,
            "asset_id": row["id"] if row else None,
            "role": role,
            "variable_key": variable_key,
            "valid_time": _utc(valid_time),
            "uri": uri,
            "checksum": row["checksum"] if row else None,
            "metadata": Json(metadata or {}),
        },
    )


def finish_product_run(
    run: ProductRun,
    *,
    status: str,
    output_count: int,
    quality_status: str,
    quality_checks: list[dict[str, Any]],
    metadata: dict[str, Any] | None = None,
) -> None:
    db.execute(
        """
        UPDATE wildfire_product_runs
        SET status = %(status)s, completed_at = now(), output_count = %(output_count)s,
            quality_status = %(quality_status)s, quality_checks = %(quality_checks)s,
            metadata = metadata || %(metadata)s::jsonb
        WHERE id = %(run_id)s
        """,
        {
            "run_id": run.id,
            "status": status,
            "output_count": output_count,
            "quality_status": quality_status,
            "quality_checks": Json(quality_checks),
            "metadata": Json(metadata or {}),
        },
    )
    record_event(run, "execution", status, {"output_count": output_count})


def fail_product_run(run: ProductRun, error: Exception, *, category: str) -> None:
    db.execute(
        """
        UPDATE wildfire_product_runs
        SET status = 'failed', completed_at = now(), quality_status = 'red',
            error_category = %(category)s, error_message = %(message)s
        WHERE id = %(run_id)s
        """,
        {
            "run_id": run.id,
            "category": category,
            "message": str(error)[:4000],
        },
    )
    record_event(run, "execution", "failed", {"category": category, "message": str(error)[:1000]})
