import json
from pathlib import Path
from typing import Any

from app import db


REGISTRY_PATH = Path(__file__).resolve().parents[1] / "scripts" / "door_sources.json"


SOURCE_DEFAULTS: dict[str, dict[str, Any]] = {
    "CHIRPS Daily Precipitation": {
        "product_key": "chirps",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "daily, with publication lag",
        "retention_policy": "keep source archive and latest cataloged assets",
        "default_render_mode": "surface",
        "processing_chain": ["door_chirps_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "GFS Forecast Precipitation": {
        "product_key": "gfs",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "every 6 h",
        "retention_policy": "rolling forecast archive",
        "default_render_mode": "surface",
        "processing_chain": ["door_gfs_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "GEFS Forecast Precipitation": {
        "product_key": "gefs",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "every 6 h",
        "retention_policy": "rolling ensemble forecast archive",
        "default_render_mode": "surface",
        "processing_chain": ["door_gefs_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "ERA5 Reanalysis Precipitation": {
        "product_key": "era5",
        "hazard_family": "reanalysis",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "hourly, with reanalysis lag",
        "retention_policy": "keep reanalysis slices",
        "default_render_mode": "surface",
        "processing_chain": ["door_era5_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "IMERG Half-Hourly Precipitation": {
        "product_key": "imerg",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "30 min, near real-time",
        "retention_policy": "rolling recent archive",
        "default_render_mode": "surface",
        "processing_chain": ["door_imerg_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "GSMaP Precipitation": {
        "product_key": "gsmap",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "hourly, near real-time",
        "retention_policy": "rolling recent archive",
        "default_render_mode": "surface",
        "processing_chain": ["door_gsmap_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "PERSIANN PDIRNow Hourly Precipitation": {
        "product_key": "persiann",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "hourly, near real-time",
        "retention_policy": "rolling recent archive",
        "default_render_mode": "surface",
        "processing_chain": ["door_persiann_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "SCaMPR Precipitation": {
        "product_key": "scampr",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "hourly",
        "retention_policy": "rolling recent archive",
        "default_render_mode": "surface",
        "processing_chain": ["door_scampr_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "ECMWF Open Forecast": {
        "product_key": "ecmwf-open",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "every 6 h",
        "retention_policy": "rolling forecast archive",
        "default_render_mode": "surface",
        "processing_chain": ["door_ecmwf_open_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "GDPS Forecast": {
        "product_key": "gdps",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "every 12 h",
        "retention_policy": "rolling forecast archive",
        "default_render_mode": "surface",
        "processing_chain": ["door_gdps_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "ICON Forecast": {
        "product_key": "icon",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "every 6 h",
        "retention_policy": "rolling forecast archive",
        "default_render_mode": "surface",
        "processing_chain": ["door_icon_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "HSAF Products": {
        "product_key": "hsaf",
        "hazard_family": "hydrometeorology",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "product dependent",
        "retention_policy": "product dependent",
        "default_render_mode": "native",
        "processing_chain": ["door_hsaf_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "MODIS Snow": {
        "product_key": "modis-snow",
        "hazard_family": "snow",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "daily, with upstream lag",
        "retention_policy": "rolling recent archive",
        "default_render_mode": "zones",
        "processing_chain": ["door_modis_refresher", "COG conversion", "zones/contours", "dashboard"],
    },
    "VIIRS FAPAR": {
        "product_key": "viirs-fapar",
        "hazard_family": "vegetation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "8-day composite",
        "retention_policy": "keep composite archive",
        "default_render_mode": "zones",
        "processing_chain": ["door_viirs_refresher", "COG conversion", "zones/contours", "dashboard"],
    },
    "ACMAD CDI": {
        "product_key": "acmad-cdi",
        "hazard_family": "drought",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "10-day product",
        "retention_policy": "keep dekadal archive",
        "default_render_mode": "zones",
        "processing_chain": ["door_acmad_refresher", "COG conversion", "zones/contours", "dashboard"],
    },
    "SMAP Rootzone Soil Moisture": {
        "product_key": "smap-rootzone",
        "hazard_family": "soil-moisture",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "3-hourly, with latency",
        "retention_policy": "rolling recent archive",
        "default_render_mode": "surface",
        "processing_chain": ["door_smap_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "Google Flood Status": {
        "product_key": "google-flood",
        "hazard_family": "flood",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "near real-time",
        "retention_policy": "rolling recent vector archive",
        "default_render_mode": "vector",
        "processing_chain": ["google_flood_refresher", "GeoJSON/vector tables", "dashboard"],
        "alert_thresholds": ["no flooding", "above normal", "warning", "danger", "extreme"],
    },
}


DERIVED_PRODUCTS: list[dict[str, Any]] = [
    {
        "product_key": "precip-cumulative",
        "name": "Precipitation Cumulative Windows",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "precip",
        "hazard_family": "precipitation",
        "pipeline_type": "derived",
        "generation_mode": "on-demand",
        "update_cadence": "computed per user request",
        "retention_policy": "derived COG cache under /data/derived/cumulative",
        "default_render_mode": "surface",
        "depends_on": [
            "chirps",
            "imerg",
            "gsmap",
            "persiann",
            "scampr",
            "gfs",
            "gefs",
            "ecmwf-open",
            "gdps",
            "icon",
            "era5",
        ],
        "processing_chain": ["catalog cumulative endpoint", "derived COG writer", "TiTiler", "dashboard"],
    },
    {
        "product_key": "classified-zones",
        "name": "Classified Zones Overlay",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "classified",
        "hazard_family": "multi-hazard",
        "pipeline_type": "derived",
        "generation_mode": "on-demand",
        "update_cadence": "computed per user request",
        "retention_policy": "response-only GeoJSON",
        "default_render_mode": "zones",
        "depends_on": ["modis-snow", "viirs-fapar", "acmad-cdi", "precip-cumulative"],
        "processing_chain": ["catalog zones endpoint", "class breaks", "GeoJSON polygons", "dashboard"],
    },
    {
        "product_key": "filled-contours",
        "name": "Filled Contour Overlay",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "classified",
        "hazard_family": "multi-hazard",
        "pipeline_type": "derived",
        "generation_mode": "on-demand",
        "update_cadence": "computed per user request",
        "retention_policy": "response-only GeoJSON",
        "default_render_mode": "contour",
        "depends_on": ["classified-zones"],
        "processing_chain": ["catalog zones endpoint", "contour smoothing", "halo generation", "dashboard"],
    },
    {
        "product_key": "zonal-stats",
        "name": "Zonal Statistics",
        "provider": "Inhouse analytics",
        "category": "derived",
        "variable_key": "stats",
        "hazard_family": "analytics",
        "pipeline_type": "derived",
        "generation_mode": "on-demand",
        "update_cadence": "computed per user request",
        "retention_policy": "analytics cache with TTL",
        "default_render_mode": "timeseries",
        "depends_on": ["precip-cumulative", "chirps", "gfs", "gefs", "era5", "smap-rootzone"],
        "processing_chain": ["Celery analytics.zonal", "redis/db cache", "dashboard"],
    },
    {
        "product_key": "point-timeseries",
        "name": "Point Time Series",
        "provider": "Inhouse analytics",
        "category": "derived",
        "variable_key": "stats",
        "hazard_family": "analytics",
        "pipeline_type": "derived",
        "generation_mode": "on-demand",
        "update_cadence": "computed per user request",
        "retention_policy": "analytics cache with TTL",
        "default_render_mode": "timeseries",
        "depends_on": ["precip-cumulative", "chirps", "gfs", "gefs", "era5", "smap-rootzone"],
        "processing_chain": ["Celery analytics.point_timeseries", "redis/db cache", "dashboard"],
    },
    {
        "product_key": "raster-math",
        "name": "Raster Math Products",
        "provider": "Inhouse analytics",
        "category": "derived",
        "variable_key": "derived",
        "hazard_family": "analytics",
        "pipeline_type": "derived",
        "generation_mode": "on-demand",
        "update_cadence": "computed per user request",
        "retention_policy": "derived COG archive under /data/derived",
        "default_render_mode": "surface",
        "depends_on": ["chirps", "gfs", "gefs", "era5", "smap-rootzone"],
        "processing_chain": ["Celery analytics.raster_math", "derived COG writer", "TiTiler", "dashboard"],
    },
]


ARCHITECTURE_BLUEPRINT = {
    "layers": [
        {
            "name": "Ingestion Workers",
            "responsibilities": [
                "poll source systems on source-specific cadence",
                "download or stream raw products into local/object storage",
                "register catalog assets and publish updates",
            ],
            "current_components": [
                "door_*_refresher services",
                "google_flood_refresher",
                "backend/scripts/run_refresh.py",
            ],
        },
        {
            "name": "Processing and Derived Products",
            "responsibilities": [
                "build cumulative rasters",
                "generate zones and contours",
                "run zonal analytics and raster math",
                "publish derived products without polluting raw source storage",
            ],
            "current_components": [
                "catalog cumulative endpoint",
                "catalog zones/contour endpoint",
                "Celery analytics tasks",
            ],
        },
        {
            "name": "Catalog and Metadata API",
            "responsibilities": [
                "track datasets, variables, assets, product definitions, and time bounds",
                "expose operational readiness and latest availability",
            ],
            "current_components": ["FastAPI catalog router", "PostGIS metadata tables"],
        },
        {
            "name": "Map Serving",
            "responsibilities": [
                "serve raster products from COGs",
                "serve vector products from GeoJSON/vector tables",
                "keep render layer independent from ingestion cadence",
            ],
            "current_components": ["TiTiler", "pg_tileserv", "nginx reverse proxy"],
        },
        {
            "name": "Operational Client",
            "responsibilities": [
                "display multi-hazard layers",
                "switch between raw and derived render modes",
                "support accumulation, contours, zones, and analytics workflows",
            ],
            "current_components": ["Next.js dashboard", "MapLibre client", "WebSocket update channel"],
        },
    ],
    "design_principles": [
        "keep raw source products separate from derived operational products",
        "treat static reference layers independently from dynamic hazard layers",
        "compute heavy analytical layers on demand when retention cost is high",
        "let ingestion, processing, serving, and client scale independently",
    ],
}


def _load_source_registry() -> list[dict[str, Any]]:
    if not REGISTRY_PATH.exists():
        return []
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))


def _dataset_status_index() -> dict[str, dict[str, Any]]:
    rows = db.fetch_all(
        """
        SELECT d.id, d.name, d.category, d.data_type, d.min_time, d.max_time, d.updated_at,
               COUNT(a.id) AS asset_count
        FROM datasets d
        LEFT JOIN dataset_assets a ON a.dataset_id = d.id
        GROUP BY d.id, d.name, d.category, d.data_type, d.min_time, d.max_time, d.updated_at
        """
    )
    return {row["name"]: row for row in rows}


def list_product_definitions() -> list[dict[str, Any]]:
    status_index = _dataset_status_index()
    products: list[dict[str, Any]] = []

    for source in _load_source_registry():
        defaults = SOURCE_DEFAULTS.get(source["name"], {})
        dataset_state = status_index.get(source["name"])
        products.append(
            {
                **source,
                **defaults,
                "registered": bool(dataset_state),
                "dataset_id": dataset_state["id"] if dataset_state else None,
                "data_type": dataset_state["data_type"] if dataset_state else source.get("data_type", "raster"),
                "latest_time": dataset_state["max_time"] if dataset_state else None,
                "asset_count": int(dataset_state["asset_count"]) if dataset_state else 0,
            }
        )

    products.extend(DERIVED_PRODUCTS)
    return sorted(products, key=lambda item: (item.get("pipeline_type") != "raw", item["name"]))


def get_product_definition(product_key: str) -> dict[str, Any] | None:
    for product in list_product_definitions():
        if product.get("product_key") == product_key:
            return product
    return None
