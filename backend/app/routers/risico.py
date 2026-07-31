import json
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

import rasterio
import requests
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from pyproj import Transformer

from app import db
from app.auth import User, require_role
from app.risico.adapter import OfficialRisicoAdapter
from app.risico.authorized_products import authorized_product_statuses
from app.risico.config import get_risico_settings
from app.risico.discovery import analyze_har
from app.risico.parity import audit_risico_libano_parity
from app.risico.products import FireProductKey, get_product, product_list
from app.risico.static_sources import cnrs_local_wildfire_layers, lri_wildfire_layers
from app.risico.tasks import run_public_ingestion
from app.celery_app import celery_app


router = APIRouter(tags=["risico"])
admin_dependency = require_role(["admin"])

CIMA_RISICO_LAYER_PATTERN = re.compile(
    r"^dds:RISICOLIBANO_RISICOLIBANO_IPPF_-_\d{13}_\d{13}$"
)


class HarDiscoveryRequest(BaseModel):
    har: dict
    search_terms: list[str] | None = None


class IngestionRunRequest(BaseModel):
    job_name: str
    run_key: str = "latest"


class FireProductRunRequest(BaseModel):
    model_run_time: datetime | None = None
    valid_start: datetime | None = None
    valid_end: datetime | None = None
    local_day: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    manifest_path: str | None = None
    historical: bool = False


@router.get("/risico/fire-products")
def list_fire_products():
    rows = db.fetch_all(
        """
        SELECT product_key, id AS run_id, model_run_time, execution_mode, status,
            processing_version, configuration_checksum, started_at, completed_at,
            output_count, quality_status, quality_checks, error_category,
            error_message, metadata
        FROM wildfire_product_runs
        ORDER BY product_key, model_run_time DESC, created_at DESC
        """
    )
    contracts = {
        product.key.value: (
            product.processing_version,
            product.configuration_checksum,
        )
        for product in product_list()
    }
    latest = {}
    for row in rows:
        contract = contracts.get(row["product_key"])
        if (
            contract
            and row["processing_version"] == contract[0]
            and row["configuration_checksum"] == contract[1]
            and row["product_key"] not in latest
        ):
            latest[row["product_key"]] = row
    catalog = {
        row["name"]: row
        for row in db.fetch_all(
            """
            SELECT d.id, d.name, d.min_time, d.max_time, d.updated_at,
                   COUNT(a.id) AS asset_count
            FROM datasets d
            LEFT JOIN dataset_assets a ON a.dataset_id = d.id
            WHERE d.name = ANY(%(names)s)
            GROUP BY d.id
            """,
            {"names": [product.dataset_name for product in product_list()]},
        )
    }
    products = []
    for product in product_list():
        item = product.public_dict()
        item["latest_run"] = latest.get(product.key.value)
        item["catalog"] = catalog.get(product.dataset_name)
        item["available"] = bool(item["catalog"] and item["catalog"]["asset_count"])
        products.append(item)
    return {"products": products}


@router.get("/risico/parity/libano")
def get_risico_libano_parity(
    run_time: str = Query(..., description="Exact UTC model run time"),
    valid_time: str = Query(..., description="Exact UTC forecast valid time"),
):
    try:
        return audit_risico_libano_parity(
            run_time=run_time,
            valid_time=valid_time,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/risico/fire-products/{product_key}/runs")
def list_fire_product_runs(product_key: FireProductKey, limit: int = Query(50, ge=1, le=500)):
    return {
        "runs": db.fetch_all(
            """
            SELECT id, product_key, model_run_time, execution_mode, status,
                   processing_version, configuration_checksum,
                   requested_valid_start, requested_valid_end, started_at,
                   completed_at, output_count, quality_status, quality_checks,
                   error_category, error_message, metadata
            FROM wildfire_product_runs
            WHERE product_key = %(product_key)s
            ORDER BY model_run_time DESC, created_at DESC
            LIMIT %(limit)s
            """,
            {"product_key": product_key.value, "limit": limit},
        )
    }


@router.get("/risico/fire-products/runs/{run_id}/lineage")
def get_fire_product_lineage(run_id: UUID):
    run = db.fetch_one(
        "SELECT * FROM wildfire_product_runs WHERE id = %(run_id)s",
        {"run_id": run_id},
    )
    if not run:
        raise HTTPException(status_code=404, detail="Product run not found")
    return {
        "run": run,
        "inputs": db.fetch_all(
            """
            SELECT role, source_uri, source_time, checksum, metadata, created_at
            FROM wildfire_product_run_inputs
            WHERE run_id = %(run_id)s ORDER BY source_time, role
            """,
            {"run_id": run_id},
        ),
        "outputs": db.fetch_all(
            """
            SELECT dataset_asset_id, role, variable_key, valid_time, uri,
                   checksum, metadata, created_at
            FROM wildfire_product_run_outputs
            WHERE run_id = %(run_id)s ORDER BY valid_time, role
            """,
            {"run_id": run_id},
        ),
        "events": db.fetch_all(
            """
            SELECT occurred_at, stage, status, details
            FROM wildfire_product_run_events
            WHERE run_id = %(run_id)s ORDER BY occurred_at
            """,
            {"run_id": run_id},
        ),
    }


@router.post(
    "/admin/risico/fire-products/{product_key}/run",
    dependencies=[Depends(admin_dependency)],
)
def run_fire_product(product_key: FireProductKey, request: FireProductRunRequest):
    mode = "historical" if request.historical else "manual"
    run_time = request.model_run_time.isoformat() if request.model_run_time else None
    if product_key == FireProductKey.RISICO_LIBANO:
        task_name = "risico.ingest_cima_ippf"
        args = [
            run_time,
            request.valid_start.isoformat() if request.valid_start else None,
            request.valid_end.isoformat() if request.valid_end else None,
            mode,
        ]
    elif product_key in {
        FireProductKey.RISICOLEBANON,
        FireProductKey.RISICOLEBANON_LOCAL_PPF,
    }:
        if not run_time or not request.manifest_path:
            raise HTTPException(
                status_code=422,
                detail=(
                    "model_run_time and manifest_path are required for local "
                    "RISICO-2023 execution"
                ),
            )
        task_name = "risico.run_risicolebanon"
        args = [run_time, request.manifest_path, mode]
    elif product_key == FireProductKey.RISICO_LIBANO_AGGR:
        task_name = "risico.aggregate_libano"
        args = [run_time, request.local_day, mode]
    else:
        task_name = "risico.aggregate_risicolebanon"
        args = [run_time, request.local_day, mode]
    task = celery_app.send_task(task_name, args=args)
    return {
        "status": "queued",
        "task_id": task.id,
        "product": get_product(product_key).public_dict(),
        "execution_mode": mode,
    }


@router.get("/risico/cima-wms")
def render_cima_risico_wms(
    layer: str = Query(...),
    bbox: str = Query(...),
    width: int = Query(256, ge=1, le=512),
    height: int = Query(256, ge=1, le=512),
):
    """Proxy the external CIMA IPPF reference portrayal for parity inspection."""
    if not CIMA_RISICO_LAYER_PATTERN.fullmatch(layer):
        raise HTTPException(status_code=400, detail="Unsupported CIMA RISICO layer")
    try:
        coordinates = [float(value) for value in bbox.split(",")]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid WMS bounding box") from exc
    if len(coordinates) != 4 or coordinates[0] >= coordinates[2] or coordinates[1] >= coordinates[3]:
        raise HTTPException(status_code=400, detail="Invalid WMS bounding box")

    settings = get_risico_settings()
    wms_url = (settings.cima_wcs_url or "https://dds.cimafoundation.org/dds/wcs").rsplit("/", 1)[0] + "/wms"
    try:
        upstream = requests.get(
            wms_url,
            params={
                "service": "WMS",
                "version": "1.1.1",
                "request": "GetMap",
                "layers": layer,
                "styles": "ACR4RisicoI",
                "srs": "EPSG:3857",
                "bbox": ",".join(str(value) for value in coordinates),
                "width": width,
                "height": height,
                "format": "image/png",
                "transparent": "true",
            },
            timeout=settings.request_timeout_seconds,
        )
        upstream.raise_for_status()
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail="CIMA RISICO rendering is temporarily unavailable") from exc
    if "image/png" not in upstream.headers.get("content-type", "").lower():
        raise HTTPException(status_code=502, detail="CIMA returned an invalid map response")
    return Response(
        content=upstream.content,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=900"},
    )


@router.get("/risico/static/wildfire-layers")
def list_wildfire_static_layers():
    settings = get_risico_settings()
    local_layers = cnrs_local_wildfire_layers(settings.data_root)
    return {
        "layers": [
            layer.as_dict()
            for layer in (*local_layers, *lri_wildfire_layers())
        ],
        "operational_note": (
            "CNRS local layers are generated from the supplied Lebanon GIS inputs. "
            "Public LRI layers remain visualization-only because their original "
            "categorical rasters and reuse authorization are unavailable."
        ),
    }


@router.get("/risico/authorized/products")
def list_authorized_risico_products():
    rows = db.fetch_all(
        """
        SELECT layer_name, layer_title, service_type, data_classification,
               last_successful_retrieval
        FROM source_services
        WHERE UPPER(COALESCE(layer_name, '') || ' ' || COALESCE(layer_title, ''))
              LIKE '%%RISICO%%'
        ORDER BY layer_name NULLS LAST, layer_title NULLS LAST
        """
    )
    products = authorized_product_statuses(rows)
    return {
        "products": products,
        "discovered_count": sum(1 for product in products if product["discovered"]),
        "operational_note": (
            "Authorized products become renderable only after their DEWETRA service "
            "metadata is discovered and a numeric or rendered ingestion path is validated."
        ),
    }


@router.get("/data-sources")
def list_data_sources():
    return db.fetch_all(
        """
        SELECT id, provider, layer_name, layer_title, abstract, service_type,
               base_endpoint, ST_AsGeoJSON(bbox) AS bbox, native_crs, supported_crs,
               spatial_resolution, time_dimension, available_timestamps,
               forecast_initialization, forecast_valid_time, lead_time_hours, unit,
               style, data_classification, license, authentication_required,
               last_successful_retrieval, source_checksum, raw_metadata_path,
               metadata, created_at, updated_at
        FROM source_services
        ORDER BY provider, layer_title NULLS LAST, layer_name NULLS LAST
        """
    )


@router.get("/data-sources/{source_id}")
def get_data_source(source_id: UUID):
    row = db.fetch_one(
        """
        SELECT *, ST_AsGeoJSON(bbox) AS bbox_geojson
        FROM source_services WHERE id = %(id)s
        """,
        {"id": source_id},
    )
    if not row:
        raise HTTPException(status_code=404, detail="Data source not found")
    return row


@router.get("/model-runs")
def list_model_runs(limit: int = Query(50, ge=1, le=500)):
    return db.fetch_all(
        """
        SELECT * FROM model_runs
        ORDER BY model_run_time DESC
        LIMIT %(limit)s
        """,
        {"limit": limit},
    )


@router.get("/model-runs/{run_id}")
def get_model_run(run_id: UUID):
    run = db.fetch_one("SELECT * FROM model_runs WHERE id = %(id)s", {"id": run_id})
    if not run:
        raise HTTPException(status_code=404, detail="Model run not found")
    run["fields"] = db.fetch_all(
        """
        SELECT id, valid_time, lead_time_hours, variable_name, original_variable_name,
               unit, original_unit, spatial_resolution, native_crs, processing_crs,
               vertical_level, ensemble_member, source_url, checksum, retrieval_time,
               license, quality_flags, asset_uri, asset_format
        FROM forecast_fields WHERE run_id = %(id)s
        ORDER BY valid_time, variable_name
        """,
        {"id": run_id},
    )
    return run


@router.get("/risico/latest")
def get_latest_risico():
    run = db.fetch_one(
        """
        SELECT * FROM model_runs
        WHERE model_name = 'RISICO' AND status IN ('complete', 'partial')
        ORDER BY model_run_time DESC LIMIT 1
        """
    )
    if not run:
        return {
            "status": "unavailable",
            "reason": "No validated RISICO run has been published",
            "adapter": OfficialRisicoAdapter(get_risico_settings()).availability(),
        }
    return get_model_run(run["id"])


@router.get("/risico/times")
def get_risico_times():
    return db.fetch_all(
        """
        SELECT DISTINCT valid_time
        FROM forecast_fields f
        JOIN model_runs r ON r.id = f.run_id
        WHERE r.model_name = 'RISICO' AND r.status IN ('complete', 'partial')
        ORDER BY valid_time
        """
    )


@router.get("/risico/point")
def get_risico_point(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    time: datetime | None = None,
    variable: str = "V",
    interpolation: str = Query("nearest", pattern="^(nearest|bilinear)$"),
):
    field = db.fetch_one(
        """
        SELECT f.*
        FROM forecast_fields f
        JOIN model_runs r ON r.id = f.run_id
        WHERE r.model_name = 'RISICO'
          AND r.status IN ('complete', 'partial')
          AND f.variable_name = %(variable)s
          AND (%(time)s::timestamptz IS NULL OR f.valid_time <= %(time)s::timestamptz)
        ORDER BY f.valid_time DESC
        LIMIT 1
        """,
        {"variable": variable, "time": time},
    )
    if not field:
        raise HTTPException(status_code=404, detail="No validated RISICO field is available")

    path = Path(field["asset_uri"].replace("file://", "", 1))
    if not path.exists():
        raise HTTPException(status_code=503, detail="Published raster asset is unavailable")
    with rasterio.open(path) as src:
        transformer = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
        x, y = transformer.transform(lon, lat)
        row, col = src.index(x, y)
        if row < 0 or col < 0 or row >= src.height or col >= src.width:
            raise HTTPException(status_code=404, detail="Point is outside the raster")
        value = float(src.read(1)[row, col])
        center_x, center_y = src.xy(row, col)
        distance = ((x - center_x) ** 2 + (y - center_y) ** 2) ** 0.5 if src.crs.is_projected else None
        if src.nodata is not None and value == src.nodata:
            value = None

    return {
        "value": value,
        "nearest_grid_distance_meters": distance,
        "source_resolution": field["spatial_resolution"],
        "interpolation_method": interpolation,
        "forecast_initialization": field["model_run_time"],
        "valid_time": field["valid_time"],
        "lead_time_hours": field["lead_time_hours"],
        "unit": field["unit"],
        "quality_flags": field["quality_flags"],
        "source_provider": field["source_provider"],
        "note": "Bilinear interpolation is requested but does not increase source resolution" if interpolation == "bilinear" else None,
    }


@router.get("/risico/areas/{area_id}")
def get_risico_area(area_id: str):
    rows = db.fetch_all(
        """
        SELECT * FROM risico_area_stats
        WHERE area_id = %(area_id)s
        ORDER BY valid_time DESC, variable_name
        """,
        {"area_id": area_id},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Area statistics not found")
    return rows


@router.get("/fires/active")
def get_active_fires(hours: int = Query(24, ge=1, le=240)):
    rows = db.fetch_all(
        """
        SELECT id, source, satellite, acquired_at, confidence, fire_radiative_power,
               day_night, ST_X(geom) AS longitude, ST_Y(geom) AS latitude
        FROM fire_detections
        WHERE acquired_at >= now() - make_interval(hours => %(hours)s)
        ORDER BY acquired_at DESC
        """,
        {"hours": hours},
    )
    return {"type": "FeatureCollection", "features": [
        {
            "type": "Feature",
            "id": str(row["id"]),
            "geometry": {"type": "Point", "coordinates": [row.pop("longitude"), row.pop("latitude")]},
            "properties": row,
        }
        for row in rows
    ]}


@router.get("/quality/latest")
def get_latest_quality():
    return db.fetch_all(
        """
        SELECT DISTINCT ON (component) *
        FROM quality_reports
        ORDER BY component, generated_at DESC
        """
    )


@router.post("/admin/discovery/har")
def discover_har_endpoint(
    payload: HarDiscoveryRequest,
    user: User = Depends(admin_dependency),
):
    settings = get_risico_settings()
    terms = tuple(payload.search_terms or settings.dewetra_layer_search_terms)
    with tempfile.TemporaryDirectory(prefix="risico-har-") as directory:
        path = Path(directory) / "authorized.har"
        path.write_text(json.dumps(payload.har), encoding="utf-8")
        report = analyze_har(path, terms)
    report["requested_by"] = user.username
    return report


@router.post("/admin/ingestion/run")
def start_ingestion(
    payload: IngestionRunRequest,
    user: User = Depends(admin_dependency),
):
    allowed = {"ingest_ecmwf", "ingest_gfs", "ingest_gefs"}
    if payload.job_name not in allowed:
        raise HTTPException(status_code=400, detail=f"Allowed jobs: {', '.join(sorted(allowed))}")
    result = run_public_ingestion.delay(payload.job_name, payload.run_key)
    return {
        "job_id": result.id,
        "job_name": payload.job_name,
        "run_key": payload.run_key,
        "requested_by": user.username,
    }
