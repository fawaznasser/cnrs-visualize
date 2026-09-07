import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.risico.errors import ErrorCategory, PipelineError


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError as exc:
        raise PipelineError(ErrorCategory.CONFIGURATION_ERROR, f"{name} must be an integer") from exc


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError as exc:
        raise PipelineError(ErrorCategory.CONFIGURATION_ERROR, f"{name} must be numeric") from exc


def _csv(name: str, default: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in os.getenv(name, default).split(",") if item.strip())


def _choice(name: str, default: str, allowed: set[str]) -> str:
    value = os.getenv(name, default).strip().lower()
    if value not in allowed:
        options = ", ".join(sorted(allowed))
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            f"{name} must be one of: {options}",
        )
    return value


def _bbox() -> tuple[float, float, float, float]:
    values = _csv("LEBANON_BBOX", "34.5,32.8,37.0,35.2")
    if len(values) != 4:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "LEBANON_BBOX must contain west,south,east,north",
        )
    west, south, east, north = (float(value) for value in values)
    if west >= east or south >= north:
        raise PipelineError(ErrorCategory.CONFIGURATION_ERROR, "LEBANON_BBOX is invalid")
    return west, south, east, north


@dataclass(frozen=True)
class RisicoSettings:
    app_env: str
    data_root: Path
    lebanon_bbox: tuple[float, float, float, float]
    processing_crs: str
    common_grid_resolution_meters: float
    dewetra_enabled: bool
    dewetra_base_url: str | None
    dewetra_wms_url: str | None
    dewetra_wcs_url: str | None
    dewetra_username: str | None
    dewetra_password: str | None
    dewetra_bearer_token: str | None
    dewetra_cookie_file: Path | None
    dewetra_layer_search_terms: tuple[str, ...]
    cima_wcs_enabled: bool
    cima_wcs_url: str
    request_timeout_seconds: int
    request_retries: int
    firms_api_key: str | None
    firms_cluster_distance_km: float
    firms_cluster_hours: int
    ecmwf_enabled: bool
    gfs_enabled: bool
    gefs_enabled: bool
    forecast_hours: int
    ecmwf_open_sources: tuple[str, ...]
    required_weather_variables: tuple[str, ...]
    risico_repository_url: str
    risico_release: str
    risico_commit: str
    risico_model_version: str
    risico_executable: Path | None
    risico_config_path: Path | None
    risico_land_cover_path: Path | None
    risico_dem_path: Path | None
    risico_historical_fires_path: Path | None
    risico_climate_normals_path: Path | None
    risico_vegetation_path: Path | None
    risico_ppf_path: Path | None
    risico_fuel_mapping_path: Path
    risico_water_mask_path: Path | None
    risico_urban_mask_path: Path | None
    risico_bare_mask_path: Path | None
    cnrs_fire_calibration_path: Path
    cnrs_adm1_path: Path | None
    cnrs_adm2_path: Path | None
    cnrs_adm3_path: Path | None
    cnrs_adm1_geojson_url: str
    cnrs_adm2_geojson_url: str
    cnrs_adm3_geojson_url: str
    risico_profile: str
    risico_warm_state_mode: str
    risico_output_variables: tuple[str, ...]


@lru_cache(maxsize=1)
def get_risico_settings() -> RisicoSettings:
    cookie_file = os.getenv("DEWETRA_COOKIE_FILE")
    executable = os.getenv("RISICO_EXECUTABLE")
    config_path = os.getenv("RISICO_CONFIG_PATH")
    return RisicoSettings(
        app_env=os.getenv("APP_ENV", "development"),
        data_root=Path(os.getenv("DATA_DIR", "/data")),
        lebanon_bbox=_bbox(),
        processing_crs=os.getenv("PROCESSING_CRS", "EPSG:32636"),
        common_grid_resolution_meters=_float("COMMON_GRID_RESOLUTION_METERS", 1000),
        dewetra_enabled=_bool("DEWETRA_ENABLED"),
        dewetra_base_url=os.getenv("DEWETRA_BASE_URL"),
        dewetra_wms_url=os.getenv("DEWETRA_WMS_URL"),
        dewetra_wcs_url=os.getenv("DEWETRA_WCS_URL"),
        dewetra_username=os.getenv("DEWETRA_USERNAME"),
        dewetra_password=os.getenv("DEWETRA_PASSWORD"),
        dewetra_bearer_token=os.getenv("DEWETRA_BEARER_TOKEN"),
        dewetra_cookie_file=Path(cookie_file) if cookie_file else None,
        dewetra_layer_search_terms=_csv(
            "DEWETRA_LAYER_SEARCH_TERMS",
            (
                "RISICO,LEBANON,LIBANO,RISICO LIBANO,RISICO LIBANO AGGR,"
                "RISICO WORLD,RISICO_WORLD,FDI MONDO"
            ),
        ),
        cima_wcs_enabled=_bool("CIMA_WCS_ENABLED", True),
        cima_wcs_url=os.getenv(
            "CIMA_WCS_URL",
            "https://dds.cimafoundation.org/dds/wcs",
        ),
        request_timeout_seconds=_int("DEWETRA_REQUEST_TIMEOUT_SECONDS", 60),
        request_retries=_int("PIPELINE_REQUEST_RETRIES", 4),
        firms_api_key=os.getenv("FIRMS_API_KEY"),
        firms_cluster_distance_km=_float("FIRMS_CLUSTER_DISTANCE_KM", 2.0),
        firms_cluster_hours=_int("FIRMS_CLUSTER_HOURS", 12),
        ecmwf_enabled=_bool("ECMWF_ENABLED", True),
        gfs_enabled=_bool("GFS_ENABLED", True),
        gefs_enabled=_bool("GEFS_ENABLED", True),
        forecast_hours=_int("ECMWF_FORECAST_HOURS", 120),
        ecmwf_open_sources=_csv("ECMWF_OPEN_SOURCES", "azure,aws"),
        required_weather_variables=_csv(
            "ECMWF_VARIABLES",
            "temperature_2m,dewpoint_2m,u_wind_10m,v_wind_10m,wind_gust,total_precipitation,surface_solar_radiation,surface_pressure,total_cloud_cover,snowfall",
        ),
        risico_repository_url=os.getenv(
            "RISICO_REPOSITORY_URL",
            "https://github.com/CIMAFoundation/risico-2023",
        ),
        risico_release=os.getenv("RISICO_RELEASE", "v1.0.6"),
        risico_commit=os.getenv(
            "RISICO_COMMIT",
            "7b3dff7ace2f56b2048a8f7e341966f7bdfd3ab5",
        ),
        risico_model_version=os.getenv("RISICO_MODEL_VERSION", "v2025"),
        risico_executable=Path(executable) if executable else None,
        risico_config_path=Path(config_path) if config_path else None,
        risico_land_cover_path=(
            Path(value)
            if (value := os.getenv("RISICO_LAND_COVER_PATH"))
            else Path(
                "/app/config/risico/reference/lebanon_susceptibility/"
                "vegetation_classes_epsg3035.tif"
            )
        ),
        risico_dem_path=(
            Path(value)
            if (value := os.getenv("RISICO_DEM_PATH"))
            else Path(
                "/app/config/risico/reference/lebanon_susceptibility/"
                "dem_epsg3035_float32.tif"
            )
        ),
        risico_historical_fires_path=(
            Path(value)
            if (value := os.getenv("RISICO_HISTORICAL_FIRES_PATH"))
            else Path(
                "/app/data/private/risico/lebanon_susceptibility/"
                "fires/Fires_2016_2023.shp"
            )
        ),
        risico_climate_normals_path=(
            Path(value)
            if (value := os.getenv("RISICO_CLIMATE_NORMALS_PATH"))
            else Path(
                "/app/data/private/risico/lebanon_susceptibility/climate"
            )
        ),
        risico_vegetation_path=(
            Path(value)
            if (value := os.getenv("RISICO_VEGETATION_PATH"))
            else Path("/app/config/risico/vegetation_risico_2025_research.txt")
        ),
        risico_ppf_path=(
            Path(value) if (value := os.getenv("RISICO_PPF_PATH")) else None
        ),
        risico_fuel_mapping_path=Path(
            os.getenv(
                "RISICO_FUEL_MAPPING_PATH",
                "/app/config/risico/fuel_mapping_lebanon_research.yaml",
            )
        ),
        risico_water_mask_path=(
            Path(value) if (value := os.getenv("RISICO_WATER_MASK_PATH")) else None
        ),
        risico_urban_mask_path=(
            Path(value) if (value := os.getenv("RISICO_URBAN_MASK_PATH")) else None
        ),
        risico_bare_mask_path=(
            Path(value) if (value := os.getenv("RISICO_BARE_MASK_PATH")) else None
        ),
        cnrs_fire_calibration_path=Path(
            os.getenv(
                "CNRS_FIRE_CALIBRATION_PATH",
                "/app/config/risico/cnrs_fire_calibration_research.yaml",
            )
        ),
        cnrs_adm1_path=Path(value) if (
            value := os.getenv(
                "CNRS_ADM1_PATH",
                "/app/config/risico/reference/administrative_utm/Mohafaza.shp",
            )
        ) else None,
        cnrs_adm2_path=Path(value) if (
            value := os.getenv(
                "CNRS_ADM2_PATH",
                "/app/config/risico/reference/administrative_utm/Caza.shp",
            )
        ) else None,
        cnrs_adm3_path=Path(value) if (
            value := os.getenv(
                "CNRS_ADM3_PATH",
                "/app/config/risico/reference/administrative_utm/Cadast.shp",
            )
        ) else None,
        cnrs_adm1_geojson_url=os.getenv(
            "CNRS_ADM1_GEOJSON_URL",
            "https://services7.arcgis.com/OixUjmnC9qQkjog0/ArcGIS/rest/services/"
            "Lebanon_Atlas_%E2%80%93_National_and_Subnational_Administrative_"
            "Boundaries/FeatureServer/1/query?where=1%3D1&outFields=*&"
            "returnGeometry=true&outSR=4326&f=geojson",
        ),
        cnrs_adm2_geojson_url=os.getenv(
            "CNRS_ADM2_GEOJSON_URL",
            "https://services7.arcgis.com/OixUjmnC9qQkjog0/ArcGIS/rest/services/"
            "Lebanon_Atlas_%E2%80%93_National_and_Subnational_Administrative_"
            "Boundaries/FeatureServer/2/query?where=1%3D1&outFields=*&"
            "returnGeometry=true&outSR=4326&f=geojson",
        ),
        cnrs_adm3_geojson_url=os.getenv(
            "CNRS_ADM3_GEOJSON_URL",
            "https://services7.arcgis.com/OixUjmnC9qQkjog0/ArcGIS/rest/services/"
            "Lebanon_Atlas_%E2%80%93_National_and_Subnational_Administrative_"
            "Boundaries/FeatureServer/3/query?where=1%3D1&outFields=*&"
            "returnGeometry=true&outSR=4326&f=geojson",
        ),
        risico_profile=os.getenv("RISICO_PROFILE", "research_unvalidated"),
        risico_warm_state_mode=_choice(
            "RISICO_WARM_STATE_MODE",
            "cold_start",
            {"cold_start", "forecast_chain_experimental"},
        ),
        risico_output_variables=_csv(
            "RISICO_OUTPUT_VARIABLES",
            "dffm,V,I,W,meteoIndex2,VPPF,IPPF",
        ),
    )
