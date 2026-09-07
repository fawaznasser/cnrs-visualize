import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import rasterio
import xarray as xr
from shapely.geometry import shape

from app import db
from app.raster_utils import to_cog
from app.risico.aggregation import aggregate_raster
from app.risico.adapter import OfficialRisicoAdapter
from app.risico.browser_observation import observe_authorized_browser
from app.risico.cima_wcs import ingest_cima_risicolebanon
from app.risico.config import get_risico_settings
from app.risico.discovery import (
    GeoServerClient,
    analyze_har,
    analyze_request_list,
    parse_capabilities,
    persist_discovered_layers,
)
from app.risico.derived_products import load_adm1_features, publish_cnrs_fire_products
from app.risico.fuel_map import (
    FuelValidationPoint,
    build_versioned_fuel_map,
    validate_fuel_map_points,
)
from app.risico.official_inputs import (
    build_official_static_inputs,
    mosaic_tiles,
    prepare_official_weather,
    resolve_state_prefix,
    write_official_config,
)
from app.risico.parity import audit_fireline_parity, audit_risico_libano_parity
from app.risico.products import FireProductKey, get_product
from app.risico.public_calibration import (
    build_reference_fitted_ppf,
    catalog_calibration_pairs,
    cross_validate_reference_fitted_ppf,
    load_pair_manifest,
)
from app.risico.publication import (
    publish_risico_outputs,
    synchronize_risico_catalog_checksums,
)
from app.risico.ppf import prepare_ppf_input
from app.risico.product_execution import parse_utc
from app.risico.providers import EcmwfOpenWildfireAdapter
from app.risico.static_sources import (
    copernicus_dem_urls,
    download_public_tiles,
    worldcover_urls,
)
from app.risico.synthetic import run_small_lebanon_test
from app.risico.terrain import calculate_slope_aspect
from app.risico.validation import validate_risico_products
from app.risico.weather import normalize_weather_dataset, validate_weather
from app.redis_utils import get_redis
from app.celery_app import celery_app


def _print(value) -> None:
    print(json.dumps(value, indent=2, default=str))


def _invalidate_raster_caches(settings) -> int:
    with db.get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM analytics_cache")
        conn.commit()

    redis_client = get_redis()
    cache_keys = []
    for pattern in ("zonal:*", "point:*", "raster_math:*"):
        cache_keys.extend(redis_client.scan_iter(match=pattern))
    if cache_keys:
        redis_client.delete(*cache_keys)

    cumulative_directory = settings.data_root / "derived" / "cumulative"
    if cumulative_directory.exists():
        shutil.rmtree(cumulative_directory)
    cumulative_directory.mkdir(parents=True, exist_ok=True)
    return len(cache_keys)


def inspect_repository(_args) -> None:
    _print({
        "backend": "FastAPI with psycopg",
        "database": "PostgreSQL 15 + PostGIS 3.4",
        "task_system": "Celery + Redis",
        "map_publishing": "TiTiler COG tiles + pg_tileserv",
        "frontend": "Next.js + MapLibre",
        "deployment": "Docker Compose + nginx",
        "migrations": "ordered SQL files executed by migrate service",
        "risico_adapter": OfficialRisicoAdapter(get_risico_settings()).availability(),
    })


def discover_har_command(args) -> None:
    settings = get_risico_settings()
    report = analyze_har(Path(args.path), tuple(args.search or settings.dewetra_layer_search_terms))
    output = Path(args.output) if args.output else Path(args.path).with_suffix(".discovery.json")
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    _print({"report": str(output), **report})


def discover_requests_command(args) -> None:
    settings = get_risico_settings()
    report = analyze_request_list(Path(args.path), tuple(args.search or settings.dewetra_layer_search_terms))
    _print(report)


def discover_ogc_command(args) -> None:
    settings = get_risico_settings()
    client = GeoServerClient(args.url, settings)
    content = client.get_capabilities(args.service)
    report = parse_capabilities(content, args.url, tuple(args.search or settings.dewetra_layer_search_terms))
    if args.persist:
        report["persisted_layer_count"] = persist_discovered_layers(report)
    _print(report)


def observe_browser_command(args) -> None:
    _print(observe_authorized_browser(
        profile_directory=Path(args.profile),
        url=args.url,
        output_path=Path(args.output),
        seconds=args.seconds,
    ))


def list_layers_command(args) -> None:
    term = f"%{args.search}%"
    _print(db.fetch_all(
        """
        SELECT id, provider, layer_name, layer_title, service_type, base_endpoint,
               data_classification, authentication_required, last_successful_retrieval
        FROM source_services
        WHERE COALESCE(layer_name, '') ILIKE %(term)s
           OR COALESCE(layer_title, '') ILIKE %(term)s
        ORDER BY provider, layer_name
        """,
        {"term": term},
    ))


def run_existing_ingestion(script_name: str) -> None:
    script = Path("/app/scripts") / script_name
    if not script.exists():
        script = Path(__file__).resolve().parents[1] / "scripts" / script_name
    subprocess.run([sys.executable, str(script)], check=True)


def ingest_firms_command(args) -> None:
    from app.risico.tasks import ingest_firms

    _print(ingest_firms.run(hours=args.hours, sources=args.source))


def audit_risico_parity_command(args) -> None:
    _print(
        audit_fireline_parity(
            run_time=args.run_time,
            valid_time=args.valid_time,
            reference_path=Path(args.reference) if args.reference else None,
            difference_output=Path(args.difference_output) if args.difference_output else None,
        )
    )


def audit_risico_libano_parity_command(args) -> None:
    _print(
        audit_risico_libano_parity(
            run_time=args.run_time,
            valid_time=args.valid_time,
            cima_run_time=args.cima_run_time,
            local_run_time=args.local_run_time,
            difference_output=Path(args.difference_output) if args.difference_output else None,
        )
    )


def republish_risico_native_command(args) -> None:
    settings = get_risico_settings()
    root = settings.data_root / "processed" / "risico"
    static_root = settings.data_root / "processed" / "static" / "default"
    fuel_maps = tuple(
        (static_root / "fuel-map").glob("lebanon-fuel-map-*.tif")
    )
    if not fuel_maps:
        raise SystemExit("No active Lebanon fuel map is available")
    fuel_map_path = max(fuel_maps, key=lambda path: path.stat().st_mtime)
    water_mask_path = (
        settings.risico_water_mask_path
        or static_root / "jrc-permanent-water-mask.tif"
    )
    boundary_features = load_adm1_features(settings)
    valid_times = (
        {parse_utc(value) for value in args.valid_time}
        if args.valid_time
        else None
    )
    variable_keys = set(args.variable) if args.variable else None
    runs = []
    for run_directory in sorted(root.glob("*T*Z")):
        if args.run_key and run_directory.name not in set(args.run_key):
            continue
        try:
            run_time = datetime.strptime(run_directory.name, "%Y%m%dT%H%M%SZ").replace(
                tzinfo=timezone.utc
            )
        except ValueError:
            continue
        output_files = tuple(sorted((run_directory / "outputs").glob("*.nc")))
        if not output_files:
            continue
        assets = publish_risico_outputs(
            output_files=output_files,
            run_time=run_time,
            settings=settings,
            boundary_features=boundary_features,
            fuel_map_path=fuel_map_path,
            water_mask_path=water_mask_path,
            portrayal_enhancements=True,
            variable_keys=variable_keys,
            valid_times=valid_times,
        )
        if variable_keys is None and valid_times is None:
            derived_assets = publish_cnrs_fire_products(
                base_assets=assets,
                run_time=run_time,
                output_directory=run_directory / "cnrs-products",
                settings=settings,
            )
        else:
            derived_assets = ()
        runs.append(
            {
                "model_run_time": run_time.isoformat(),
                "source_files": len(output_files),
                "published_assets": len(assets),
                "derived_assets": len(derived_assets),
            }
        )
    invalidated_keys = _invalidate_raster_caches(settings)
    _print(
        {
            "status": "complete",
            "runs": runs,
            "invalidated_redis_keys": invalidated_keys,
        }
    )


def prepare_static_command(_args) -> None:
    from app.risico.tasks import ingest_static_layers

    _print(ingest_static_layers.run("default"))


def synchronize_risico_checksums_command(_args) -> None:
    _print(synchronize_risico_catalog_checksums())


def build_fuel_map_command(args) -> None:
    settings = get_risico_settings()
    land_cover = Path(args.land_cover) if args.land_cover else (
        settings.data_root / "interim" / "static" / "default" / "esa-worldcover.tif"
    )
    _print(build_versioned_fuel_map(
        land_cover_path=land_cover,
        mapping_path=Path(args.mapping) if args.mapping else settings.risico_fuel_mapping_path,
        output_directory=Path(args.output) if args.output else (
            settings.data_root / "processed" / "static" / "default" / "fuel-map"
        ),
        water_mask_path=Path(args.water_mask) if args.water_mask else None,
        urban_mask_path=Path(args.urban_mask) if args.urban_mask else None,
        bare_mask_path=Path(args.bare_mask) if args.bare_mask else None,
    ))


def validate_fuel_map_command(args) -> None:
    settings = get_risico_settings()
    since = datetime.now(timezone.utc) - timedelta(days=args.days)
    rows = db.fetch_all(
        """
        SELECT ST_X(geom) AS longitude, ST_Y(geom) AS latitude
        FROM fire_detections
        WHERE acquired_at >= %(since)s
        ORDER BY acquired_at
        """,
        {"since": since},
    )
    report = validate_fuel_map_points(
        Path(args.fuel_map),
        [FuelValidationPoint(float(row["longitude"]), float(row["latitude"])) for row in rows],
    )
    if args.output:
        Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    _print(report)


def calibrate_risico_ppf_command(args) -> None:
    settings = get_risico_settings()
    pairs = (
        load_pair_manifest(Path(args.pair_manifest))
        if args.pair_manifest
        else catalog_calibration_pairs(limit=args.max_pairs)
    )
    fuel_map = Path(args.fuel_map) if args.fuel_map else None
    if fuel_map is None:
        candidates = sorted(
            (
                settings.data_root
                / "processed"
                / "static"
                / "default"
                / "fuel-map"
            ).glob("lebanon-fuel-map-*.tif")
        )
        fuel_map = max(candidates, key=lambda path: path.stat().st_mtime) if candidates else None
    output = (
        Path(args.output)
        if args.output
        else (
            settings.data_root
            / "processed"
            / "risico"
            / "calibration"
            / "public-reference-fitted"
            / "ppf.tif"
        )
    )
    _print(
        build_reference_fitted_ppf(
            pairs=pairs,
            output_path=output,
            fuel_map_path=fuel_map,
            minimum_base_value=args.minimum_base_value,
            minimum_factor=args.minimum_factor,
            maximum_factor=args.maximum_factor,
            regularization_radius_cells=args.regularization_radius_cells,
        )
    )


def cross_validate_risico_ppf_command(args) -> None:
    settings = get_risico_settings()
    pairs = (
        load_pair_manifest(Path(args.pair_manifest))
        if args.pair_manifest
        else catalog_calibration_pairs(limit=args.max_pairs)
    )
    fuel_map = Path(args.fuel_map) if args.fuel_map else None
    if fuel_map is None:
        candidates = sorted(
            (
                settings.data_root
                / "processed"
                / "static"
                / "default"
                / "fuel-map"
            ).glob("lebanon-fuel-map-*.tif")
        )
        fuel_map = max(candidates, key=lambda path: path.stat().st_mtime) if candidates else None
    output_directory = (
        Path(args.output)
        if args.output
        else (
            settings.data_root
            / "processed"
            / "risico"
            / "calibration"
            / "cross-validation"
        )
    )
    _print(
        cross_validate_reference_fitted_ppf(
            pairs=pairs,
            output_directory=output_directory,
            fuel_map_path=fuel_map,
            minimum_base_value=args.minimum_base_value,
            minimum_factor=args.minimum_factor,
            maximum_factor=args.maximum_factor,
            regularization_radius_cells=args.regularization_radius_cells,
        )
    )


def run_risico_command(args) -> None:
    settings = get_risico_settings()
    run_time = datetime.fromisoformat(args.run_time.replace("Z", "+00:00"))
    if run_time.tzinfo is None:
        raise SystemExit("--run-time must include a UTC offset or Z")
    if not settings.risico_vegetation_path:
        raise SystemExit("RISICO_VEGETATION_PATH is required")
    run_key = run_time.strftime("%Y%m%dT%H%M%SZ")
    static_directory = settings.data_root / "processed" / "static" / "default"
    land_cover_path = (
        settings.data_root
        / "interim"
        / "static"
        / "default"
        / "esa-worldcover.tif"
    )
    fuel_map = build_versioned_fuel_map(
        land_cover_path=land_cover_path,
        mapping_path=settings.risico_fuel_mapping_path,
        output_directory=static_directory / "fuel-map",
        water_mask_path=settings.risico_water_mask_path,
        urban_mask_path=settings.risico_urban_mask_path,
        bare_mask_path=settings.risico_bare_mask_path,
    )
    static = build_official_static_inputs(
        slope_path=static_directory / "slope_degrees.tif",
        aspect_path=static_directory / "aspect_degrees.tif",
        land_cover_path=land_cover_path,
        fuel_mapping_path=settings.risico_fuel_mapping_path,
        vegetation_path=settings.risico_vegetation_path,
        output_directory=static_directory / "official",
        derived_fuel_map_path=Path(fuel_map["output_path"]),
    )
    run_directory = settings.data_root / "processed" / "risico" / run_key
    output = run_directory / "outputs"
    ppf = prepare_ppf_input(
        static=static,
        output_directory=run_directory / "inputs" / "ppf",
        source_path=settings.risico_ppf_path,
    )
    weather = run_directory / "inputs" / "weather.nc"
    first_time = prepare_official_weather(
        Path(args.weather),
        weather,
        target_grid_path=land_cover_path,
        spatial_mode="engine_nearest",
    )
    config = write_official_config(
        static=static,
        ppf_path=ppf.path,
        state_prefix=resolve_state_prefix(
            data_root=settings.data_root,
            fuel_profile=str(fuel_map["profile"]),
            run_key=run_key,
            mode=settings.risico_warm_state_mode,
        ),
        output_directory=output,
        config_path=run_directory / "configuration.yml",
        output_variables=settings.risico_output_variables,
    )
    result = OfficialRisicoAdapter(settings).run(
        weather,
        output,
        run_time=min(run_time, first_time),
        config_path=config,
    )
    _print({"output_files": [str(path) for path in result.output_files]})


def rebuild_saved_risico_runs_command(args) -> None:
    """Replay saved weather through the current fuel map and republish all products."""
    if args.skip_publication and not args.skip_derived:
        raise SystemExit("--skip-publication requires --skip-derived")
    settings = get_risico_settings()
    static_directory = settings.data_root / "processed" / "static" / "default"
    land_cover_path = (
        settings.data_root
        / "interim"
        / "static"
        / "default"
        / "esa-worldcover.tif"
    )
    required_static = (
        land_cover_path,
        static_directory / "slope_degrees.tif",
        static_directory / "aspect_degrees.tif",
        settings.risico_fuel_mapping_path,
        settings.risico_vegetation_path,
    )
    missing = [str(path) for path in required_static if path is None or not path.exists()]
    if missing:
        raise SystemExit("Missing RISICO rebuild inputs: " + ", ".join(missing))

    fuel_map = build_versioned_fuel_map(
        land_cover_path=land_cover_path,
        mapping_path=settings.risico_fuel_mapping_path,
        output_directory=static_directory / "fuel-map",
        water_mask_path=settings.risico_water_mask_path,
        urban_mask_path=settings.risico_urban_mask_path,
        bare_mask_path=settings.risico_bare_mask_path,
    )
    boundary_features = load_adm1_features(settings)
    official = build_official_static_inputs(
        slope_path=static_directory / "slope_degrees.tif",
        aspect_path=static_directory / "aspect_degrees.tif",
        land_cover_path=land_cover_path,
        fuel_mapping_path=settings.risico_fuel_mapping_path,
        vegetation_path=settings.risico_vegetation_path,
        output_directory=static_directory / "official",
        boundary_features=boundary_features,
        derived_fuel_map_path=Path(fuel_map["output_path"]),
    )
    run_root = settings.data_root / "processed" / "risico"
    run_directories = sorted(
        path
        for path in run_root.iterdir()
        if path.is_dir() and (path / "inputs" / "weather.nc").exists()
    )
    requested_runs = set(args.run_key or [])
    if requested_runs:
        available_runs = {path.name for path in run_directories}
        missing_runs = sorted(requested_runs - available_runs)
        if missing_runs:
            raise SystemExit(
                "Unknown RISICO run key(s): "
                + ", ".join(missing_runs)
                + ". Available: "
                + ", ".join(sorted(available_runs))
            )
        run_directories = [
            path for path in run_directories if path.name in requested_runs
        ]
    rebuilt = []
    adapter = OfficialRisicoAdapter(settings)
    for run_directory in run_directories:
        run_time = datetime.strptime(
            run_directory.name, "%Y%m%dT%H%M%SZ"
        ).replace(tzinfo=timezone.utc)
        weather_path = run_directory / "inputs" / "weather.nc"
        rebuild_output = run_directory / "outputs-rebuild"
        rebuild_products = run_directory / "cnrs-products-rebuild"
        rebuild_config = run_directory / "configuration-rebuild.yml"
        state_prefix = resolve_state_prefix(
            data_root=settings.data_root,
            fuel_profile=str(fuel_map["profile"]),
            run_key=run_directory.name,
            mode=args.warm_state_mode or settings.risico_warm_state_mode,
        )
        ppf = prepare_ppf_input(
            static=official,
            output_directory=run_directory / "inputs" / "ppf",
            source_path=settings.risico_ppf_path,
        )
        for path in (rebuild_output, rebuild_products):
            if path.exists():
                shutil.rmtree(path)

        write_official_config(
            static=official,
            ppf_path=ppf.path,
            state_prefix=state_prefix,
            output_directory=rebuild_output,
            config_path=rebuild_config,
            output_variables=settings.risico_output_variables,
            model_version=settings.risico_model_version,
        )
        result = adapter.run(
            weather_path,
            rebuild_output,
            run_time=run_time,
            config_path=rebuild_config,
        )
        if args.skip_publication:
            published = ()
        else:
            published = publish_risico_outputs(
                output_files=result.output_files,
                run_time=run_time,
                settings=settings,
                boundary_features=boundary_features,
                fuel_map_path=Path(fuel_map["output_path"]),
                water_mask_path=(
                    settings.risico_water_mask_path
                    or static_directory / "jrc-permanent-water-mask.tif"
                ),
                portrayal_enhancements=True,
            )
        if args.skip_derived:
            derived = ()
        else:
            derived = publish_cnrs_fire_products(
                base_assets=published,
                run_time=run_time,
                output_directory=rebuild_products,
                settings=settings,
            )

        canonical_output = run_directory / "outputs"
        canonical_products = run_directory / "cnrs-products"
        if canonical_output.exists():
            shutil.rmtree(canonical_output)
        rebuild_output.replace(canonical_output)
        if not args.skip_derived:
            if canonical_products.exists():
                shutil.rmtree(canonical_products)
            rebuild_products.replace(canonical_products)
        write_official_config(
            static=official,
            ppf_path=ppf.path,
            state_prefix=state_prefix,
            output_directory=canonical_output,
            config_path=run_directory / "configuration.yml",
            output_variables=settings.risico_output_variables,
            model_version=settings.risico_model_version,
        )
        if rebuild_config.exists():
            rebuild_config.unlink()
        rebuilt.append(
            {
                "run_time": run_time.isoformat(),
                "warm_state_mode": args.warm_state_mode
                or settings.risico_warm_state_mode,
                "native_assets": len(published),
                "derived_assets": len(derived),
            }
        )

    invalidated_keys = _invalidate_raster_caches(settings)

    _print(
        {
            "status": "complete",
            "fuel_profile": fuel_map["profile"],
            "fuel_map": fuel_map["output_path"],
            "official_cells": official.cell_count,
            "rebuilt_runs": rebuilt,
            "invalidated_redis_keys": invalidated_keys,
            "cumulative_cache": str(
                settings.data_root / "derived" / "cumulative"
            ),
        }
    )


def normalize_run_command(args) -> None:
    run_time = datetime.fromisoformat(args.run_time.replace("Z", "+00:00"))
    if run_time.tzinfo is None:
        raise SystemExit("--run-time must include a UTC offset or Z")
    with xr.open_dataset(args.input) as source:
        normalized = normalize_weather_dataset(
            source,
            model_run_time=run_time,
            provider=args.provider,
            product=args.product,
        )
        normalized.to_netcdf(args.output)
        checks = validate_weather(normalized)
    _print({"output": args.output, "checks": checks})


def aggregate_run_command(args) -> None:
    feature_collection = json.loads(Path(args.areas).read_text(encoding="utf-8"))
    areas = [
        (
            str(feature.get("id") or feature.get("properties", {}).get(args.id_field)),
            shape(feature["geometry"]),
        )
        for feature in feature_collection.get("features", [])
    ]
    results = aggregate_raster(
        args.raster,
        areas,
        [float(value) for value in args.threshold],
    )
    _print([item.__dict__ for item in results])


def validate_run_command(args) -> None:
    with xr.open_dataset(args.input) as dataset:
        _print({"checks": validate_weather(dataset)})


def publish_run_command(args) -> None:
    source = Path(args.input)
    with rasterio.open(source):
        pass
    output = to_cog(source, args.name or source.stem)
    _print({"cog": str(output), "source": str(source)})


def quality_report_command(_args) -> None:
    _print(db.fetch_all(
        """
        SELECT DISTINCT ON (component) *
        FROM quality_reports ORDER BY component, generated_at DESC
        """
    ))


def validate_risico_products_command(args) -> None:
    _print(validate_risico_products(
        minimum_detections=args.minimum_detections,
        persist=not args.no_persist,
    ))


def ingest_ecmwf_command(args) -> None:
    run_time = None
    if args.run != "latest":
        run_time = datetime.fromisoformat(args.run.replace("Z", "+00:00"))
        if run_time.tzinfo is None:
            run_time = run_time.replace(tzinfo=timezone.utc)
        run_time = run_time.astimezone(timezone.utc)
    _print(EcmwfOpenWildfireAdapter(get_risico_settings()).retrieve(run_time))


def ingest_cima_risicolebanon_command(args) -> None:
    def parse_optional(value: str | None) -> datetime | None:
        if not value:
            return None
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise SystemExit("CIMA times must include a UTC offset or Z")
        return parsed.astimezone(timezone.utc)

    _print(
        ingest_cima_risicolebanon(
            get_risico_settings(),
            requested_run_time=parse_optional(args.run_time),
            valid_start=parse_optional(args.valid_start),
            valid_end=parse_optional(args.valid_end),
        )
    )


def execute_fire_product_command(args) -> None:
    product = get_product(args.product)
    mode = "historical" if args.historical else "manual"
    if product.key == FireProductKey.RISICO_LIBANO:
        task_name = "risico.ingest_cima_ippf"
        task_args = [args.run_time, args.valid_start, args.valid_end, mode]
    elif product.key in {
        FireProductKey.RISICOLEBANON,
        FireProductKey.RISICOLEBANON_LOCAL_PPF,
    }:
        if not args.run_time or not args.manifest:
            raise SystemExit(
                "RISICOLEBANON requires --run-time and --manifest"
            )
        task_name = "risico.run_risicolebanon"
        task_args = [args.run_time, args.manifest, mode]
    elif product.key == FireProductKey.RISICO_LIBANO_AGGR:
        task_name = "risico.aggregate_libano"
        task_args = [args.run_time, args.local_day, mode]
    else:
        task_name = "risico.aggregate_risicolebanon"
        task_args = [args.run_time, args.local_day, mode]
    task = celery_app.send_task(task_name, args=task_args)
    _print(
        {
            "status": "queued",
            "task_id": task.id,
            "product": product.public_dict(),
            "execution_mode": mode,
        }
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="CNRS Lebanon RISICO pipeline")
    commands = parser.add_subparsers(dest="command", required=True)

    command = commands.add_parser("inspect-repository")
    command.set_defaults(handler=inspect_repository)

    command = commands.add_parser("discover-har")
    command.add_argument("path")
    command.add_argument("--search", action="append")
    command.add_argument("--persist", action="store_true")
    command.add_argument("--output")
    command.set_defaults(handler=discover_har_command)

    command = commands.add_parser("discover-requests")
    command.add_argument("path")
    command.add_argument("--search", action="append")
    command.set_defaults(handler=discover_requests_command)

    command = commands.add_parser("discover-ogc")
    command.add_argument("--url", required=True)
    command.add_argument("--service", choices=["WMS", "WCS", "WFS"], default="WCS")
    command.add_argument("--search", action="append")
    command.set_defaults(handler=discover_ogc_command)

    command = commands.add_parser("observe-browser")
    command.add_argument("--profile", required=True)
    command.add_argument("--url", required=True)
    command.add_argument("--output", required=True)
    command.add_argument("--seconds", type=int, default=30)
    command.set_defaults(handler=observe_browser_command)

    command = commands.add_parser("list-layers")
    command.add_argument("--search", default="RISICO")
    command.set_defaults(handler=list_layers_command)

    command = commands.add_parser("ingest-ecmwf")
    command.add_argument("--run", default="latest")
    command.set_defaults(handler=ingest_ecmwf_command)

    for name, script in (
        ("ingest-gfs", "run_door_gfs.py"),
        ("ingest-gefs", "run_door_gefs.py"),
    ):
        command = commands.add_parser(name)
        command.add_argument("--run", default="latest")
        command.set_defaults(handler=lambda _args, script_name=script: run_existing_ingestion(script_name))

    command = commands.add_parser("ingest-firms")
    command.add_argument("--hours", type=int, default=24)
    command.add_argument("--source", action="append")
    command.set_defaults(handler=ingest_firms_command)

    command = commands.add_parser("prepare-static-data")
    command.set_defaults(handler=prepare_static_command)

    command = commands.add_parser("build-fuel-map")
    command.add_argument("--land-cover")
    command.add_argument("--mapping")
    command.add_argument("--output")
    command.add_argument("--water-mask")
    command.add_argument("--urban-mask")
    command.add_argument("--bare-mask")
    command.set_defaults(handler=build_fuel_map_command)

    command = commands.add_parser("validate-fuel-map")
    command.add_argument("--fuel-map", required=True)
    command.add_argument("--days", type=int, default=3650)
    command.add_argument("--output")
    command.set_defaults(handler=validate_fuel_map_command)

    command = commands.add_parser("calibrate-risico-ppf")
    command.add_argument("--pair-manifest")
    command.add_argument("--output")
    command.add_argument("--fuel-map")
    command.add_argument("--max-pairs", type=int, default=64)
    command.add_argument("--minimum-base-value", type=float, default=50.0)
    command.add_argument("--minimum-factor", type=float, default=0.25)
    command.add_argument("--maximum-factor", type=float, default=4.0)
    command.add_argument("--regularization-radius-cells", type=int, default=15)
    command.set_defaults(handler=calibrate_risico_ppf_command)

    command = commands.add_parser("cross-validate-risico-ppf")
    command.add_argument("--pair-manifest")
    command.add_argument("--output")
    command.add_argument("--fuel-map")
    command.add_argument("--max-pairs", type=int, default=64)
    command.add_argument("--minimum-base-value", type=float, default=50.0)
    command.add_argument("--minimum-factor", type=float, default=0.25)
    command.add_argument("--maximum-factor", type=float, default=4.0)
    command.add_argument("--regularization-radius-cells", type=int, default=15)
    command.set_defaults(handler=cross_validate_risico_ppf_command)

    command = commands.add_parser("run-risico")
    command.add_argument("--run-time", required=True)
    command.add_argument("--weather", required=True)
    command.set_defaults(handler=run_risico_command)

    command = commands.add_parser("rebuild-saved-risico-runs")
    command.add_argument(
        "--run-key",
        action="append",
        help="Replay only this YYYYMMDDTHHMMSSZ run; repeat for multiple runs.",
    )
    command.add_argument(
        "--skip-derived",
        action="store_true",
        help="Rebuild run-specific native outputs without redundant derived products.",
    )
    command.add_argument(
        "--skip-publication",
        action="store_true",
        help="Replay native model outputs only; preserve existing published COGs.",
    )
    command.add_argument(
        "--warm-state-mode",
        choices=("cold_start", "forecast_chain_experimental"),
        help=(
            "Override initialization. Forecast chaining is experimental and "
            "must pass CIMA parity validation before publication."
        ),
    )
    command.set_defaults(handler=rebuild_saved_risico_runs_command)

    command = commands.add_parser("normalize-run")
    command.add_argument("--input", required=True)
    command.add_argument("--output", required=True)
    command.add_argument("--provider", required=True)
    command.add_argument("--product", required=True)
    command.add_argument("--run-time", required=True)
    command.set_defaults(handler=normalize_run_command)

    command = commands.add_parser("aggregate-risico")
    command.add_argument("--raster", required=True)
    command.add_argument("--areas", required=True)
    command.add_argument("--id-field", default="id")
    command.add_argument("--threshold", action="append", required=True)
    command.set_defaults(handler=aggregate_run_command)

    command = commands.add_parser("validate-run")
    command.add_argument("--input", required=True)
    command.set_defaults(handler=validate_run_command)

    command = commands.add_parser("publish-run")
    command.add_argument("--input", required=True)
    command.add_argument("--name")
    command.set_defaults(handler=publish_run_command)

    command = commands.add_parser("quality-report")
    command.set_defaults(handler=quality_report_command)

    command = commands.add_parser("validate-risico-products")
    command.add_argument("--minimum-detections", type=int, default=30)
    command.add_argument("--no-persist", action="store_true")
    command.set_defaults(handler=validate_risico_products_command)

    command = commands.add_parser("ingest-cima-risicolebanon")
    command.add_argument("--run-time")
    command.add_argument("--valid-start")
    command.add_argument("--valid-end")
    command.set_defaults(handler=ingest_cima_risicolebanon_command)

    command = commands.add_parser("execute-fire-product")
    command.add_argument("--product", required=True, choices=[item.value for item in FireProductKey])
    command.add_argument("--run-time")
    command.add_argument("--valid-start")
    command.add_argument("--valid-end")
    command.add_argument("--local-day")
    command.add_argument("--manifest")
    command.add_argument("--historical", action="store_true")
    command.set_defaults(handler=execute_fire_product_command)

    command = commands.add_parser("audit-risico-parity")
    command.add_argument("--run-time", required=True)
    command.add_argument("--valid-time", required=True)
    command.add_argument("--reference")
    command.add_argument("--difference-output")
    command.set_defaults(handler=audit_risico_parity_command)

    command = commands.add_parser("audit-risico-libano-parity")
    command.add_argument("--run-time", required=True)
    command.add_argument("--cima-run-time")
    command.add_argument("--local-run-time")
    command.add_argument("--valid-time", required=True)
    command.add_argument("--difference-output")
    command.set_defaults(handler=audit_risico_libano_parity_command)

    command = commands.add_parser("republish-risico-native")
    command.add_argument("--run-key", action="append")
    command.add_argument("--variable", action="append")
    command.add_argument("--valid-time", action="append")
    command.set_defaults(handler=republish_risico_native_command)

    command = commands.add_parser("synchronize-risico-checksums")
    command.set_defaults(handler=synchronize_risico_checksums_command)

    command = commands.add_parser("small-e2e")
    command.add_argument("--output", default="./data/test-risico")
    command.set_defaults(handler=lambda args: _print(run_small_lebanon_test(Path(args.output))))
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.handler(args)


if __name__ == "__main__":
    main()
