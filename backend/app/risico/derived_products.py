from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import rasterio
import requests
import yaml
from rasterio.features import geometry_mask, rasterize
from shapely.geometry import shape

from app.risico.publication import (
    LOCAL_RISICOLEBANON_DATASET_ID_SEED,
    PublishedRisicoAsset,
    publish_computed_raster,
)
from app.risico.portrayal import (
    dewetra_rate_of_spread_style,
    fireline_intensity_style,
    fuel_moisture_style,
    rate_of_spread_style,
    wind_topography_style,
)


BASE_VARIABLES = {"dffm", "V", "I", "meteoIndex2"}
NATIVE_VARIABLES = {"dffm", "V", "I", "W"}

DERIVED_DEFINITIONS = {
    "cnrs_fire_danger": {
        "dataset_name": "CNRS Lebanon Fire Danger",
        "display_name": "CNRS Fire Danger Index",
        "slug": "cnrs-fire-danger",
        "units": "index",
        "rescale": [0, 100],
        "colormap": "inferno",
        "time_step_seconds": 10800,
        "notes": "Hourly CNRS research fire-danger composite derived from RISICO-2023. Not an official DEWETRA or civil-protection warning product.",
    },
    "cnrs_fire_class": {
        "dataset_name": "CNRS Lebanon Operational Fire Danger Class",
        "display_name": "CNRS Operational Fire Danger Class",
        "slug": "cnrs-fire-class",
        "units": "class",
        "rescale": [1, 5],
        "colormap": "inferno",
        "class_breaks": [1, 2, 3, 4, 5],
        "class_labels": ["Low", "Moderate", "High", "Very high", "Extreme"],
        "time_step_seconds": 10800,
        "notes": "Five-class CNRS research interpretation of the local fire-danger index. Thresholds require field validation before warning use.",
    },
    "cnrs_fire_governorate": {
        "dataset_name": "CNRS Lebanon Governorate Fire Danger",
        "display_name": "Governorate Fire Danger (P90)",
        "slug": "cnrs-fire-governorate",
        "units": "index",
        "rescale": [0, 100],
        "colormap": "inferno",
        "time_step_seconds": 10800,
        "notes": "Governorate-level 90th-percentile CNRS fire danger rasterized from public-domain geoBoundaries ADM1 polygons.",
    },
    "cnrs_fire_daily_max": {
        "dataset_name": "CNRS Lebanon Daily Maximum Fire Danger",
        "display_name": "Lebanon Daily Maximum Fire Danger",
        "slug": "cnrs-fire-daily-max",
        "units": "index",
        "rescale": [0, 100],
        "colormap": "inferno",
        "time_step_seconds": 86400,
        "notes": "Maximum hourly CNRS fire-danger value for each Asia/Beirut local calendar day. Research product; not an official warning layer.",
    },
}

PERSISTENCE_DEFINITIONS = {
    "dffm": {
        "dataset_name": "RISICO Lebanon Daily Persistent DFMC",
        "display_name": "Daily Persistent Dead Fine Fuel Moisture",
        "slug": "risico-daily-persistent-dfmc",
        "units": "%",
        **fuel_moisture_style(60),
        "time_step_seconds": 86400,
        "notes": "Legacy CNRS quarter-tail DFMC research summary: mean of values at or below the pixel-wise 25th percentile. This is not the native DEWETRA DFFM P50 product and must not be used as a substitute for it.",
    },
    "V": {
        "dataset_name": "RISICO Lebanon Daily Persistent ROS",
        "display_name": "Daily Persistent Potential Rate of Spread",
        "slug": "risico-daily-persistent-ros",
        "units": "m/h",
        **rate_of_spread_style(300),
        "time_step_seconds": 86400,
        "notes": "Legacy CNRS quarter-tail ROS research summary: mean of values at or above the pixel-wise 75th percentile. This is not the native DEWETRA V P50 product or the administrative AGGR product.",
    },
    "I": {
        "dataset_name": "RISICO Lebanon Daily Persistent FLI",
        "display_name": "Daily Persistent Potential Fire-Line Intensity",
        "slug": "risico-daily-persistent-fli",
        "units": "kW/m",
        **fireline_intensity_style(),
        "time_step_seconds": 86400,
        "notes": "Legacy CNRS quarter-tail FLI research summary: mean of values at or above the pixel-wise 75th percentile. This is a supporting research layer, not a native DEWETRA product.",
    },
    "W": {
        "dataset_name": "RISICO Lebanon Daily Persistent Wind-Topography Effect",
        "display_name": "Daily Persistent Wind-Topography Effect",
        "slug": "risico-daily-persistent-wind-topography",
        "units": "index",
        **wind_topography_style(),
        "time_step_seconds": 86400,
        "notes": "Legacy CNRS quarter-tail wind-topography research summary: mean of values at or above the pixel-wise 75th percentile. This is a supporting research layer, not a native DEWETRA product.",
    },
}

DAILY_NATIVE_DEFINITIONS = {
    "DFFM_P50": {
        "dataset_name": "RISICOLEBANON",
        "dataset_id_seed": LOCAL_RISICOLEBANON_DATASET_ID_SEED,
        "display_name": "Fine Fuel Moisture Content (P50)",
        "slug": "risicolebanon-dffm-p50",
        "units": "%",
        **fuel_moisture_style(60),
        "time_step_seconds": 86400,
        "dataset_time_step_seconds": 10800,
        "notes": (
            "Daily local RISICO fine-fuel moisture summary: mean of the four "
            "driest tri-hourly frames in a complete UTC day."
        ),
    },
    "DFFM_MEAN": {
        "dataset_name": "RISICOLEBANON",
        "dataset_id_seed": LOCAL_RISICOLEBANON_DATASET_ID_SEED,
        "display_name": "Fine Fuel Moisture Content (MEAN)",
        "slug": "risicolebanon-dffm-mean",
        "units": "%",
        **fuel_moisture_style(60),
        "time_step_seconds": 86400,
        "dataset_time_step_seconds": 10800,
        "notes": (
            "Daily local RISICO fine-fuel moisture summary: mean of all eight "
            "tri-hourly frames in a complete UTC day."
        ),
    },
    "V_P50": {
        "dataset_name": "RISICOLEBANON",
        "dataset_id_seed": LOCAL_RISICOLEBANON_DATASET_ID_SEED,
        "display_name": "Rate of Spread (P50)",
        "slug": "risicolebanon-v-p50",
        "units": "m/h",
        **dewetra_rate_of_spread_style(),
        "time_step_seconds": 86400,
        "dataset_time_step_seconds": 10800,
        "notes": (
            "Daily local RISICO rate-of-spread summary: mean of the four highest "
            "tri-hourly frames in a complete UTC day."
        ),
    },
    "V_MEAN": {
        "dataset_name": "RISICOLEBANON",
        "dataset_id_seed": LOCAL_RISICOLEBANON_DATASET_ID_SEED,
        "display_name": "Rate of Spread (MEAN)",
        "slug": "risicolebanon-v-mean",
        "units": "m/h",
        **dewetra_rate_of_spread_style(),
        "time_step_seconds": 86400,
        "dataset_time_step_seconds": 10800,
        "notes": (
            "Daily local RISICO rate-of-spread summary: mean of all eight "
            "tri-hourly frames in a complete UTC day."
        ),
    },
}


def load_calibration(path: Path) -> dict:
    calibration = yaml.safe_load(path.read_text(encoding="utf-8"))
    weights = calibration.get("weights", {})
    if not weights or not np.isclose(sum(float(value) for value in weights.values()), 1.0):
        raise ValueError("CNRS fire calibration weights must sum to 1")
    if len(calibration.get("class_breaks", [])) != 4:
        raise ValueError("CNRS fire calibration must define four class breaks")
    return calibration


def calculate_fire_danger(
    dffm: np.ndarray,
    rate_of_spread: np.ndarray,
    fireline_intensity: np.ndarray,
    meteorological_index: np.ndarray,
    calibration: dict,
) -> np.ndarray:
    normal = calibration["normalization"]
    weights = calibration["weights"]
    wet = float(normal["dffm_wet_percent"])
    dry = float(normal["dffm_dry_percent"])
    fuel_dryness = np.clip((wet - dffm) / (wet - dry), 0, 1)
    spread = np.clip(
        np.log1p(np.maximum(rate_of_spread, 0))
        / np.log1p(float(normal["rate_of_spread_reference_m_h"])),
        0,
        1,
    )
    intensity = np.clip(
        np.log1p(np.maximum(fireline_intensity, 0))
        / np.log1p(float(normal["fireline_intensity_reference_kw_m"])),
        0,
        1,
    )
    meteo = np.clip(
        meteorological_index / float(normal["meteorological_index_reference"]),
        0,
        1,
    )
    combined = 100.0 * (
        float(weights["fuel_dryness"]) * fuel_dryness
        + float(weights["rate_of_spread"]) * spread
        + float(weights["fireline_intensity"]) * intensity
        + float(weights["meteorological_danger"]) * meteo
    )
    invalid = ~(
        np.isfinite(dffm)
        & np.isfinite(rate_of_spread)
        & np.isfinite(fireline_intensity)
        & np.isfinite(meteorological_index)
    )
    return np.where(invalid, np.nan, np.clip(combined, 0, 100)).astype("float32")


def classify_fire_danger(index: np.ndarray, class_breaks: list[float]) -> np.ndarray:
    classes = np.digitize(index, class_breaks, right=False) + 1
    return np.where(np.isfinite(index), classes, np.nan).astype("float32")


def aggregate_daily_persistence(stack: np.ndarray, *, lower_tail: bool) -> np.ndarray:
    """Compute the legacy CNRS quarter-tail research summary per cell."""
    threshold = np.nanpercentile(stack, 25 if lower_tail else 75, axis=0)
    selected = stack <= threshold if lower_tail else stack >= threshold
    selected &= np.isfinite(stack)
    count = np.sum(selected, axis=0)
    total = np.sum(np.where(selected, stack, 0.0), axis=0)
    return np.divide(
        total,
        count,
        out=np.full(total.shape, np.nan, dtype="float32"),
        where=count > 0,
    ).astype("float32")


def aggregate_daily_native_field(
    stack: np.ndarray,
    *,
    select: str,
) -> np.ndarray:
    """Compute documented RISICO daily pixel summaries from eight 3-hour frames."""
    values = np.asarray(stack, dtype="float32")
    if values.ndim != 3 or values.shape[0] != 8:
        raise ValueError("Daily RISICO summaries require exactly eight tri-hourly frames")
    complete = np.all(np.isfinite(values), axis=0)
    sorted_values = np.sort(values, axis=0)
    if select == "mean":
        result = np.mean(values, axis=0)
    elif select == "driest-half":
        result = np.mean(sorted_values[:4], axis=0)
    elif select == "highest-half":
        result = np.mean(sorted_values[-4:], axis=0)
    else:
        raise ValueError(f"Unsupported daily RISICO summary: {select}")
    return np.where(complete, result, np.nan).astype("float32")


def aggregate_governorates(
    index: np.ndarray,
    transform,
    features: list[dict],
) -> np.ndarray:
    shapes = []
    for feature in features:
        geometry = shape(feature["geometry"])
        mask = geometry_mask(
            [feature["geometry"]],
            transform=transform,
            invert=True,
            out_shape=index.shape,
        )
        values = index[mask & np.isfinite(index)]
        if values.size:
            shapes.append((geometry, float(np.percentile(values, 90))))
    return rasterize(
        shapes,
        out_shape=index.shape,
        transform=transform,
        fill=np.nan,
        dtype="float32",
    )


def _read_asset(asset: PublishedRisicoAsset) -> tuple[np.ndarray, dict]:
    with rasterio.open(asset.cog_path) as source:
        data = source.read(1).astype("float32")
        if source.nodata is not None:
            data[data == source.nodata] = np.nan
        return data, {"crs": source.crs, "transform": source.transform}


def load_adm1_features(settings) -> list[dict]:
    cache_path = settings.data_root / "raw" / "boundaries" / "geoBoundaries-LBN-ADM1.geojson"
    if not cache_path.exists():
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        response = requests.get(
            settings.cnrs_adm1_geojson_url,
            timeout=settings.request_timeout_seconds,
        )
        response.raise_for_status()
        cache_path.write_bytes(response.content)
    collection = json.loads(cache_path.read_text(encoding="utf-8"))
    features = collection.get("features", [])
    if not features:
        raise ValueError("Lebanon ADM1 boundary source contains no features")
    return features


def publish_cnrs_fire_products(
    *,
    base_assets: tuple[PublishedRisicoAsset, ...],
    run_time: datetime,
    output_directory: Path,
    settings,
) -> tuple[PublishedRisicoAsset, ...]:
    calibration = load_calibration(settings.cnrs_fire_calibration_path)
    grouped: dict[datetime, dict[str, PublishedRisicoAsset]] = defaultdict(dict)
    for asset in base_assets:
        if asset.variable_key in BASE_VARIABLES | NATIVE_VARIABLES:
            grouped[asset.valid_time][asset.variable_key] = asset

    complete = {
        valid_time: assets
        for valid_time, assets in grouped.items()
        if BASE_VARIABLES.issubset(assets)
    }
    if not complete:
        raise ValueError("No complete RISICO timesteps are available for CNRS fire products")

    adm1_features = load_adm1_features(settings)
    processing_version = f"{calibration['version']}-{settings.risico_commit[:12]}"
    published: list[PublishedRisicoAsset] = []
    local_zone = ZoneInfo(calibration.get("daily_timezone", "Asia/Beirut"))
    complete_by_day: dict[str, list[tuple[datetime, dict[str, PublishedRisicoAsset]]]] = (
        defaultdict(list)
    )
    native_by_day: dict[str, list[tuple[datetime, dict[str, PublishedRisicoAsset]]]] = (
        defaultdict(list)
    )
    for valid_time, assets in sorted(grouped.items()):
        local_day = valid_time.astimezone(local_zone).date().isoformat()
        native_by_day[local_day].append((valid_time, assets))
        if BASE_VARIABLES.issubset(assets):
            complete_by_day[local_day].append((valid_time, assets))

    for valid_time, assets in sorted(complete.items()):
        dffm, profile = _read_asset(assets["dffm"])
        spread, _ = _read_asset(assets["V"])
        intensity, _ = _read_asset(assets["I"])
        meteo, _ = _read_asset(assets["meteoIndex2"])
        danger = calculate_fire_danger(dffm, spread, intensity, meteo, calibration)
        danger_class = classify_fire_danger(danger, calibration["class_breaks"])
        governorate = aggregate_governorates(danger, profile["transform"], adm1_features)
        for key, data in (
            ("cnrs_fire_danger", danger),
            ("cnrs_fire_class", danger_class),
            ("cnrs_fire_governorate", governorate),
        ):
            published.append(
                publish_computed_raster(
                    data=data,
                    profile=profile,
                    definition=DERIVED_DEFINITIONS[key],
                    variable_key=key,
                    valid_time=valid_time,
                    output_directory=output_directory / key,
                    settings=settings,
                    processing_version=processing_version,
                )
            )
    # Re-read one local day at a time instead of retaining the full
    # high-resolution forecast horizon in memory.
    for slices in complete_by_day.values():
        danger_slices = []
        for valid_time, assets in slices:
            dffm, profile = _read_asset(assets["dffm"])
            spread, _ = _read_asset(assets["V"])
            intensity, _ = _read_asset(assets["I"])
            meteo, _ = _read_asset(assets["meteoIndex2"])
            danger_slices.append(
                (
                    valid_time,
                    calculate_fire_danger(
                        dffm, spread, intensity, meteo, calibration
                    ),
                    profile,
                )
            )
        valid_time = max(item[0] for item in danger_slices)
        stack = np.stack([item[1] for item in danger_slices])
        finite = np.isfinite(stack)
        maximum = np.max(np.where(finite, stack, -np.inf), axis=0)
        maximum[~np.any(finite, axis=0)] = np.nan
        published.append(
            publish_computed_raster(
                data=maximum,
                profile=danger_slices[0][2],
                definition=DERIVED_DEFINITIONS["cnrs_fire_daily_max"],
                variable_key="cnrs_fire_daily_max",
                valid_time=valid_time,
                output_directory=output_directory / "cnrs_fire_daily_max",
                settings=settings,
                processing_version=processing_version,
            )
        )

    for day_slices in native_by_day.values():
        available_variables = set().union(
            *(NATIVE_VARIABLES & assets.keys() for _, assets in day_slices)
        )
        for variable_key in available_variables:
            slices = []
            for valid_time, assets in day_slices:
                if variable_key not in assets:
                    continue
                data, profile = _read_asset(assets[variable_key])
                slices.append((valid_time, data, profile))
            stack = np.stack([item[1] for item in slices])
            persistence = aggregate_daily_persistence(
                stack,
                lower_tail=variable_key == "dffm",
            )
            valid_time = max(item[0] for item in slices)
            published.append(
                publish_computed_raster(
                    data=persistence,
                    profile=slices[0][2],
                    definition=PERSISTENCE_DEFINITIONS[variable_key],
                    variable_key=f"{variable_key}_daily_persistent",
                    valid_time=valid_time,
                    output_directory=(
                        output_directory / f"{variable_key.lower()}_daily_persistent"
                    ),
                    settings=settings,
                    processing_version=(
                        f"risico-{settings.risico_model_version}-persistence-"
                        f"{settings.risico_commit[:12]}"
                    ),
                )
            )

    utc_days: dict[str, list[tuple[datetime, dict[str, PublishedRisicoAsset]]]] = (
        defaultdict(list)
    )
    for valid_time, assets in sorted(grouped.items()):
        utc_day = valid_time.astimezone(timezone.utc).date().isoformat()
        utc_days[utc_day].append((valid_time, assets))
    expected_hours = set(range(0, 24, 3))
    for utc_day, day_slices in sorted(utc_days.items()):
        if {item[0].astimezone(timezone.utc).hour for item in day_slices} != expected_hours:
            continue
        if not all({"dffm", "V"}.issubset(assets) for _, assets in day_slices):
            continue
        day_slices.sort(key=lambda item: item[0])
        dffm_slices = [_read_asset(assets["dffm"])[0] for _, assets in day_slices]
        spread_slices = [_read_asset(assets["V"])[0] for _, assets in day_slices]
        profile = _read_asset(day_slices[0][1]["V"])[1]
        summaries = {
            "DFFM_P50": aggregate_daily_native_field(
                np.stack(dffm_slices), select="driest-half"
            ),
            "DFFM_MEAN": aggregate_daily_native_field(
                np.stack(dffm_slices), select="mean"
            ),
            "V_P50": aggregate_daily_native_field(
                np.stack(spread_slices), select="highest-half"
            ),
            "V_MEAN": aggregate_daily_native_field(
                np.stack(spread_slices), select="mean"
            ),
        }
        daily_time = datetime.fromisoformat(f"{utc_day}T00:00:00+00:00")
        for variable_key, data in summaries.items():
            published.append(
                publish_computed_raster(
                    data=data,
                    profile=profile,
                    definition=DAILY_NATIVE_DEFINITIONS[variable_key],
                    variable_key=variable_key,
                    valid_time=daily_time,
                    output_directory=output_directory / variable_key.lower(),
                    settings=settings,
                    processing_version=(
                        f"risico-{settings.risico_model_version}-daily-native-v1-"
                        f"{settings.risico_commit[:12]}"
                    ),
                    model_run_time=run_time,
                )
            )
    return tuple(published)
