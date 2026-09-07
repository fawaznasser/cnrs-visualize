from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
import xarray as xr
from psycopg.types.json import Json
from rasterio.transform import rowcol
from shapely.geometry import Point, shape
from shapely.ops import unary_union

from app import db
from app.risico.config import get_risico_settings
from app.risico.firms import FireDetection, cluster_detections
from app.risico.storage import sha256_file


CORE_REQUIRED_PRODUCTS = {
    "RISICO LIBANO": ("IPPF", 0.0, None),
    "RISICO LIBANO AGGR": ("GEN-PERC75-V", 0.0, None),
    "RISICOLEBANON": ("V", 0.0, None),
    "RISICOLEBANON_AGGR": ("CAZA__P75_MEAN_V", 0.0, None),
}

CORE_PRODUCT_KEYS = {
    "risico-libano": "RISICO LIBANO",
    "risico-libano-aggr": "RISICO LIBANO AGGR",
    "risicolebanon": "RISICOLEBANON",
    "risicolebanon-aggr": "RISICOLEBANON_AGGR",
}

PRODUCT_FRESHNESS_LIMITS_HOURS = {
    "risico-libano": (36, 72),
    "risico-libano-aggr": (36, 72),
    "risicolebanon": (18, 36),
    "risicolebanon-aggr": (36, 72),
}

SUPPORTING_PRODUCTS = {
    "RISICO Local Dead Fine Fuel Moisture": ("dffm", 0.0, 100.0),
    "RISICO Local Meteorological Fire Danger": ("meteoIndex2", 0.0, 100.0),
    "RISICO Local Potential Fireline Intensity": ("I", 0.0, None),
    "RISICO Local PPF-Adjusted Rate of Spread": ("VPPF", 0.0, None),
    "RISICOLEBANON Local PPF Reconstruction": ("IPPF", 0.0, None),
    "RISICO Local Wind-Topography Effect": ("W", 0.0, 7.0),
    "RISICO Lebanon Daily Persistent DFMC": ("dffm_daily_persistent", 0.0, 100.0),
    "RISICO Lebanon Daily Persistent FLI": ("I_daily_persistent", 0.0, None),
    "RISICO Lebanon Daily Persistent ROS": ("V_daily_persistent", 0.0, None),
    "RISICO Lebanon Daily Persistent Wind-Topography Effect": (
        "W_daily_persistent",
        0.0,
        7.0,
    ),
}

KNOWN_PRODUCTS = {**CORE_REQUIRED_PRODUCTS, **SUPPORTING_PRODUCTS}

MULTIVARIABLE_CONSTRAINTS = {
    "RISICOLEBANON": {
        "dffm": (0.0, 100.0),
        "DFFM_MEAN": (0.0, 100.0),
        "DFFM_P50": (0.0, 100.0),
        "I": (0.0, None),
        "V": (0.0, None),
        "V_MEAN": (0.0, None),
        "V_P50": (0.0, None),
        "W": (0.0, 7.0),
    },
}


def _asset_constraint(product: str, variable_key: str) -> tuple[float, float | None] | None:
    if product in MULTIVARIABLE_CONSTRAINTS:
        return MULTIVARIABLE_CONSTRAINTS[product].get(variable_key)
    if product == "RISICOLEBANON_AGGR" and variable_key.endswith(
        ("__MEAN_V", "__P50_MEAN_V", "__P75_MEAN_V", "__P90_MEAN_V")
    ):
        return 0.0, None
    if product == "RISICO LIBANO AGGR" and variable_key.endswith(
        "GEN-PERC75-V"
    ):
        return 0.0, None
    definition = KNOWN_PRODUCTS.get(product)
    if definition is None or variable_key != definition[0]:
        return None
    return definition[1], definition[2]


def _is_required_variable(product: str, variable_key: str) -> bool:
    definition = CORE_REQUIRED_PRODUCTS.get(product)
    if definition is None:
        return False
    expected = definition[0]
    if variable_key == expected:
        return True
    return product == "RISICO LIBANO AGGR" and variable_key.endswith(
        f"__{expected}"
    )


def _is_local_model_grid(product: str) -> bool:
    return product == "RISICOLEBANON" or product.startswith(
        ("RISICO Local", "RISICOLEBANON Local")
    )


def _check(name: str, status: str, message: str, **details: Any) -> dict:
    return {
        "name": name,
        "status": status,
        "message": message,
        "details": details,
    }


def _asset_path(uri: str) -> Path:
    if not uri.startswith("file://"):
        raise ValueError(f"Only local COG assets can be validated, got {uri}")
    return Path(uri.removeprefix("file://"))


def _overall_status(checks: list[dict]) -> str:
    statuses = {check["status"] for check in checks}
    if "red" in statuses:
        return "red"
    if "yellow" in statuses:
        return "yellow"
    if statuses == {"grey"}:
        return "grey"
    return "green"


def _core_product_freshness_check(
    latest_runs: list[dict],
    *,
    now: datetime,
) -> dict:
    by_key = {row["product_key"]: row for row in latest_runs}
    products = []
    overall = "green"
    for key, title in CORE_PRODUCT_KEYS.items():
        row = by_key.get(key)
        source_time = row.get("model_run_time") if row else None
        if source_time is None:
            status = "red"
            age_hours = None
        else:
            age_hours = max(0.0, (now - source_time).total_seconds() / 3600.0)
            yellow_hours, red_hours = PRODUCT_FRESHNESS_LIMITS_HOURS[key]
            status = (
                "green"
                if age_hours <= yellow_hours
                else "yellow"
                if age_hours <= red_hours
                else "red"
            )
        if status == "red":
            overall = "red"
        elif status == "yellow" and overall == "green":
            overall = "yellow"
        products.append(
            {
                "product_key": key,
                "product": title,
                "status": status,
                "model_run_time": source_time.isoformat() if source_time else None,
                "age_hours": round(age_hours, 2) if age_hours is not None else None,
            }
        )
    return _check(
        "core_product_freshness",
        overall,
        "Core products are within their operational freshness windows"
        if overall == "green"
        else "One or more core products are stale or unavailable",
        products=products,
        basis="model_run_time",
    )


def _local_scientific_configuration_check(settings) -> dict:
    issues = []
    if settings.risico_warm_state_mode == "cold_start":
        issues.append(
            "dead-fuel moisture state is cold-started instead of carried between cycles"
        )
    else:
        issues.append(
            "forecast-chain state continuity is experimental and not validated against observations"
        )
    if settings.risico_ppf_path is None or not settings.risico_ppf_path.is_file():
        issues.append("PPF uses neutral unity coefficients")
    if settings.risico_profile != "operational_validated":
        issues.append(f"fuel/model profile is {settings.risico_profile!r}")
    return _check(
        "local_scientific_configuration",
        "yellow" if issues else "green",
        "Local configuration still requires scientific calibration"
        if issues
        else "Local configuration is marked operationally validated",
        issues=issues,
        warm_state_mode=settings.risico_warm_state_mode,
        ppf_path=str(settings.risico_ppf_path) if settings.risico_ppf_path else None,
        profile=settings.risico_profile,
    )


def _grid_signature(source: rasterio.io.DatasetReader) -> tuple:
    return (
        source.width,
        source.height,
        tuple(round(value, 10) for value in source.transform[:6]),
    )


def _timeline_failures(
    by_product: dict[str, list[dict]],
    *,
    expected_interval_hours: int = 3,
) -> list[dict]:
    failures = []
    for product, product_assets in by_product.items():
        if not _is_local_model_grid(product):
            continue
        by_run: dict[datetime, set[datetime]] = defaultdict(set)
        for asset in product_assets:
            model_run_time = asset.get("model_run_time")
            if model_run_time is not None:
                by_run[model_run_time].add(asset["time"])
        for model_run_time, run_times in sorted(by_run.items()):
            times = sorted(run_times)
            gaps = [
                int((later - earlier).total_seconds() // 3600)
                for earlier, later in zip(times, times[1:])
                if int((later - earlier).total_seconds() // 3600)
                != expected_interval_hours
            ]
            if gaps:
                failures.append(
                    {
                        "product": product,
                        "model_run_time": model_run_time.isoformat(),
                        "unexpected_gap_hours": gaps[:20],
                    }
                )
    return failures


def _sample_fireline(asset: dict, longitude: float, latitude: float) -> float | None:
    path = _asset_path(asset["uri"])
    with rasterio.open(path) as source:
        row, column = rowcol(source.transform, longitude, latitude)
        if row < 0 or column < 0 or row >= source.height or column >= source.width:
            return None
        value = float(source.read(1, window=((row, row + 1), (column, column + 1)))[0, 0])
        if value == source.nodata or not np.isfinite(value):
            return None
        return value


def _confidence_is_usable(value: str | None) -> bool:
    if value is None or not str(value).strip():
        return True
    normalized = str(value).strip().lower()
    if normalized in {"l", "low"}:
        return False
    if normalized in {"n", "nominal", "h", "high"}:
        return True
    try:
        return float(normalized) >= 30.0
    except ValueError:
        return True


def _load_lebanon_boundary():
    settings = get_risico_settings()
    boundary_path = settings.data_root / "raw" / "boundaries" / "geoBoundaries-LBN-ADM1.geojson"
    payload = json.loads(boundary_path.read_text(encoding="utf-8"))
    geometries = [shape(feature["geometry"]) for feature in payload.get("features", [])]
    if not geometries:
        raise ValueError(f"Lebanon boundary has no geometries: {boundary_path}")
    return unary_union(geometries), boundary_path


def _independent_incidents(detections: list[dict]) -> list[dict]:
    settings = get_risico_settings()
    fire_detections = [
        FireDetection(
            latitude=detection["latitude"],
            longitude=detection["longitude"],
            acquired_at=detection["acquired_at"],
            satellite=detection["satellite"],
            confidence=detection["confidence"],
            fire_radiative_power=detection["fire_radiative_power"],
            day_night=detection["day_night"],
            source=detection["source"],
            raw_properties=detection["raw_properties"],
        )
        for detection in detections
    ]
    clusters = cluster_detections(
        fire_detections,
        distance_km=settings.firms_cluster_distance_km,
        hours=settings.firms_cluster_hours,
    )
    incidents = []
    for cluster in clusters:
        first = min(cluster, key=lambda item: item.acquired_at)
        incidents.append(
            {
                "acquired_at": first.acquired_at,
                "longitude": sum(item.longitude for item in cluster) / len(cluster),
                "latitude": sum(item.latitude for item in cluster) / len(cluster),
                "source": "+".join(sorted({item.source for item in cluster})),
                "detection_count": len(cluster),
            }
        )
    return incidents


def _sample_archived_fireline(
    fields: list[dict],
    detections: list[dict],
) -> list[dict]:
    cache: dict[tuple[str, datetime], tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    samples = []
    for detection in detections:
        candidates = [
            field
            for field in fields
            if abs((field["valid_time"] - detection["acquired_at"]).total_seconds()) <= 90 * 60
        ]
        for field in candidates:
            path = _asset_path(field["asset_uri"])
            cache_key = (str(path), field["valid_time"])
            if cache_key not in cache:
                with xr.open_dataset(path) as source:
                    time_value = np.datetime64(field["valid_time"].replace(tzinfo=None))
                    layer = source[field["variable_name"]].sel(time=time_value, method="nearest")
                    cache[cache_key] = (
                        np.asarray(layer.values, dtype="float32"),
                        np.asarray(layer["latitude"].values, dtype="float64"),
                        np.asarray(layer["longitude"].values, dtype="float64"),
                    )
            values, latitudes, longitudes = cache[cache_key]
            row = int(np.abs(latitudes - detection["latitude"]).argmin())
            column = int(np.abs(longitudes - detection["longitude"]).argmin())
            value = float(values[row, column])
            valid = values[np.isfinite(values) & (values > -9990)]
            if not np.isfinite(value) or value <= -9990 or valid.size == 0:
                value = None
                percentile = None
            else:
                percentile = float(np.mean(valid <= value) * 100.0)
            samples.append(
                {
                    "acquired_at": detection["acquired_at"].isoformat(),
                    "source": detection["source"],
                    "model_run_time": field["model_run_time"].isoformat(),
                    "valid_time": field["valid_time"].isoformat(),
                    "lead_time_hours": field["lead_time_hours"],
                    "fireline_intensity_kw_m": value,
                    "within_field_percentile": percentile,
                }
            )
    return samples


def validate_risico_products(*, minimum_detections: int = 30, persist: bool = True) -> dict:
    settings = get_risico_settings()
    assets = db.fetch_all(
        """
        SELECT d.name AS dataset_name, a.variable_key, a.time, a.uri, a.checksum,
               a.model_run_time
        FROM dataset_assets a
        JOIN datasets d ON d.id = a.dataset_id
        WHERE d.name ILIKE 'RISICO%%'
        ORDER BY d.name, a.time
        """
    )
    checks: list[dict] = []
    by_product: dict[str, list[dict]] = defaultdict(list)
    for asset in assets:
        by_product[asset["dataset_name"]].append(asset)

    missing_products = sorted(
        product
        for product, (variable_key, _, _) in CORE_REQUIRED_PRODUCTS.items()
        if not any(
            _is_required_variable(product, asset["variable_key"])
            for asset in by_product.get(product, [])
        )
    )
    checks.append(
        _check(
            "required_products",
            "red" if missing_products else "green",
            "All required RISICO products are published" if not missing_products else "Required RISICO products are missing",
            missing=missing_products,
            published=len(set(by_product) & set(CORE_REQUIRED_PRODUCTS)),
            required=len(CORE_REQUIRED_PRODUCTS),
        )
    )

    latest_runs = db.fetch_all(
        """
        SELECT DISTINCT ON (product_key)
               product_key, model_run_time, completed_at, status, quality_status
        FROM wildfire_product_runs
        WHERE product_key = ANY(%(product_keys)s)
          AND status = 'complete'
        ORDER BY product_key, model_run_time DESC, completed_at DESC
        """,
        {"product_keys": list(CORE_PRODUCT_KEYS)},
    )
    checks.append(
        _core_product_freshness_check(
            latest_runs,
            now=datetime.now(timezone.utc),
        )
    )
    checks.append(_local_scientific_configuration_check(settings))

    corrupt: list[str] = []
    checksum_failures: list[str] = []
    range_failures: list[dict] = []
    grid_by_run_and_time: dict[
        tuple[datetime, datetime], dict[tuple, list[str]]
    ] = defaultdict(lambda: defaultdict(list))
    valid_assets = 0
    for product, product_assets in by_product.items():
        if product not in KNOWN_PRODUCTS and product not in MULTIVARIABLE_CONSTRAINTS:
            continue
        for asset in product_assets:
            path = _asset_path(asset["uri"])
            try:
                constraint = _asset_constraint(product, asset["variable_key"])
                if constraint is None:
                    raise ValueError(
                        f"unexpected variable key {asset['variable_key']} for {product}"
                    )
                minimum, maximum = constraint
                if not path.exists():
                    raise FileNotFoundError(path)
                if asset["checksum"] and sha256_file(path) != asset["checksum"]:
                    checksum_failures.append(str(path))
                with rasterio.open(path) as source:
                    if source.crs is None or source.crs.to_epsg() != 4326:
                        raise ValueError(f"unexpected CRS {source.crs}")
                    values = source.read(1, masked=True).compressed()
                    if values.size == 0:
                        raise ValueError("no valid pixels")
                    actual_min = float(np.min(values))
                    actual_max = float(np.max(values))
                    invalid = actual_min < minimum or (maximum is not None and actual_max > maximum)
                    if invalid:
                        range_failures.append(
                            {
                                "product": product,
                                "time": asset["time"].isoformat(),
                                "minimum": actual_min,
                                "maximum": actual_max,
                                "expected": [minimum, maximum],
                            }
                        )
                    if _is_local_model_grid(product):
                        model_run_time = asset.get("model_run_time")
                        if model_run_time is not None:
                            signature = _grid_signature(source)
                            grid_by_run_and_time[
                                (model_run_time, asset["time"])
                            ][signature].append(
                                f"{product}:{asset['variable_key']}"
                            )
                valid_assets += 1
            except Exception as exc:  # Report every bad asset instead of aborting QA.
                corrupt.append(f"{path}: {exc}")

    checks.append(
        _check(
            "raster_integrity",
            "red" if corrupt else "green",
            f"{valid_assets} raster assets open correctly" if not corrupt else "One or more raster assets failed validation",
            corrupt_count=len(corrupt),
            examples=corrupt[:10],
        )
    )
    checks.append(
        _check(
            "checksum_integrity",
            "red" if checksum_failures else "green",
            "All stored checksums match the COG files" if not checksum_failures else "COG checksum mismatches detected",
            mismatch_count=len(checksum_failures),
            examples=checksum_failures[:10],
        )
    )
    checks.append(
        _check(
            "physical_ranges",
            "red" if range_failures else "green",
            "All values satisfy configured physical constraints" if not range_failures else "Values outside configured physical constraints detected",
            failure_count=len(range_failures),
            examples=range_failures[:10],
        )
    )

    misaligned_frames = [
        {
            "model_run_time": model_run_time.isoformat(),
            "valid_time": valid_time.isoformat(),
            "grid_count": len(grids),
            "grids": [
                {
                    "signature": list(signature),
                    "assets": sorted(set(labels)),
                }
                for signature, labels in sorted(grids.items())
            ],
        }
        for (model_run_time, valid_time), grids in grid_by_run_and_time.items()
        if len(grids) > 1
    ]
    checks.append(
        _check(
            "cross_product_grid_alignment",
            "red" if misaligned_frames else "green",
            (
                "All local products share one grid within each model run"
                if not misaligned_frames
                else "Local products use different grids within the same model run"
            ),
            misaligned_frames=misaligned_frames[:20],
        )
    )

    timeline_failures = _timeline_failures(by_product)
    checks.append(
        _check(
            "three_hour_timeline",
            "yellow" if timeline_failures else "green",
            "Local forecast products form a continuous three-hour timeline" if not timeline_failures else "Unexpected local forecast gaps detected",
            failures=timeline_failures,
        )
    )

    detections = db.fetch_all(
        """
        SELECT acquired_at, ST_X(geom) AS longitude, ST_Y(geom) AS latitude,
               source, satellite, confidence, fire_radiative_power, day_night,
               raw_properties
        FROM fire_detections
        ORDER BY acquired_at
        """
    )
    usable_detections = [
        detection
        for detection in detections
        if _confidence_is_usable(detection["confidence"])
        and str(detection["raw_properties"].get("type", "0")) in {"", "0"}
    ]
    boundary, boundary_path = _load_lebanon_boundary()
    lebanon_detections = [
        detection
        for detection in usable_detections
        if boundary.covers(Point(detection["longitude"], detection["latitude"]))
    ]
    incidents = _independent_incidents(lebanon_detections)
    fireline_assets = [
        asset
        for product in ("RISICOLEBANON", "RISICO Local Potential Fireline Intensity")
        for asset in by_product.get(product, [])
        if asset["variable_key"] == "I"
    ]
    sampled = []
    for detection in incidents:
        candidates = [
            asset
            for asset in fireline_assets
            if abs((asset["time"] - detection["acquired_at"]).total_seconds()) <= 3 * 3600
        ]
        if not candidates:
            continue
        asset = min(candidates, key=lambda item: abs(item["time"] - detection["acquired_at"]))
        value = _sample_fireline(asset, detection["longitude"], detection["latitude"])
        sampled.append(
            {
                "acquired_at": detection["acquired_at"].isoformat(),
                "source": detection["source"],
                "fireline_time": asset["time"].isoformat(),
                "fireline_intensity_kw_m": value,
            }
        )
    observation_status = "yellow"
    checks.append(
        _check(
            "independent_fire_observations",
            observation_status,
            (
                "Independent fire samples are available, but case-only sampling is not a skill score"
                if len(sampled) >= minimum_detections
                else "Insufficient independent fire detections for a defensible skill score"
            ),
            available_detections=len(detections),
            quality_filtered_detections=len(usable_detections),
            lebanon_detections=len(lebanon_detections),
            independent_incidents=len(incidents),
            boundary_source=str(boundary_path),
            sampled_detections=len(sampled),
            minimum_required=minimum_detections,
            samples=sampled[:20],
        )
    )

    archived_fields = db.fetch_all(
        """
        SELECT model_run_time, valid_time, lead_time_hours, variable_name, asset_uri
        FROM forecast_fields
        WHERE source_provider = 'CNRS Lebanon'
          AND source_product = 'RISICO-2023 Local Research'
          AND variable_name = 'I'
        ORDER BY model_run_time, valid_time
        """
    )
    lead_samples = _sample_archived_fireline(archived_fields, incidents)
    lead_summary = []
    for lead_time in sorted({sample["lead_time_hours"] for sample in lead_samples}):
        values = [
            sample["fireline_intensity_kw_m"]
            for sample in lead_samples
            if sample["lead_time_hours"] == lead_time
            and sample["fireline_intensity_kw_m"] is not None
        ]
        percentiles = [
            sample["within_field_percentile"]
            for sample in lead_samples
            if sample["lead_time_hours"] == lead_time
            and sample["within_field_percentile"] is not None
        ]
        lead_summary.append(
            {
                "lead_time_hours": lead_time,
                "sample_count": len(values),
                "median_fireline_intensity_kw_m": float(np.median(values)) if values else None,
                "hit_rate_at_86_kw_m": float(np.mean(np.asarray(values) >= 86)) if values else None,
                "hit_rate_at_345_kw_m": float(np.mean(np.asarray(values) >= 345)) if values else None,
                "median_within_field_percentile": float(np.median(percentiles)) if percentiles else None,
            }
        )
    checks.append(
        _check(
            "lead_time_fire_detection_diagnostic",
            "yellow",
            "Preliminary case-only diagnostic; non-fire controls and more incidents are required for skill scores",
            summaries=lead_summary,
            samples=lead_samples[:50],
        )
    )
    checks.append(
        _check(
            "local_calibration",
            "yellow",
            "Fuel crosswalk and warning thresholds still require Lebanese field and incident validation",
            required_evidence=[
                "historical fire perimeters or incident locations",
                "local fuel-model survey",
                "reviewed summer/winter PPF coefficients in engine cell order",
                "station weather comparison",
                "seasonal hindcast covering fire and non-fire days",
                "numeric IPPF and GEN-PERC75-V parity rasters from the same CIMA run",
            ],
        )
    )

    status = _overall_status(checks)
    times = [asset["time"] for asset in assets if asset["time"] is not None]
    report = {
        "component": "CNRS Lebanon:RISICO scientific validation",
        "status": status,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "first_product_time": min(times).isoformat() if times else None,
        "last_product_time": max(times).isoformat() if times else None,
        "asset_count": len(assets),
        "checks": checks,
        "interpretation": (
            "Structurally valid, but not yet scientifically calibrated for official warning decisions."
            if status == "yellow"
            else "Validation failed; inspect red checks before operational use."
            if status == "red"
            else "Validation checks passed."
        ),
    }
    if persist:
        db.execute(
            """
            INSERT INTO quality_reports (
                component, status, last_source_time, missing_timestep_count,
                corrupt_file_count, published_product_count, checks, details
            ) VALUES (
                %(component)s, %(status)s, %(last_time)s, %(missing)s,
                %(corrupt)s, %(published)s, %(checks)s, %(details)s
            )
            """,
            {
                "component": report["component"],
                "status": status,
                "last_time": max(times) if times else None,
                "missing": sum(
                    len(item["details"].get("failures", []))
                    for item in checks
                    if item["name"] == "three_hour_timeline"
                ),
                "corrupt": len(corrupt) + len(checksum_failures),
                "published": len(assets),
                "checks": Json(checks),
                "details": Json(
                    {
                        "interpretation": report["interpretation"],
                        "first_product_time": report["first_product_time"],
                        "minimum_detection_sample": minimum_detections,
                    }
                ),
            },
        )
    return report
