import json
import re
from pathlib import Path
from typing import Any

from app import db


REGISTRY_PATH = Path(__file__).resolve().parents[1] / "scripts" / "door_sources.json"
DATA_STACK_PATH = Path(__file__).resolve().parents[1] / "scripts" / "dewetra_data_stack.json"


SOURCE_DEFAULTS: dict[str, dict[str, Any]] = {
    "CHIRPS Daily Precipitation": {
        "product_key": "chirps",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "daily, with publication lag",
        "retention_policy": "keep source archive and latest cataloged assets",
        "processing_chain": ["door_chirps_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "GFS Forecast Precipitation": {
        "product_key": "gfs",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "every 6 h",
        "retention_policy": "rolling forecast archive",
        "processing_chain": ["door_gfs_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "GEFS Forecast Precipitation": {
        "product_key": "gefs",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "every 6 h",
        "retention_policy": "rolling ensemble forecast archive",
        "processing_chain": ["door_gefs_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "ERA5 Reanalysis Precipitation": {
        "product_key": "era5",
        "hazard_family": "reanalysis",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "hourly, with reanalysis lag",
        "retention_policy": "keep reanalysis slices",
        "processing_chain": ["door_era5_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "IMERG Half-Hourly Precipitation": {
        "product_key": "imerg",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "30 min, near real-time",
        "retention_policy": "rolling recent archive",
        "processing_chain": ["door_imerg_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "GSMaP Precipitation": {
        "product_key": "gsmap",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "hourly, near real-time",
        "retention_policy": "rolling recent archive",
        "processing_chain": ["door_gsmap_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "PERSIANN PDIRNow Hourly Precipitation": {
        "product_key": "persiann",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "hourly, near real-time",
        "retention_policy": "rolling recent archive",
        "processing_chain": ["door_persiann_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "SCaMPR Precipitation": {
        "product_key": "scampr",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "hourly",
        "retention_policy": "rolling recent archive",
        "processing_chain": ["door_scampr_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "ECMWF Open Forecast": {
        "product_key": "ecmwf-open",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "every 6 h",
        "retention_policy": "rolling forecast archive",
        "processing_chain": ["door_ecmwf_open_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "GDPS Forecast": {
        "product_key": "gdps",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "every 12 h",
        "retention_policy": "rolling forecast archive",
        "processing_chain": ["door_gdps_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "ICON Forecast": {
        "product_key": "icon",
        "hazard_family": "precipitation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "every 6 h",
        "retention_policy": "rolling forecast archive",
        "processing_chain": ["door_icon_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "HSAF Products": {
        "product_key": "hsaf",
        "hazard_family": "hydrometeorology",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "product dependent",
        "retention_policy": "product dependent",
        "processing_chain": ["H SAF access", "product-specific ingestion", "COG conversion", "dashboard"],
    },
    "MODIS Snow": {
        "product_key": "modis-snow",
        "hazard_family": "snow",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "daily, with upstream lag",
        "retention_policy": "rolling recent archive",
        "processing_chain": ["door_modis_refresher", "COG conversion", "product portrayal", "dashboard"],
    },
    "VIIRS FAPAR": {
        "product_key": "viirs-fapar",
        "hazard_family": "vegetation",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "8-day composite",
        "retention_policy": "keep composite archive",
        "processing_chain": ["door_viirs_refresher", "COG conversion", "product portrayal", "dashboard"],
    },
    "ACMAD CDI": {
        "product_key": "acmad-cdi",
        "hazard_family": "drought",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "10-day product",
        "retention_policy": "keep dekadal archive",
        "processing_chain": ["door_acmad_refresher", "COG conversion", "product portrayal", "dashboard"],
    },
    "SMAP Rootzone Soil Moisture": {
        "product_key": "smap-rootzone",
        "hazard_family": "soil-moisture",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "3-hourly, with latency",
        "retention_policy": "rolling recent archive",
        "processing_chain": ["door_smap_refresher", "COG conversion", "TiTiler", "dashboard"],
    },
    "Google Flood Status": {
        "product_key": "google-flood",
        "hazard_family": "flood",
        "pipeline_type": "raw",
        "generation_mode": "scheduled",
        "update_cadence": "near real-time",
        "retention_policy": "rolling recent vector archive",
        "processing_chain": ["google_flood_refresher", "GeoJSON/vector tables", "dashboard"],
        "alert_thresholds": ["no flooding", "above normal", "warning", "danger", "extreme"],
    },
    "RISICO LIBANO": {
        "product_key": "risico-libano",
        "hazard_family": "fire",
        "pipeline_type": "authoritative-upstream",
        "generation_mode": "scheduled-ingestion",
        "update_cadence": "daily synchronization after CIMA publication",
        "retention_policy": "versioned authoritative forecast archive",
        "processing_chain": [
            "CIMA DDS WCS",
            "numeric IPPF coverage",
            "NoData normalization",
            "COG conversion",
            "dashboard",
        ],
    },
    "RISICO LIBANO AGGR": {
        "product_key": "risico-libano-aggr",
        "hazard_family": "fire",
        "pipeline_type": "authoritative-upstream",
        "generation_mode": "scheduled-ingestion",
        "update_cadence": "daily synchronization after CIMA publication",
        "retention_policy": "versioned authoritative aggregate archive",
        "processing_chain": [
            "CIMA DDS WFS",
            "provider GEN-PERC75-V features",
            "lossless categorical rasterization",
            "nearest-neighbour COG",
            "dashboard",
        ],
    },
    "RISICOLEBANON": {
        "product_key": "risicolebanon",
        "hazard_family": "fire",
        "pipeline_type": "local-model",
        "generation_mode": "scheduled-after-weather",
        "update_cadence": "every 6 h after local forecast availability",
        "retention_policy": "versioned local forecast archive",
        "quality_status": "yellow",
        "scientific_equivalence": "requires_external_validation",
        "processing_chain": [
            "ECMWF Open forcing",
            "Lebanon fuel and terrain inputs",
            "pinned open-source RISICO-2023 engine",
            "native V Rate of Spread output",
            "COG conversion",
            "dashboard",
        ],
    },
    "RISICOLEBANON CIMA Reference Fireline Intensity": {
        "product_key": "risicolebanon-cima-reference",
        "hazard_family": "fire",
        "pipeline_type": "validation-reference",
        "generation_mode": "scheduled-ingestion",
        "update_cadence": "daily synchronization after CIMA publication",
        "retention_policy": "versioned external validation archive",
        "processing_chain": [
            "CIMA DDS WCS",
            "numeric RISICOLEBANON I coverage",
            "NoData normalization",
            "COG conversion",
        ],
    },
    "RISICOLEBANON Local PPF Reconstruction": {
        "product_key": "risicolebanon-local-ppf",
        "hazard_family": "fire",
        "pipeline_type": "experimental-local-model",
        "generation_mode": "scheduled-after-weather",
        "update_cadence": "every 6 h after local forecast availability",
        "retention_policy": "versioned experimental forecast archive",
        "quality_status": "red",
        "scientific_equivalence": "proxy_not_cima_equivalent",
        "processing_chain": [
            "ECMWF Open forcing",
            "local RISICO-2023",
            "neutral seasonal PPF (1.0)",
            "IPPF",
            "COG conversion",
        ],
    },
    "RISICOLEBANON_AGGR": {
        "product_key": "risicolebanon-aggr",
        "hazard_family": "fire",
        "pipeline_type": "local-model-derived",
        "generation_mode": "scheduled-after-local-model",
        "update_cadence": "after every local RISICOLEBANON forecast execution",
        "retention_policy": "versioned local zonal forecast archive",
        "quality_status": "yellow",
        "scientific_equivalence": "requires_external_validation",
        "processing_chain": [
            "local RISICOLEBANON Rate of Spread (V)",
            "versioned Lebanon administrative boundaries",
            "spatial mean/P50/P75/P90 zonal statistics",
            "nearest-neighbour COG rasterization",
            "dashboard",
        ],
    },
    "RISICO Local Dead Fine Fuel Moisture": {
        "product_key": "risico-local-dffm",
        "hazard_family": "fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled",
        "update_cadence": "every 6 h after ECMWF Open availability",
        "retention_policy": "rolling local research forecast archive",
        "processing_chain": ["ECMWF Open", "RISICO v2025", "COG conversion", "dashboard"],
    },
    "RISICO Local Potential Rate of Spread": {
        "product_key": "risico-local-spread",
        "hazard_family": "fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled",
        "update_cadence": "every 6 h after ECMWF Open availability",
        "retention_policy": "rolling local research forecast archive",
        "processing_chain": ["ECMWF Open", "RISICO v2025", "COG conversion", "dashboard"],
    },
    "RISICO Local Potential Fireline Intensity": {
        "product_key": "risico-local-intensity",
        "hazard_family": "fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled",
        "update_cadence": "every 6 h after ECMWF Open availability",
        "retention_policy": "rolling local research forecast archive",
        "processing_chain": ["ECMWF Open", "RISICO v2025", "COG conversion", "dashboard"],
    },
    "RISICO Local Wind-Topography Effect": {
        "product_key": "risico-local-wind-topography",
        "hazard_family": "fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled",
        "update_cadence": "every 6 h after ECMWF Open availability",
        "retention_policy": "rolling local research forecast archive",
        "processing_chain": ["ECMWF Open", "RISICO v2025", "COG conversion", "dashboard"],
    },
    "RISICO Local Meteorological Fire Danger": {
        "product_key": "risico-local-meteo",
        "hazard_family": "fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled",
        "update_cadence": "every 6 h after ECMWF Open availability",
        "retention_policy": "rolling local research forecast archive",
        "processing_chain": ["ECMWF Open", "RISICO v2025", "COG conversion", "dashboard"],
    },
    "RISICO Lebanon Daily Persistent DFMC": {
        "product_key": "risico-daily-persistent-dfmc",
        "hazard_family": "fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-after-model",
        "update_cadence": "daily persistence, refreshed every 6 h",
        "retention_policy": "rolling local research forecast archive",
        "processing_chain": ["RISICO v2025 DFMC", "lower 25th-percentile tail mean", "COG", "dashboard"],
    },
    "RISICO Lebanon Daily Persistent ROS": {
        "product_key": "risico-daily-persistent-ros",
        "hazard_family": "fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-after-model",
        "update_cadence": "daily persistence, refreshed every 6 h",
        "retention_policy": "rolling local research forecast archive",
        "processing_chain": ["RISICO v2025 ROS", "upper 75th-percentile tail mean", "COG", "dashboard"],
    },
    "RISICO Lebanon Daily Persistent FLI": {
        "product_key": "risico-daily-persistent-fli",
        "hazard_family": "fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-after-model",
        "update_cadence": "daily persistence, refreshed every 6 h",
        "retention_policy": "rolling local research forecast archive",
        "processing_chain": ["RISICO v2025 FLI", "upper 75th-percentile tail mean", "COG", "dashboard"],
    },
    "RISICO Lebanon Daily Persistent Wind-Topography Effect": {
        "product_key": "risico-daily-persistent-wind-topography",
        "hazard_family": "fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-after-model",
        "update_cadence": "daily persistence, refreshed every 6 h",
        "retention_policy": "rolling local research forecast archive",
        "processing_chain": ["RISICO v2025 W", "upper 75th-percentile tail mean", "COG", "dashboard"],
    },
    "CNRS Lebanon Fire Danger": {
        "product_key": "cnrs-fire-danger",
        "hazard_family": "fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled",
        "update_cadence": "3-hourly forecast, refreshed every 6 h",
        "retention_policy": "rolling CNRS research forecast archive",
        "processing_chain": ["ECMWF Open", "RISICO-2023", "CNRS research calibration", "COG", "dashboard"],
        "alert_thresholds": ["low", "moderate", "high", "very high", "extreme"],
    },
    "CNRS Lebanon Operational Fire Danger Class": {
        "product_key": "cnrs-fire-class",
        "hazard_family": "fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled",
        "update_cadence": "3-hourly forecast, refreshed every 6 h",
        "retention_policy": "rolling CNRS research forecast archive",
        "processing_chain": ["CNRS fire danger", "five-class interpretation", "COG", "dashboard"],
        "alert_thresholds": ["1 low", "2 moderate", "3 high", "4 very high", "5 extreme"],
    },
    "CNRS Lebanon Governorate Fire Danger": {
        "product_key": "cnrs-fire-governorate",
        "hazard_family": "fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-after-model",
        "update_cadence": "3-hourly forecast, refreshed every 6 h",
        "retention_policy": "rolling governorate aggregate archive",
        "processing_chain": ["CNRS fire danger", "geoBoundaries ADM1", "P90 aggregation", "COG", "dashboard"],
    },
    "CNRS Lebanon Daily Maximum Fire Danger": {
        "product_key": "cnrs-fire-daily-max",
        "hazard_family": "fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-after-model",
        "update_cadence": "daily local-time slices, refreshed every 6 h",
        "retention_policy": "rolling daily maximum archive",
        "processing_chain": ["CNRS hourly fire danger", "Asia/Beirut daily maximum", "COG", "dashboard"],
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
        "depends_on": ["chirps", "gfs", "gefs", "era5", "smap-rootzone"],
        "processing_chain": ["Celery analytics.raster_math", "derived COG writer", "TiTiler", "dashboard"],
    },
    {
        "product_key": "basin-average-rainfall",
        "name": "Basin-Average Rainfall",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "basin_precip",
        "hazard_family": "flood",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-after-ingest",
        "update_cadence": "every new precipitation observation",
        "depends_on": ["precip-cumulative", "hydrological-terrain-baseline"],
        "implementation_status": "planned",
    },
    {
        "product_key": "rainfall-return-period",
        "name": "Rainfall Return Period",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "return_period",
        "hazard_family": "flood-landslide",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-and-on-demand",
        "update_cadence": "thresholds annually; evaluated per observation",
        "depends_on": ["chirps", "imerg-final", "local-gauge-network"],
        "implementation_status": "planned",
    },
    {
        "product_key": "precip-product-disagreement",
        "name": "Precipitation Product Disagreement",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "precip_disagreement",
        "hazard_family": "data-quality",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-after-ingest",
        "update_cadence": "hourly",
        "depends_on": ["imerg", "hsaf-products", "gsmap", "local-gauge-network"],
        "implementation_status": "planned",
    },
    {
        "product_key": "soil-saturation-index",
        "name": "Soil Saturation Index",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "soil_saturation_percentile",
        "hazard_family": "flood-landslide-drought",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-after-ingest",
        "update_cadence": "3-hourly / daily",
        "depends_on": ["smap-rootzone", "era5-land", "h26"],
        "implementation_status": "planned",
    },
    {
        "product_key": "forecast-rainfall-probability",
        "name": "Forecast Rainfall Probability",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "precip_exceedance_probability",
        "hazard_family": "flood",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-per-forecast-cycle",
        "update_cadence": "every ensemble forecast cycle",
        "depends_on": ["ecmwf-ens", "gefs"],
        "implementation_status": "planned",
    },
    {
        "product_key": "forecast-confidence",
        "name": "Forecast Confidence",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "forecast_confidence",
        "hazard_family": "multi-hazard",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-per-forecast-cycle",
        "update_cadence": "every forecast cycle",
        "depends_on": ["ecmwf-ens", "gefs", "ecmwf-open", "gfs"],
        "implementation_status": "planned",
    },
    {
        "product_key": "spi",
        "name": "Standardized Precipitation Index",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "spi",
        "hazard_family": "drought",
        "pipeline_type": "derived",
        "generation_mode": "scheduled",
        "update_cadence": "daily / monthly",
        "depends_on": ["chirps"],
        "implementation_status": "planned",
    },
    {
        "product_key": "spei",
        "name": "Standardized Precipitation Evapotranspiration Index",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "spei",
        "hazard_family": "drought",
        "pipeline_type": "derived",
        "generation_mode": "scheduled",
        "update_cadence": "monthly",
        "depends_on": ["chirps", "era5-land"],
        "implementation_status": "planned",
    },
    {
        "product_key": "vegetation-condition-index",
        "name": "Vegetation Condition Index",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "vci",
        "hazard_family": "drought-agriculture-fire",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-after-ingest",
        "update_cadence": "8-16 days",
        "depends_on": ["mod13", "vnp15a2h"],
        "implementation_status": "planned",
    },
    {
        "product_key": "fire-weather-index",
        "name": "Fire Weather Index",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "fwi",
        "hazard_family": "wildfire",
        "pipeline_type": "derived",
        "generation_mode": "stateful-scheduled",
        "update_cadence": "hourly / daily",
        "depends_on": ["ecmwf-open", "gfs", "smap-rootzone"],
        "implementation_status": "planned",
    },
    {
        "product_key": "active-fire-incident-score",
        "name": "Active Fire Incident Score",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "fire_incident_score",
        "hazard_family": "wildfire",
        "pipeline_type": "derived",
        "generation_mode": "event-driven",
        "update_cadence": "each satellite update",
        "depends_on": ["viirs-375-m", "mod14-myd14", "exposure-baseline"],
        "implementation_status": "planned",
    },
    {
        "product_key": "snow-cover-fraction",
        "name": "Snow-Cover Fraction",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "snow_cover_fraction",
        "hazard_family": "snow-water-resources",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-after-ingest",
        "update_cadence": "daily",
        "depends_on": ["modis-snow", "hydrological-terrain-baseline"],
        "implementation_status": "planned",
    },
    {
        "product_key": "snowmelt-risk",
        "name": "Snowmelt Risk",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "snowmelt_risk",
        "hazard_family": "snowmelt-flood",
        "pipeline_type": "derived",
        "generation_mode": "scheduled-per-forecast-cycle",
        "update_cadence": "every forecast cycle",
        "depends_on": ["snow-cover-fraction", "h13", "ecmwf-open", "gfs", "soil-saturation-index"],
        "implementation_status": "planned",
    },
    {
        "product_key": "exposure-summary",
        "name": "Exposure Summary",
        "provider": "Inhouse derived",
        "category": "derived",
        "variable_key": "exposure_summary",
        "hazard_family": "multi-hazard",
        "pipeline_type": "derived",
        "generation_mode": "event-driven",
        "update_cadence": "every hazard-footprint update",
        "depends_on": ["exposure-baseline"],
        "implementation_status": "planned",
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
                "run zonal analytics and raster math",
                "publish derived products without polluting raw source storage",
            ],
            "current_components": [
                "catalog cumulative endpoint",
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
                "apply the authoritative portrayal and legend defined for each product",
                "support accumulation and analytics workflows",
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
    sources: dict[str, dict[str, Any]] = {}
    if REGISTRY_PATH.exists():
        for source in json.loads(REGISTRY_PATH.read_text(encoding="utf-8")):
            sources[source["name"]] = source
    if DATA_STACK_PATH.exists():
        for source in json.loads(DATA_STACK_PATH.read_text(encoding="utf-8")):
            # The workbook catalogue is authoritative; keep implementation notes
            # from the legacy DOOR list when both describe the same product.
            sources[source["name"]] = {**sources.get(source["name"], {}), **source}
    return list(sources.values())


def _product_key(source: dict[str, Any], defaults: dict[str, Any]) -> str:
    if source.get("product_key"):
        return source["product_key"]
    if defaults.get("product_key"):
        return defaults["product_key"]
    value = source.get("product_code") or source["name"]
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _pipeline_status(source: dict[str, Any], dataset_state: dict[str, Any] | None) -> str:
    if dataset_state and int(dataset_state["asset_count"]) > 0:
        return "operational"
    if dataset_state:
        return "waiting_for_data"
    if source.get("pipeline_service"):
        return "pipeline_not_registered"
    if source.get("access"):
        return "access_required"
    return "planned"


def _portrayal(product: dict[str, Any]) -> dict[str, str]:
    """Map each product to the server-owned portrayal model used by DEWETRA."""
    name = str(product.get("name", "")).lower()
    category = str(product.get("category", "")).lower()
    hazard = str(product.get("hazard_family", "")).lower()
    data_type = str(product.get("data_type", "raster")).lower()

    if data_type == "vector":
        if any(token in name for token in ("gauge", "station", "sensor")):
            return {
                "layer_type": "SENSOR",
                "legend_type": "SENSOR",
                "style_source": "product-definition",
                "interpolation": "nearest",
            }
        return {
            "layer_type": "ADVANCED",
            "legend_type": "ADVANCED",
            "style_source": "product-definition",
            "interpolation": "nearest",
        }

    if category == "static":
        return {
            "layer_type": "STATIC",
            "legend_type": "FROMGEOSERVER",
            "style_source": "product-definition",
            "interpolation": "nearest",
        }

    if "precip" in name or "rain" in name or "precipitation" in hazard:
        return {
            "layer_type": "RAINFALL_FIELD",
            "legend_type": "FROMGEOSERVER",
            "style_source": "product-definition",
            "interpolation": "bilinear",
        }

    categorical = any(
        token in name
        for token in (
            "snow",
            "land cover",
            "drought index",
            "cdi",
            "risk",
            "warning",
            "alert",
            " class",
            "fireline intensity",
            "ippf",
            "risico",
        )
    )
    return {
        "layer_type": "DYNAMIC",
        "legend_type": "DYNAMIC_LEGEND" if categorical else "DYNAMIC_PALETTE",
        "style_source": "product-definition",
        "interpolation": "nearest" if categorical else "bilinear",
    }


def _dataset_status_index() -> dict[str, dict[str, Any]]:
    rows = db.fetch_all(
        """
        SELECT d.id, d.name, d.provider, d.category, d.data_type, d.min_time, d.max_time, d.updated_at,
               COUNT(a.id) AS asset_count
        FROM datasets d
        LEFT JOIN dataset_assets a ON a.dataset_id = d.id
        GROUP BY d.id, d.name, d.provider, d.category, d.data_type, d.min_time, d.max_time, d.updated_at
        """
    )
    return {row["name"]: row for row in rows}


def list_product_definitions() -> list[dict[str, Any]]:
    status_index = _dataset_status_index()
    products: list[dict[str, Any]] = []
    registered_names: set[str] = set()

    for source in _load_source_registry():
        registered_names.add(source["name"])
        defaults = SOURCE_DEFAULTS.get(source["name"], {})
        dataset_state = status_index.get(source["name"])
        pipeline_status = _pipeline_status(source, dataset_state)
        item = {
            **source,
            **defaults,
            "product_key": _product_key(source, defaults),
            "pipeline_type": defaults.get("pipeline_type", "raw"),
            "generation_mode": defaults.get("generation_mode", "scheduled"),
            "update_cadence": defaults.get(
                "update_cadence", source.get("temporal_resolution", "product dependent")
            ),
            "pipeline_status": pipeline_status,
            "available": pipeline_status == "operational",
            "registered": bool(dataset_state),
            "dataset_id": dataset_state["id"] if dataset_state else None,
            "data_type": dataset_state["data_type"] if dataset_state else source.get("data_type", "raster"),
            "latest_time": dataset_state["max_time"] if dataset_state else None,
            "asset_count": int(dataset_state["asset_count"]) if dataset_state else 0,
        }
        item["portrayal"] = _portrayal(item)
        products.append(item)

    for name, defaults in SOURCE_DEFAULTS.items():
        dataset_state = status_index.get(name)
        if name in registered_names or not dataset_state:
            continue
        item = {
            "name": name,
            "provider": dataset_state["provider"],
            "category": dataset_state["category"],
            **defaults,
            "product_key": defaults["product_key"],
            "pipeline_status": "operational",
            "available": int(dataset_state["asset_count"]) > 0,
            "registered": True,
            "dataset_id": dataset_state["id"],
            "data_type": dataset_state["data_type"],
            "latest_time": dataset_state["max_time"],
            "asset_count": int(dataset_state["asset_count"]),
        }
        item["portrayal"] = _portrayal(item)
        products.append(item)

    for product in DERIVED_PRODUCTS:
        item = {
            **product,
            "pipeline_status": (
                "planned" if product.get("implementation_status") == "planned" else "available_on_demand"
            ),
            "available": product.get("implementation_status") != "planned",
        }
        item["portrayal"] = _portrayal(item)
        products.append(item)
    return sorted(products, key=lambda item: (item.get("pipeline_type") != "raw", item["name"]))


def get_stack_summary() -> dict[str, Any]:
    products = list_product_definitions()
    raw_products = [item for item in products if item.get("pipeline_type") == "raw"]
    return {
        "catalog_products": len(raw_products),
        "v1_products": sum(bool(item.get("v1")) for item in raw_products),
        "operational_products": sum(item.get("pipeline_status") == "operational" for item in raw_products),
        "waiting_for_data": sum(item.get("pipeline_status") == "waiting_for_data" for item in raw_products),
        "access_required": sum(item.get("pipeline_status") == "access_required" for item in raw_products),
        "planned_products": sum(
            item.get("pipeline_status") in {"planned", "pipeline_not_registered"} for item in raw_products
        ),
        "derived_products": sum(item.get("pipeline_type") == "derived" for item in products),
        "source": "Lebanon_DEWETRA_Data_Stack.xlsx",
    }


def get_product_definition(product_key: str) -> dict[str, Any] | None:
    for product in list_product_definitions():
        if product.get("product_key") == product_key:
            return product
    return None
