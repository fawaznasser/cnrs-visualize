import json
import hashlib
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from psycopg.types.json import Json
import numpy as np

from app import db
from app.celery_app import celery_app
from app.risico.adapter import OfficialRisicoAdapter
from app.risico.aggregation import aggregate_raster
from app.risico.config import get_risico_settings
from app.risico.cima_wcs import ingest_cima_ippf
from app.risico.derived_products import load_adm1_features, publish_cnrs_fire_products
from app.risico.discovery import GeoServerClient, parse_capabilities, persist_discovered_layers
from app.risico.errors import ErrorCategory, PipelineError
from app.risico.firms import DEFAULT_FIRMS_SOURCES, FirmsClient, cluster_detections
from app.risico.fuel_map import build_versioned_fuel_map
from app.risico.official_inputs import (
    build_official_static_inputs,
    mosaic_tiles,
    prepare_official_weather,
    write_official_config,
)
from app.risico.providers import EcmwfOpenWildfireAdapter
from app.risico.publication import publish_risico_outputs
from app.risico.publication import PublishedRisicoAsset
from app.risico.product_execution import (
    aggregate_risico_libano,
    aggregate_risicolebanon,
    execute_risicolebanon,
    parse_utc,
    synchronize_risico_libano,
)
from app.risico.static_sources import (
    copernicus_dem_urls,
    download_public_tiles,
    reproject_local_raster,
    worldcover_urls,
)
from app.risico.storage import sha256_file
from app.risico.terrain import calculate_slope_aspect
from app.risico.weather import normalize_weather_dataset, validate_weather
from app.raster_utils import to_cog
import xarray as xr
from rasterio.warp import Resampling
from shapely.geometry import shape


SCRIPT_JOBS = {
    "ingest_ecmwf": "run_door_ecmwf_open.py",
    "ingest_gfs": "run_door_gfs.py",
    "ingest_gefs": "run_door_gefs.py",
}


@celery_app.task(name="risico.discover_dewetra_services")
def discover_dewetra_services(service: str = "WCS"):
    settings = get_risico_settings()
    url = settings.dewetra_wcs_url if service.upper() == "WCS" else settings.dewetra_wms_url
    if not settings.dewetra_enabled or not url:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            f"Authorized DEWETRA {service.upper()} discovery is not configured",
        )
    client = GeoServerClient(url, settings)
    content = client.get_capabilities(service)
    metadata_root = settings.data_root / "raw" / "dewetra" / "capabilities"
    metadata_root.mkdir(parents=True, exist_ok=True)
    metadata_path = metadata_root / f"{service.lower()}-capabilities.xml"
    metadata_path.write_bytes(content)
    report = parse_capabilities(content, url, settings.dewetra_layer_search_terms)
    report["persisted_layer_count"] = persist_discovered_layers(report, str(metadata_path))
    return report


@celery_app.task(bind=True, name="risico.ingest_cima_ippf", max_retries=4)
def ingest_cima_ippf_task(
    self,
    run_time: str | None = None,
    valid_start: str | None = None,
    valid_end: str | None = None,
    execution_mode: str = "scheduled",
):
    settings = get_risico_settings()
    if not settings.cima_wcs_enabled:
        return {"status": "disabled"}
    started = time.monotonic()
    run_key = _utc_now().strftime("%Y%m%dT%H")
    _start_job("ingest_cima_ippf", run_key)
    try:
        result = synchronize_risico_libano(
            settings,
            requested_run_time=parse_utc(run_time) if run_time else None,
            valid_start=parse_utc(valid_start) if valid_start else None,
            valid_end=parse_utc(valid_end) if valid_end else None,
            execution_mode=execution_mode,
        )
        _finish_job(
            "ingest_cima_ippf",
            run_key,
            started,
            "complete",
            metrics={"published": len(result["published_coverages"])},
        )
        return result
    except Exception as exc:
        _fail_job("ingest_cima_ippf", run_key, started, exc)
        if isinstance(exc, PipelineError) and exc.retryable:
            raise self.retry(exc=exc, countdown=min(900, 30 * (2 ** self.request.retries)))
        raise


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _start_job(job_name: str, run_key: str) -> None:
    db.execute(
        """
        INSERT INTO pipeline_job_runs (job_name, run_key, status, started_at)
        VALUES (%(job_name)s, %(run_key)s, 'running', now())
        ON CONFLICT (job_name, run_key) DO UPDATE
        SET status = 'running', started_at = now(), completed_at = NULL,
            duration_seconds = NULL, error_category = NULL, error_message = NULL
        """,
        {"job_name": job_name, "run_key": run_key},
    )


def _finish_job(job_name: str, run_key: str, started: float, status: str, *, metrics: dict | None = None) -> None:
    db.execute(
        """
        UPDATE pipeline_job_runs
        SET status = %(status)s, completed_at = now(), duration_seconds = %(duration)s,
            metrics = %(metrics)s
        WHERE job_name = %(job_name)s AND run_key = %(run_key)s
        """,
        {
            "status": status,
            "duration": time.monotonic() - started,
            "metrics": Json(metrics or {}),
            "job_name": job_name,
            "run_key": run_key,
        },
    )


def _fail_job(job_name: str, run_key: str, started: float, error: Exception) -> None:
    category = error.category.value if isinstance(error, PipelineError) else ErrorCategory.SOURCE_UNAVAILABLE.value
    db.execute(
        """
        UPDATE pipeline_job_runs
        SET status = 'failed', completed_at = now(), duration_seconds = %(duration)s,
            error_category = %(category)s, error_message = %(message)s
        WHERE job_name = %(job_name)s AND run_key = %(run_key)s
        """,
        {
            "duration": time.monotonic() - started,
            "category": category,
            "message": str(error)[:4000],
            "job_name": job_name,
            "run_key": run_key,
        },
    )


def _register_risico_outputs(
    *,
    run_time: datetime,
    output_files: tuple[Path, ...],
    settings,
) -> str:
    processing_version = f"risico-2023-{settings.risico_commit[:12]}"
    run = db.execute_returning(
        """
        INSERT INTO model_runs (
            source_provider, source_product, model_name, model_run_time, status,
            processing_version, expected_steps, available_steps, missing_steps,
            started_at, completed_at, quality_flags, metadata
        ) VALUES (
            'CNRS Lebanon', 'RISICO-2023 Local Research', 'RISICO', %(run_time)s,
            'complete', %(version)s, %(expected)s, %(available)s, 0,
            now(), now(), %(quality_flags)s, %(metadata)s
        )
        ON CONFLICT (source_provider, source_product, model_run_time, processing_version)
        DO UPDATE SET status = 'complete', completed_at = now(),
            expected_steps = EXCLUDED.expected_steps,
            available_steps = EXCLUDED.available_steps,
            missing_steps = 0, error_category = NULL, error_message = NULL,
            metadata = EXCLUDED.metadata
        RETURNING id
        """,
        {
            "run_time": run_time,
            "version": processing_version,
            "expected": len(settings.risico_output_variables),
            "available": len(output_files),
            "quality_flags": Json([settings.risico_profile]),
            "metadata": Json(
                {
                    "repository_url": settings.risico_repository_url,
                    "release": settings.risico_release,
                    "commit": settings.risico_commit,
                    "license": "EUPL-1.2",
                    "warm_state": "persistent",
                    "profile": settings.risico_profile,
                    "official_warning_product": False,
                }
            ),
        },
    )
    run_id = run["id"]
    west, south, east, north = settings.lebanon_bbox
    retrieval_time = _utc_now()
    with db.get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM forecast_fields WHERE run_id = %(run_id)s",
                {"run_id": run_id},
            )
            for path in output_files:
                if path.suffix.lower() != ".nc":
                    continue
                with xr.open_dataset(path) as dataset:
                    variable_names = list(dataset.data_vars)
                    if not variable_names:
                        continue
                    variable_name = path.stem
                    data_array = (
                        dataset[variable_name]
                        if variable_name in dataset
                        else dataset[variable_names[0]]
                    )
                    times = (
                        np.asarray(dataset["time"].values).reshape(-1)
                        if "time" in dataset.coords
                        else np.asarray([np.datetime64(run_time)])
                    )
                    unit = str(data_array.attrs.get("units", "unknown"))
                    checksum = sha256_file(path)
                    for value in times:
                        valid_time = datetime.fromisoformat(
                            str(value).replace("Z", "+00:00")
                        ).replace(tzinfo=timezone.utc)
                        lead_hours = max(
                            0,
                            int((valid_time - run_time).total_seconds() // 3600),
                        )
                        cur.execute(
                            """
                            INSERT INTO forecast_fields (
                                run_id, source_provider, source_product, model_name,
                                model_run_time, valid_time, lead_time_hours,
                                variable_name, original_variable_name, unit,
                                original_unit, spatial_resolution, native_crs,
                                processing_crs, bounding_box, processing_version,
                                source_url, checksum, retrieval_time, license,
                                quality_flags, asset_uri, asset_format
                            ) VALUES (
                                %(run_id)s, 'CNRS Lebanon', 'RISICO-2023 Local Research',
                                'RISICO', %(run_time)s, %(valid_time)s, %(lead)s,
                                %(variable)s, %(variable)s, %(unit)s, %(unit)s,
                                %(resolution)s, 'EPSG:4326', 'EPSG:4326',
                                ST_MakeEnvelope(%(west)s, %(south)s, %(east)s, %(north)s, 4326),
                                %(version)s, %(source_url)s, %(checksum)s,
                                %(retrieval_time)s, 'EUPL-1.2', %(quality_flags)s,
                                %(asset_uri)s, 'NetCDF'
                            )
                            """,
                            {
                                "run_id": run_id,
                                "run_time": run_time,
                                "valid_time": valid_time,
                                "lead": lead_hours,
                                "variable": variable_name,
                                "unit": unit,
                                "resolution": (
                                    f"{dataset.sizes.get('latitude', '?')}x"
                                    f"{dataset.sizes.get('longitude', '?')}"
                                ),
                                "west": west,
                                "south": south,
                                "east": east,
                                "north": north,
                                "version": processing_version,
                                "source_url": settings.risico_repository_url,
                                "checksum": checksum,
                                "retrieval_time": retrieval_time,
                                "quality_flags": Json([settings.risico_profile]),
                                "asset_uri": f"file://{path.as_posix()}",
                            },
                        )
        conn.commit()
    return str(run_id)


@celery_app.task(name="risico.run_public_ingestion")
def run_public_ingestion(job_name: str, run_key: str = "latest"):
    if job_name not in SCRIPT_JOBS:
        raise PipelineError(ErrorCategory.CONFIGURATION_ERROR, f"Unsupported ingestion job: {job_name}")
    started = time.monotonic()
    _start_job(job_name, run_key)
    try:
        if job_name == "ingest_ecmwf":
            metrics = EcmwfOpenWildfireAdapter(get_risico_settings()).retrieve()
        else:
            script = Path("/app/scripts") / SCRIPT_JOBS[job_name]
            subprocess.run([sys.executable, str(script)], check=True, timeout=3600)
            metrics = {}
        _finish_job(job_name, run_key, started, "complete", metrics=metrics)
        return {"status": "complete", "job_name": job_name, "run_key": run_key}
    except Exception as exc:
        _fail_job(job_name, run_key, started, exc)
        raise


@celery_app.task(name="risico.ingest_ecmwf")
def ingest_ecmwf(run_key: str = "latest"):
    return run_public_ingestion("ingest_ecmwf", run_key)


@celery_app.task(name="risico.ingest_gfs")
def ingest_gfs(run_key: str = "latest"):
    return run_public_ingestion("ingest_gfs", run_key)


@celery_app.task(name="risico.ingest_gefs")
def ingest_gefs(run_key: str = "latest"):
    return run_public_ingestion("ingest_gefs", run_key)


@celery_app.task(name="risico.ingest_static_layers")
def ingest_static_layers(run_key: str = "default"):
    settings = get_risico_settings()
    started = time.monotonic()
    _start_job("ingest_static_layers", run_key)
    try:
        source_directory = settings.data_root / "interim" / "static" / run_key
        local_sources_available = bool(
            settings.risico_land_cover_path
            and settings.risico_land_cover_path.exists()
            and settings.risico_dem_path
            and settings.risico_dem_path.exists()
        )
        if local_sources_available:
            dem_path = settings.risico_dem_path
            worldcover_path = reproject_local_raster(
                settings.risico_land_cover_path,
                source_directory / "esa-worldcover.tif",
                destination_crs="EPSG:4326",
                resampling=Resampling.nearest,
            )
            terrain_resolution = 100.0
            source_profile = "cnrs_lebanon_lulc_2022"
        else:
            raw_directory = settings.data_root / "raw" / "static"
            dem_tiles = download_public_tiles(
                copernicus_dem_urls(settings.lebanon_bbox),
                raw_directory / "copernicus-dem-glo30",
                timeout_seconds=settings.request_timeout_seconds,
            )
            worldcover_tiles = download_public_tiles(
                worldcover_urls(settings.lebanon_bbox),
                raw_directory / "esa-worldcover-2021",
                timeout_seconds=settings.request_timeout_seconds,
            )
            grid_resolution_degrees = (
                settings.common_grid_resolution_meters / 111_320.0
            )
            dem_path = mosaic_tiles(
                dem_tiles,
                source_directory / "copernicus-dem.tif",
                bounds=settings.lebanon_bbox,
                resolution=grid_resolution_degrees,
                resampling=Resampling.bilinear,
            )
            worldcover_path = mosaic_tiles(
                worldcover_tiles,
                source_directory / "esa-worldcover.tif",
                bounds=settings.lebanon_bbox,
                resolution=grid_resolution_degrees,
                resampling=Resampling.nearest,
            )
            terrain_resolution = settings.common_grid_resolution_meters
            source_profile = "esa_worldcover_copernicus_dem_fallback"
        outputs = calculate_slope_aspect(
            dem_path,
            settings.data_root / "processed" / "static" / run_key,
            processing_crs=settings.processing_crs,
            resolution_meters=terrain_resolution,
        )
        outputs["worldcover"] = worldcover_path
        if local_sources_available:
            fuel_map = build_versioned_fuel_map(
                land_cover_path=worldcover_path,
                mapping_path=settings.risico_fuel_mapping_path,
                output_directory=(
                    settings.data_root
                    / "processed"
                    / "static"
                    / run_key
                    / "fuel-map"
                ),
                water_mask_path=settings.risico_water_mask_path,
                urban_mask_path=settings.risico_urban_mask_path,
                bare_mask_path=settings.risico_bare_mask_path,
            )
            outputs["fuel_map"] = Path(fuel_map["output_path"])
            outputs["fuel_map_cog"] = to_cog(
                Path(fuel_map["output_path"]),
                "cnrs-lebanon-fuel-classes",
            )
            outputs["elevation_cog"] = to_cog(
                outputs["elevation"],
                "cnrs-lebanon-elevation",
            )
        _finish_job(
            "ingest_static_layers",
            run_key,
            started,
            "complete",
            metrics={
                "published_product_count": len(outputs),
                "source_profile": source_profile,
            },
        )
        return {
            "status": "complete",
            "source_profile": source_profile,
            "historical_fires": (
                str(settings.risico_historical_fires_path)
                if settings.risico_historical_fires_path
                and settings.risico_historical_fires_path.exists()
                else None
            ),
            "climate_normals": (
                str(settings.risico_climate_normals_path)
                if settings.risico_climate_normals_path
                and settings.risico_climate_normals_path.exists()
                else None
            ),
            "outputs": {key: str(value) for key, value in outputs.items()},
        }
    except Exception as exc:
        _fail_job("ingest_static_layers", run_key, started, exc)
        raise


@celery_app.task(name="risico.ingest_vegetation")
def ingest_vegetation():
    settings = get_risico_settings()
    source_path = (
        settings.data_root
        / "interim"
        / "static"
        / "default"
        / "esa-worldcover.tif"
    )
    if not source_path.exists():
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            "Run risico.ingest_static_layers before vegetation preparation",
        )
    output_directory = settings.data_root / "processed" / "static" / "default" / "fuel-map"
    fuel_map = build_versioned_fuel_map(
        land_cover_path=source_path,
        mapping_path=settings.risico_fuel_mapping_path,
        output_directory=output_directory,
        water_mask_path=settings.risico_water_mask_path,
        urban_mask_path=settings.risico_urban_mask_path,
        bare_mask_path=settings.risico_bare_mask_path,
    )
    return {
        "status": "available",
        "source_path": str(source_path),
        "fuel_mapping": str(settings.risico_fuel_mapping_path),
        "profile": settings.risico_profile,
        "fuel_map": fuel_map,
        "note": "Derived research map; local field validation is required for official use.",
    }


@celery_app.task(name="risico.ingest_firms")
def ingest_firms(hours: int = 24, sources: list[str] | None = None):
    settings = get_risico_settings()
    days = max(1, min(10, (hours + 23) // 24))
    client = FirmsClient(settings.firms_api_key, settings.request_timeout_seconds)
    detections = []
    source_counts = {}
    source_errors = {}
    for source in sources or list(DEFAULT_FIRMS_SOURCES):
        try:
            source_detections = client.fetch_area(
                settings.lebanon_bbox,
                days=days,
                source=source,
            )
            detections.extend(source_detections)
            source_counts[source] = len(source_detections)
        except Exception as exc:
            source_errors[source] = str(exc)
    clusters = cluster_detections(
        detections,
        distance_km=settings.firms_cluster_distance_km,
        hours=settings.firms_cluster_hours,
    )
    with db.get_conn() as conn:
        with conn.cursor() as cur:
            for detection in detections:
                fingerprint = hashlib.sha256(
                    (
                        f"{detection.source}|{detection.satellite}|{detection.acquired_at.isoformat()}|"
                        f"{detection.latitude:.5f}|{detection.longitude:.5f}"
                    ).encode("utf-8")
                ).hexdigest()
                cur.execute(
                    """
                    INSERT INTO fire_detections (
                        fingerprint, source, satellite, acquired_at, confidence, fire_radiative_power,
                        day_night, geom, raw_properties
                    ) VALUES (
                        %(fingerprint)s, %(source)s, %(satellite)s, %(acquired_at)s, %(confidence)s, %(frp)s,
                        %(day_night)s, ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326), %(raw)s
                    )
                    ON CONFLICT DO NOTHING
                    """,
                    {
                        "fingerprint": fingerprint,
                        "source": detection.source,
                        "satellite": detection.satellite,
                        "acquired_at": detection.acquired_at,
                        "confidence": detection.confidence,
                        "frp": detection.fire_radiative_power,
                        "day_night": detection.day_night,
                        "lon": detection.longitude,
                        "lat": detection.latitude,
                        "raw": Json(detection.raw_properties),
                    },
                )
            for cluster in clusters:
                latest = cluster[-1]
                frp_values = [item.fire_radiative_power for item in cluster if item.fire_radiative_power is not None]
                incident_key = hashlib.sha256(
                    "|".join(
                        f"{item.source}:{item.satellite}:{item.acquired_at.isoformat()}:{item.latitude:.5f}:{item.longitude:.5f}"
                        for item in cluster
                    ).encode("utf-8")
                ).hexdigest()
                cur.execute(
                    """
                    INSERT INTO fire_incidents (
                        incident_key, first_detected_at, last_detected_at, detection_count,
                        max_fire_radiative_power, geom, metadata
                    ) VALUES (
                        %(incident_key)s, %(first)s, %(last)s, %(count)s, %(max_frp)s,
                        ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326), %(metadata)s
                    )
                    ON CONFLICT (incident_key) DO UPDATE
                    SET last_detected_at = EXCLUDED.last_detected_at,
                        detection_count = EXCLUDED.detection_count,
                        max_fire_radiative_power = EXCLUDED.max_fire_radiative_power,
                        geom = EXCLUDED.geom,
                        metadata = EXCLUDED.metadata,
                        updated_at = now()
                    """,
                    {
                        "incident_key": incident_key,
                        "first": cluster[0].acquired_at,
                        "last": latest.acquired_at,
                        "count": len(cluster),
                        "max_frp": max(frp_values) if frp_values else None,
                        "lon": sum(item.longitude for item in cluster) / len(cluster),
                        "lat": sum(item.latitude for item in cluster) / len(cluster),
                        "metadata": Json({"deduplication_distance_km": settings.firms_cluster_distance_km}),
                    },
                )
        conn.commit()
    return {
        "detections": len(detections),
        "incidents": len(clusters),
        "source_counts": source_counts,
        "source_errors": source_errors,
    }


@celery_app.task(name="risico.run_model")
def run_risico_model(run_time: str, manifest_path: str):
    settings = get_risico_settings()
    required = {"temperature_2m", "relative_humidity_2m", "wind_speed_10m"}
    rows = db.fetch_all(
        """
        SELECT DISTINCT variable_name
        FROM forecast_fields
        WHERE model_run_time = %(run_time)s::timestamptz
        """,
        {"run_time": run_time},
    )
    available = {row["variable_name"] for row in rows}
    missing = sorted(required - available)
    if missing:
        raise PipelineError(
            ErrorCategory.MISSING_FORECAST_STEPS,
            f"RISICO will not run; mandatory fields are missing: {', '.join(missing)}",
        )
    run_datetime = datetime.fromisoformat(run_time.replace("Z", "+00:00"))
    if run_datetime.tzinfo is None:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "run_time must be timezone-aware",
        )
    run_key = run_datetime.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    static_directory = settings.data_root / "processed" / "static" / "default"
    worldcover_path = (
        settings.data_root / "interim" / "static" / "default" / "esa-worldcover.tif"
    )
    if not settings.risico_vegetation_path:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "RISICO_VEGETATION_PATH must reference an authoritative parameter table",
        )
    boundary_features = load_adm1_features(settings)
    fuel_map = build_versioned_fuel_map(
        land_cover_path=worldcover_path,
        mapping_path=settings.risico_fuel_mapping_path,
        output_directory=static_directory / "fuel-map",
        water_mask_path=settings.risico_water_mask_path,
        urban_mask_path=settings.risico_urban_mask_path,
        bare_mask_path=settings.risico_bare_mask_path,
    )
    static = build_official_static_inputs(
        slope_path=static_directory / "slope_degrees.tif",
        aspect_path=static_directory / "aspect_degrees.tif",
        land_cover_path=worldcover_path,
        fuel_mapping_path=settings.risico_fuel_mapping_path,
        vegetation_path=settings.risico_vegetation_path,
        output_directory=static_directory / "official",
        boundary_features=boundary_features,
        derived_fuel_map_path=Path(fuel_map["output_path"]),
    )
    run_directory = settings.data_root / "processed" / "risico" / run_key
    output_directory = run_directory / "outputs"
    official_weather_path = run_directory / "inputs" / "weather.nc"
    first_time = prepare_official_weather(
        Path(manifest_path),
        official_weather_path,
        target_grid_path=worldcover_path,
    )
    config_path = write_official_config(
        static=static,
        state_prefix=(
            settings.data_root
            / "state"
            / "risico"
            / str(fuel_map["profile"])
            / "state0RISICO_"
        ),
        output_directory=output_directory,
        config_path=run_directory / "configuration.yml",
        output_variables=settings.risico_output_variables,
        model_version=settings.risico_model_version,
    )
    result = OfficialRisicoAdapter(settings).run(
        official_weather_path,
        output_directory,
        run_time=min(run_datetime, first_time),
        config_path=config_path,
    )
    run_id = _register_risico_outputs(
        run_time=run_datetime,
        output_files=result.output_files,
        settings=settings,
    )
    published = publish_risico_outputs(
        output_files=result.output_files,
        run_time=run_datetime,
        settings=settings,
        boundary_features=boundary_features,
        portrayal_enhancements=False,
    )
    return {
        "status": "complete",
        "run_id": run_id,
        "output_files": [str(path) for path in result.output_files],
        "published_assets": [str(asset.cog_path) for asset in published],
        "cnrs_product_assets": [],
    }


@celery_app.task(name="risico.run_operational_cycle")
def run_operational_cycle():
    settings = get_risico_settings()
    static_marker = (
        settings.data_root
        / "processed"
        / "static"
        / "default"
        / "slope_degrees.tif"
    )
    if not static_marker.exists():
        ingest_static_layers.run("default")
    weather = EcmwfOpenWildfireAdapter(settings).retrieve()
    return execute_risicolebanon(
        settings,
        model_run_time=parse_utc(weather["run_time"]),
        manifest_path=weather["normalized_path"],
        execution_mode="scheduled",
        executor=run_risico_model.run,
    )


def _latest_asset_run(dataset_name: str) -> datetime:
    row = db.fetch_one(
        """
        SELECT MAX(a.model_run_time) AS model_run_time
        FROM datasets d
        JOIN dataset_assets a ON a.dataset_id = d.id
        WHERE d.name = %(dataset_name)s
          AND a.asset_type = 'raster_cog'
          AND a.model_run_time IS NOT NULL
        """,
        {"dataset_name": dataset_name},
    )
    if not row or not row["model_run_time"]:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            f"No source run is available for {dataset_name}",
            retryable=True,
        )
    return row["model_run_time"]


def _latest_complete_daily_run(dataset_name: str, *, minimum_slices: int = 4) -> datetime:
    row = db.fetch_one(
        """
        SELECT model_run_time
        FROM (
            SELECT
                a.model_run_time,
                (a.time AT TIME ZONE 'Asia/Beirut')::date AS local_day,
                COUNT(*) AS slice_count
            FROM datasets d
            JOIN dataset_assets a ON a.dataset_id = d.id
            WHERE d.name = %(dataset_name)s
              AND a.asset_type = 'raster_cog'
              AND a.model_run_time IS NOT NULL
            GROUP BY a.model_run_time, local_day
            HAVING COUNT(*) >= %(minimum_slices)s
        ) complete_days
        ORDER BY model_run_time DESC, local_day DESC
        LIMIT 1
        """,
        {
            "dataset_name": dataset_name,
            "minimum_slices": minimum_slices,
        },
    )
    if not row or not row["model_run_time"]:
        raise PipelineError(
            ErrorCategory.MISSING_FORECAST_STEPS,
            f"No complete Beirut-local day is available for {dataset_name}",
            retryable=True,
        )
    return row["model_run_time"]


@celery_app.task(bind=True, name="risico.aggregate_libano", max_retries=4)
def aggregate_risico_libano_task(
    self,
    run_time: str | None = None,
    local_day: str | None = None,
    execution_mode: str = "scheduled",
):
    settings = get_risico_settings()
    model_run_time = (
        parse_utc(run_time)
        if run_time
        else _latest_complete_daily_run(
            "RISICO Lebanon Operational Fireline Intensity - PPF"
        )
    )
    try:
        return aggregate_risico_libano(
            settings,
            model_run_time=model_run_time,
            local_day=local_day,
            execution_mode=execution_mode,
        )
    except PipelineError as exc:
        if exc.retryable:
            raise self.retry(exc=exc, countdown=min(900, 30 * (2 ** self.request.retries)))
        raise


@celery_app.task(bind=True, name="risico.run_risicolebanon", max_retries=3)
def run_risicolebanon_product_task(
    self,
    run_time: str,
    manifest_path: str,
    execution_mode: str = "manual",
):
    settings = get_risico_settings()
    try:
        return execute_risicolebanon(
            settings,
            model_run_time=parse_utc(run_time),
            manifest_path=manifest_path,
            execution_mode=execution_mode,
            executor=run_risico_model.run,
        )
    except PipelineError as exc:
        if exc.retryable:
            raise self.retry(exc=exc, countdown=min(900, 30 * (2 ** self.request.retries)))
        raise


@celery_app.task(bind=True, name="risico.aggregate_risicolebanon", max_retries=4)
def aggregate_risicolebanon_task(
    self,
    run_time: str | None = None,
    local_day: str | None = None,
    execution_mode: str = "scheduled",
):
    settings = get_risico_settings()
    model_run_time = (
        parse_utc(run_time)
        if run_time
        else _latest_complete_daily_run("RISICO Local Potential Fireline Intensity")
    )
    try:
        return aggregate_risicolebanon(
            settings,
            model_run_time=model_run_time,
            local_day=local_day,
            execution_mode=execution_mode,
        )
    except PipelineError as exc:
        if exc.retryable:
            raise self.retry(exc=exc, countdown=min(900, 30 * (2 ** self.request.retries)))
        raise


@celery_app.task(name="risico.publish_cnrs_products_from_catalog")
def publish_cnrs_products_from_catalog():
    settings = get_risico_settings()
    rows = db.fetch_all(
        """
        SELECT DISTINCT ON (v.variable_key, a.time)
            d.id AS dataset_id, d.name AS dataset_name, v.variable_key,
            a.time, a.uri
        FROM datasets d
        JOIN dataset_variables v ON v.dataset_id = d.id
        JOIN dataset_assets a
          ON a.dataset_id = d.id AND a.variable_key = v.variable_key
        WHERE d.name IN (
            'RISICO Local Dead Fine Fuel Moisture',
            'RISICO Local Potential Rate of Spread',
            'RISICO Local Potential Fireline Intensity',
            'RISICO Local Wind-Topography Effect',
            'RISICO Local Meteorological Fire Danger'
        )
          AND a.asset_type = 'raster_cog'
          AND a.time IS NOT NULL
        ORDER BY v.variable_key, a.time, a.created_at DESC
        """
    )
    base_assets = tuple(
        PublishedRisicoAsset(
            dataset_id=str(row["dataset_id"]),
            dataset_name=row["dataset_name"],
            variable_key=row["variable_key"],
            valid_time=row["time"],
            cog_path=Path(row["uri"].removeprefix("file://")),
        )
        for row in rows
    )
    if not base_assets:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            "No cataloged RISICO base assets are available for CNRS publication",
        )
    run_time = min(asset.valid_time for asset in base_assets)
    run_key = run_time.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    products = publish_cnrs_fire_products(
        base_assets=base_assets,
        run_time=run_time,
        output_directory=(
            settings.data_root / "processed" / "risico" / run_key / "cnrs-products"
        ),
        settings=settings,
    )
    return {
        "status": "complete",
        "base_assets": len(base_assets),
        "published_assets": len(products),
        "datasets": sorted({asset.dataset_name for asset in products}),
    }


@celery_app.task(name="risico.normalize_weather")
def normalize_weather_task(input_path: str, output_path: str, provider: str, product: str, run_time: str):
    run_datetime = datetime.fromisoformat(run_time.replace("Z", "+00:00"))
    if run_datetime.tzinfo is None:
        raise PipelineError(ErrorCategory.CONFIGURATION_ERROR, "run_time must be timezone-aware")
    with xr.open_dataset(input_path) as source:
        normalized = normalize_weather_dataset(
            source,
            model_run_time=run_datetime,
            provider=provider,
            product=product,
        )
        normalized.to_netcdf(output_path)
        checks = validate_weather(normalized)
    return {"output_path": output_path, "checks": checks}


@celery_app.task(name="risico.aggregate_risico")
def aggregate_risico_task(raster_path: str, areas_path: str, thresholds: list[float], id_field: str = "id"):
    feature_collection = json.loads(Path(areas_path).read_text(encoding="utf-8"))
    areas = [
        (
            str(feature.get("id") or feature.get("properties", {}).get(id_field)),
            shape(feature["geometry"]),
        )
        for feature in feature_collection.get("features", [])
    ]
    results = aggregate_raster(raster_path, areas, thresholds)
    return [item.__dict__ for item in results]


@celery_app.task(name="risico.validate_run")
def validate_run_task(input_path: str):
    with xr.open_dataset(input_path) as dataset:
        checks = validate_weather(dataset)
    if any(check["status"] == "red" for check in checks):
        raise PipelineError(ErrorCategory.OUTPUT_VALIDATION_FAILED, "Run failed validation")
    return {"checks": checks}


@celery_app.task(name="risico.publish_rasters")
def publish_rasters_task(source_paths: list[str]):
    published = []
    for source_path in source_paths:
        source = Path(source_path)
        published.append(str(to_cog(source, source.stem)))
    return {"published_product_count": len(published), "assets": published}


@celery_app.task(name="risico.generate_quality_report")
def generate_quality_report():
    settings = get_risico_settings()
    latest = db.fetch_all(
        """
        SELECT source_provider, source_product, MAX(valid_time) AS latest
        FROM forecast_fields
        GROUP BY source_provider, source_product
        """
    )
    now = _utc_now()
    reports = []
    for row in latest:
        latency = int((now - row["latest"]).total_seconds()) if row["latest"] else None
        status = "green" if latency is not None and latency <= 12 * 3600 else "yellow" if latency is not None and latency <= 36 * 3600 else "red"
        component = f"{row['source_provider']}:{row['source_product']}"
        db.execute(
            """
            INSERT INTO quality_reports (component, status, last_source_time, latency_seconds, details)
            VALUES (%(component)s, %(status)s, %(latest)s, %(latency)s, %(details)s)
            """,
            {
                "component": component,
                "status": status,
                "latest": row["latest"],
                "latency": latency,
                "details": Json({"bbox": settings.lebanon_bbox}),
            },
        )
        reports.append({"component": component, "status": status, "latency_seconds": latency})
    return reports
