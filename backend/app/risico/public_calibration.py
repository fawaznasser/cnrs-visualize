from __future__ import annotations

import json
import warnings
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject

from app import db
from app.risico.cima_wcs import CIMA_IPPF_DATASET_ID
from app.risico.errors import ErrorCategory, PipelineError
from app.risico.parity import _comparison
from app.risico.portrayal import RISICO_FLI_CLASS_BREAKS
from app.risico.storage import sha256_file


LOCAL_BASE_DATASET_NAME = "RISICO Local Potential Fireline Intensity"
CALIBRATION_PROFILE = "public_reference_fitted_ppf_v2"


@dataclass(frozen=True)
class CalibrationPair:
    valid_time: datetime
    reference_path: Path
    local_base_path: Path
    model_run_time: datetime | None = None

    @property
    def season(self) -> str | None:
        month = self.valid_time.month
        if 6 <= month <= 9:
            return "summer"
        if month in {12, 1, 2, 3}:
            return "winter"
        return None


def _utc(value: datetime | str) -> datetime:
    parsed = (
        value
        if isinstance(value, datetime)
        else datetime.fromisoformat(value.replace("Z", "+00:00"))
    )
    if parsed.tzinfo is None:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "Calibration timestamps must include a UTC offset or Z",
        )
    return parsed.astimezone(timezone.utc)


def _file_path(uri: str) -> Path:
    if not uri.startswith("file://"):
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            f"Calibration requires local numerical rasters, received {uri}",
        )
    return Path(uri.removeprefix("file://"))


def catalog_calibration_pairs(limit: int = 64) -> list[CalibrationPair]:
    rows = db.fetch_all(
        """
        SELECT DISTINCT ON (reference.time, reference.model_run_time)
               reference.time AS valid_time,
               reference.model_run_time,
               reference.uri AS reference_uri,
               local_base.uri AS local_base_uri
        FROM dataset_assets reference
        JOIN dataset_assets local_base
          ON local_base.time = reference.time
         AND local_base.model_run_time = reference.model_run_time
        JOIN datasets local_dataset
          ON local_dataset.id = local_base.dataset_id
        WHERE reference.dataset_id = %(reference_dataset_id)s::uuid
          AND reference.variable_key = 'IPPF'
          AND local_dataset.name = %(local_dataset_name)s
          AND local_base.variable_key = 'I'
          AND reference.asset_type = 'raster_cog'
          AND local_base.asset_type = 'raster_cog'
        ORDER BY reference.time DESC, reference.model_run_time DESC,
                 reference.created_at DESC, local_base.created_at DESC
        LIMIT %(limit)s
        """,
        {
            "reference_dataset_id": CIMA_IPPF_DATASET_ID,
            "local_dataset_name": LOCAL_BASE_DATASET_NAME,
            "limit": limit,
        },
    )
    return [
        CalibrationPair(
            valid_time=_utc(row["valid_time"]),
            model_run_time=_utc(row["model_run_time"]),
            reference_path=_file_path(row["reference_uri"]),
            local_base_path=_file_path(row["local_base_uri"]),
        )
        for row in rows
    ]


def load_pair_manifest(path: Path) -> list[CalibrationPair]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload.get("pairs") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "Calibration manifest must be a list or contain a pairs list",
        )
    pairs = []
    for row in rows:
        if not isinstance(row, dict):
            raise PipelineError(
                ErrorCategory.CONFIGURATION_ERROR,
                "Every calibration pair must be an object",
            )
        pairs.append(
            CalibrationPair(
                valid_time=_utc(row["valid_time"]),
                model_run_time=(
                    _utc(row["model_run_time"]) if row.get("model_run_time") else None
                ),
                reference_path=Path(row["reference_path"]),
                local_base_path=Path(row["local_base_path"]),
            )
        )
    return pairs


def _read_base(path: Path) -> tuple[np.ndarray, dict]:
    if not path.is_file():
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            f"Local calibration raster is missing: {path}",
        )
    with rasterio.open(path) as source:
        if source.count != 1 or source.crs is None:
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                f"Calibration input must be a georeferenced single-band raster: {path}",
            )
        values = source.read(1).astype("float64")
        invalid = ~np.isfinite(values) | (values < 0)
        if source.nodata is not None:
            invalid |= np.isclose(values, source.nodata)
        values[invalid] = np.nan
        return values, source.profile.copy()


def _read_aligned(path: Path, target_profile: dict) -> np.ndarray:
    if not path.is_file():
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            f"Reference calibration raster is missing: {path}",
        )
    destination = np.full(
        (target_profile["height"], target_profile["width"]),
        np.nan,
        dtype="float64",
    )
    with rasterio.open(path) as source:
        if source.count != 1 or source.crs is None:
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                f"Calibration reference must be a georeferenced single-band raster: {path}",
            )
        values = source.read(1).astype("float64")
        invalid = ~np.isfinite(values) | (values < 0)
        if source.nodata is not None:
            invalid |= np.isclose(values, source.nodata)
        values[invalid] = np.nan
        reproject(
            source=values,
            destination=destination,
            src_transform=source.transform,
            src_crs=source.crs,
            src_nodata=np.nan,
            dst_transform=target_profile["transform"],
            dst_crs=target_profile["crs"],
            dst_nodata=np.nan,
            resampling=Resampling.nearest,
        )
    return destination


def _aligned_fuel(path: Path | None, target_profile: dict) -> np.ndarray | None:
    if path is None:
        return None
    if not path.is_file():
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            f"Fuel map is missing: {path}",
        )
    destination = np.full(
        (target_profile["height"], target_profile["width"]),
        255,
        dtype="uint8",
    )
    with rasterio.open(path) as source:
        reproject(
            source=rasterio.band(source, 1),
            destination=destination,
            src_transform=source.transform,
            src_crs=source.crs,
            src_nodata=source.nodata,
            dst_transform=target_profile["transform"],
            dst_crs=target_profile["crs"],
            dst_nodata=255,
            resampling=Resampling.nearest,
        )
    return destination


def _fill_factor(
    factor: np.ndarray,
    *,
    fuel: np.ndarray | None,
    default: float = 1.0,
) -> tuple[np.ndarray, dict]:
    result = factor.copy()
    observed = np.isfinite(result)
    global_value = float(np.nanmedian(result)) if np.any(observed) else default
    class_values: dict[str, float] = {}
    if fuel is not None:
        for fuel_code in sorted(int(value) for value in np.unique(fuel)):
            if fuel_code in {0, 255}:
                continue
            class_mask = fuel == fuel_code
            class_observed = class_mask & observed
            class_value = (
                float(np.nanmedian(result[class_observed]))
                if np.any(class_observed)
                else global_value
            )
            result[class_mask & ~observed] = class_value
            class_values[str(fuel_code)] = class_value
    result[~np.isfinite(result)] = global_value
    return result, {
        "observed_cells": int(np.count_nonzero(observed)),
        "filled_cells": int(np.count_nonzero(~observed)),
        "global_fill": global_value,
        "fuel_class_fill": class_values,
    }


def _regularize_factor(
    factor: np.ndarray,
    *,
    radius_cells: int,
) -> np.ndarray:
    """Smooth log-ratios without turning missing cells into zero-valued evidence."""
    if radius_cells < 0:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "PPF regularization radius cannot be negative",
        )
    if radius_cells == 0:
        return factor.copy()

    observed = np.isfinite(factor) & (factor > 0)
    log_factor = np.zeros(factor.shape, dtype="float64")
    log_factor[observed] = np.log(factor[observed])
    size = (2 * radius_cells) + 1

    def window_sum(values: np.ndarray) -> np.ndarray:
        padded = np.pad(
            values,
            ((radius_cells, radius_cells), (radius_cells, radius_cells)),
            mode="constant",
        )
        integral = np.pad(padded, ((1, 0), (1, 0)), mode="constant")
        integral = np.cumsum(np.cumsum(integral, axis=0), axis=1)
        return (
            integral[size:, size:]
            - integral[:-size, size:]
            - integral[size:, :-size]
            + integral[:-size, :-size]
        )

    sums = window_sum(log_factor)
    counts = window_sum(observed.astype("float64"))
    regularized = np.full(factor.shape, np.nan, dtype="float64")
    supported = counts > 0
    regularized[supported] = np.exp(sums[supported] / counts[supported])
    return regularized


def build_reference_fitted_ppf(
    *,
    pairs: list[CalibrationPair],
    output_path: Path,
    fuel_map_path: Path | None = None,
    minimum_base_value: float = 50.0,
    minimum_factor: float = 0.25,
    maximum_factor: float = 4.0,
    regularization_radius_cells: int = 15,
) -> dict:
    if not pairs:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            "No exact CIMA/local calibration pairs are available",
        )
    if (
        minimum_base_value <= 0
        or minimum_factor <= 0
        or maximum_factor <= minimum_factor
        or regularization_radius_cells < 0
    ):
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "Invalid PPF fitting limits",
        )

    usable = [pair for pair in pairs if pair.season is not None]
    skipped = [pair for pair in pairs if pair.season is None]
    if not usable:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            "Only transition-season pairs are available; fit June-September or December-March",
        )

    template_values, profile = _read_base(usable[0].local_base_path)
    fuel = _aligned_fuel(fuel_map_path, profile)
    ratios: dict[str, list[np.ndarray]] = {"summer": [], "winter": []}
    pair_reports = []
    for pair in usable:
        local, local_profile = _read_base(pair.local_base_path)
        if (
            local.shape != template_values.shape
            or local_profile["crs"] != profile["crs"]
            or local_profile["transform"] != profile["transform"]
        ):
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                "Local calibration rasters do not share one exact model grid",
            )
        reference = _read_aligned(pair.reference_path, profile)
        common = (
            np.isfinite(reference)
            & np.isfinite(local)
            & (local >= minimum_base_value)
        )
        ratio = np.full(local.shape, np.nan, dtype="float64")
        ratio[common] = np.clip(
            reference[common] / local[common],
            minimum_factor,
            maximum_factor,
        )
        ratios[pair.season].append(ratio)
        pair_reports.append(
            {
                "valid_time": pair.valid_time.isoformat(),
                "model_run_time": (
                    pair.model_run_time.isoformat() if pair.model_run_time else None
                ),
                "season": pair.season,
                "reference_path": str(pair.reference_path),
                "reference_checksum": sha256_file(pair.reference_path),
                "local_base_path": str(pair.local_base_path),
                "local_base_checksum": sha256_file(pair.local_base_path),
                "common_cells": int(np.count_nonzero(common)),
                "median_factor": (
                    float(np.nanmedian(ratio)) if np.any(common) else None
                ),
            }
        )

    bands = []
    season_reports = {}
    warning_messages = []
    for season in ("summer", "winter"):
        if ratios[season]:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", category=RuntimeWarning)
                fitted = np.nanmedian(np.stack(ratios[season]), axis=0)
            raw_observed = np.isfinite(fitted)
            raw_statistics = {
                "raw_observed_cells": int(np.count_nonzero(raw_observed)),
                "raw_minimum": (
                    float(np.nanmin(fitted)) if np.any(raw_observed) else None
                ),
                "raw_maximum": (
                    float(np.nanmax(fitted)) if np.any(raw_observed) else None
                ),
                "raw_median": (
                    float(np.nanmedian(fitted)) if np.any(raw_observed) else None
                ),
            }
            fitted = _regularize_factor(
                fitted,
                radius_cells=regularization_radius_cells,
            )
            fitted = np.clip(fitted, minimum_factor, maximum_factor)
            fitted, fill_report = _fill_factor(fitted, fuel=fuel)
            evidence = "reference_fitted"
        else:
            fitted = np.ones(template_values.shape, dtype="float64")
            fill_report = {
                "observed_cells": 0,
                "filled_cells": int(fitted.size),
                "global_fill": 1.0,
                "fuel_class_fill": {},
            }
            evidence = "neutral_unity_no_reference_pairs"
            raw_statistics = {
                "raw_observed_cells": 0,
                "raw_minimum": None,
                "raw_maximum": None,
                "raw_median": None,
            }
            warning_messages.append(
                f"{season} has no stable-season reference pairs and remains unity"
            )
        bands.append(fitted.astype("float32"))
        season_reports[season] = {
            "pair_count": len(ratios[season]),
            "evidence": evidence,
            "minimum": float(np.min(fitted)),
            "maximum": float(np.max(fitted)),
            "median": float(np.median(fitted)),
            "regularization_radius_cells": regularization_radius_cells,
            **raw_statistics,
            **fill_report,
        }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_profile = profile.copy()
    output_profile.update(
        driver="GTiff",
        count=2,
        dtype="float32",
        nodata=None,
        compress="deflate",
        predictor=3,
        tiled=True,
        blockxsize=256,
        blockysize=256,
    )
    with rasterio.open(output_path, "w", **output_profile) as target:
        target.write(bands[0], 1)
        target.write(bands[1], 2)
        target.set_band_description(1, "summer_ppf")
        target.set_band_description(2, "winter_ppf")
        target.update_tags(
            ppf_profile=CALIBRATION_PROFILE,
            scientific_equivalence="proxy_not_cima_equivalent",
            fitting_method="regularized_log_median_authoritative_ippf_divided_by_local_unadjusted_i",
            resampling="nearest",
            minimum_base_value=str(minimum_base_value),
            minimum_factor=str(minimum_factor),
            maximum_factor=str(maximum_factor),
            regularization_radius_cells=str(regularization_radius_cells),
        )

    manifest_path = output_path.with_suffix(".json")
    pair_medians = [
        item["median_factor"]
        for item in pair_reports
        if item["median_factor"] is not None
    ]
    temporal_factor_ratio = (
        float(max(pair_medians) / min(pair_medians))
        if pair_medians and min(pair_medians) > 0
        else None
    )
    stable_seasons = sum(
        1 for season in season_reports.values() if season["pair_count"] >= 3
    )
    quality_status = (
        "yellow"
        if stable_seasons == 2
        and temporal_factor_ratio is not None
        and temporal_factor_ratio <= 2.0
        else "red"
    )
    quality_reasons = []
    if stable_seasons < 2:
        quality_reasons.append("both stable seasons need at least three exact pairs")
    if temporal_factor_ratio is None or temporal_factor_ratio > 2.0:
        quality_reasons.append(
            "inferred factors are not temporally stable enough for a static PPF"
        )

    report = {
        "status": quality_status,
        "profile": CALIBRATION_PROFILE,
        "scientific_equivalence": "proxy_not_cima_equivalent",
        "output_path": str(output_path),
        "output_checksum": sha256_file(output_path),
        "manifest_path": str(manifest_path),
        "fuel_map_path": str(fuel_map_path) if fuel_map_path else None,
        "fuel_map_checksum": (
            sha256_file(fuel_map_path) if fuel_map_path is not None else None
        ),
        "limits": {
            "minimum_base_value": minimum_base_value,
            "minimum_factor": minimum_factor,
            "maximum_factor": maximum_factor,
            "regularization_radius_cells": regularization_radius_cells,
        },
        "seasons": season_reports,
        "quality": {
            "stable_seasons_with_three_pairs": stable_seasons,
            "pair_median_factor_ratio": temporal_factor_ratio,
            "maximum_allowed_factor_ratio": 2.0,
            "reasons": quality_reasons,
        },
        "pairs": pair_reports,
        "skipped_transition_pairs": [
            {
                **asdict(pair),
                "valid_time": pair.valid_time.isoformat(),
                "model_run_time": (
                    pair.model_run_time.isoformat() if pair.model_run_time else None
                ),
                "reference_path": str(pair.reference_path),
                "local_base_path": str(pair.local_base_path),
            }
            for pair in skipped
        ],
        "warnings": warning_messages
        + [
            "This field is fitted to public CIMA outputs; it is not CIMA's proprietary calibration.",
            "Spatial regularization removes pixel-scale weather residuals from the static proxy.",
            "Validate on withheld model runs before operational use.",
            "Refit both stable seasons and multiple weather regimes before assigning green quality.",
        ],
    }
    manifest_path.write_text(
        json.dumps(report, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return report


def evaluate_reference_fitted_ppf(
    *,
    pairs: list[CalibrationPair],
    ppf_path: Path,
) -> dict:
    """Evaluate a fitted PPF against numerical frames excluded from its fit."""
    if not pairs:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            "At least one withheld CIMA/local pair is required",
        )
    if not ppf_path.is_file():
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            f"PPF raster is missing: {ppf_path}",
        )

    reports = []
    with rasterio.open(ppf_path) as ppf_source:
        if ppf_source.count < 2:
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                "Validation requires a two-band summer/winter PPF raster",
            )
        for pair in pairs:
            if pair.season is None:
                continue
            local, profile = _read_base(pair.local_base_path)
            if (
                ppf_source.crs != profile["crs"]
                or ppf_source.transform != profile["transform"]
                or ppf_source.width != profile["width"]
                or ppf_source.height != profile["height"]
            ):
                raise PipelineError(
                    ErrorCategory.OUTPUT_VALIDATION_FAILED,
                    "PPF and withheld local raster must share one exact model grid",
                )
            factor = ppf_source.read(1 if pair.season == "summer" else 2).astype(
                "float64"
            )
            reference = _read_aligned(pair.reference_path, profile)
            adjusted = local * factor
            baseline = _comparison(
                reference,
                local,
                list(RISICO_FLI_CLASS_BREAKS),
            )
            calibrated = _comparison(
                reference,
                adjusted,
                list(RISICO_FLI_CLASS_BREAKS),
            )
            reports.append(
                {
                    "model_run_time": (
                        pair.model_run_time.isoformat()
                        if pair.model_run_time
                        else None
                    ),
                    "valid_time": pair.valid_time.isoformat(),
                    "season": pair.season,
                    "baseline": baseline,
                    "calibrated": calibrated,
                    "rmse_reduction_fraction": (
                        1 - (calibrated["rmse"] / baseline["rmse"])
                        if baseline["rmse"] and calibrated["rmse"] is not None
                        else None
                    ),
                    "class_agreement_change": (
                        calibrated["class_agreement"] - baseline["class_agreement"]
                        if baseline["class_agreement"] is not None
                        and calibrated["class_agreement"] is not None
                        else None
                    ),
                }
            )

    if not reports:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            "No stable-season withheld pairs were available for validation",
        )
    rmse_changes = [
        report["rmse_reduction_fraction"]
        for report in reports
        if report["rmse_reduction_fraction"] is not None
    ]
    class_changes = [
        report["class_agreement_change"]
        for report in reports
        if report["class_agreement_change"] is not None
    ]
    improves_every_fold = bool(rmse_changes) and all(value > 0 for value in rmse_changes)
    does_not_reduce_classes = bool(class_changes) and all(
        value >= 0 for value in class_changes
    )
    return {
        "status": (
            "yellow"
            if improves_every_fold and does_not_reduce_classes
            else "red"
        ),
        "scientific_equivalence": "withheld_proxy_validation_not_cima_equivalent",
        "ppf_path": str(ppf_path),
        "ppf_checksum": sha256_file(ppf_path),
        "folds": reports,
        "summary": {
            "fold_count": len(reports),
            "improves_rmse_every_fold": improves_every_fold,
            "does_not_reduce_class_agreement": does_not_reduce_classes,
            "median_rmse_reduction_fraction": (
                float(np.median(rmse_changes)) if rmse_changes else None
            ),
            "median_class_agreement_change": (
                float(np.median(class_changes)) if class_changes else None
            ),
        },
    }


def cross_validate_reference_fitted_ppf(
    *,
    pairs: list[CalibrationPair],
    output_directory: Path,
    fuel_map_path: Path | None = None,
    minimum_base_value: float = 50.0,
    minimum_factor: float = 0.25,
    maximum_factor: float = 4.0,
    regularization_radius_cells: int = 15,
) -> dict:
    """Validate against unseen model runs, falling back to unseen frames."""
    usable = [pair for pair in pairs if pair.season is not None]
    if len(usable) < 3:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            "PPF cross-validation requires at least three stable-season pairs",
        )

    model_run_groups: dict[datetime, list[CalibrationPair]] = {}
    for pair in usable:
        if pair.model_run_time is not None:
            model_run_groups.setdefault(pair.model_run_time, []).append(pair)

    if len(model_run_groups) >= 2:
        split_strategy = "leave_one_model_run_out"
        validation_groups = [
            (
                f"run-{model_run.strftime('%Y%m%dT%H%M%SZ')}",
                model_run,
                sorted(group, key=lambda pair: pair.valid_time),
            )
            for model_run, group in sorted(model_run_groups.items())
        ]
    else:
        split_strategy = "leave_one_frame_out"
        validation_groups = [
            (
                f"frame-{index + 1}",
                pair.model_run_time,
                [pair],
            )
            for index, pair in enumerate(usable)
        ]

    output_directory.mkdir(parents=True, exist_ok=True)
    folds = []
    for label, withheld_model_run, withheld_pairs in validation_groups:
        withheld_ids = {id(pair) for pair in withheld_pairs}
        training = [pair for pair in usable if id(pair) not in withheld_ids]
        if not training:
            raise PipelineError(
                ErrorCategory.PRODUCT_NOT_FOUND,
                "Cross-validation cannot fit a PPF without a training model run",
            )
        output_path = output_directory / f"fold-{label}.tif"
        fit = build_reference_fitted_ppf(
            pairs=training,
            output_path=output_path,
            fuel_map_path=fuel_map_path,
            minimum_base_value=minimum_base_value,
            minimum_factor=minimum_factor,
            maximum_factor=maximum_factor,
            regularization_radius_cells=regularization_radius_cells,
        )
        validation = evaluate_reference_fitted_ppf(
            pairs=withheld_pairs,
            ppf_path=output_path,
        )
        folds.append(
            {
                "withheld_model_run_time": (
                    withheld_model_run.isoformat()
                    if withheld_model_run
                    else None
                ),
                "withheld_valid_times": [
                    pair.valid_time.isoformat() for pair in withheld_pairs
                ],
                "fit": fit,
                "validation": validation["folds"],
                "summary": validation["summary"],
            }
        )

    rmse_changes = [
        validation["rmse_reduction_fraction"]
        for fold in folds
        for validation in fold["validation"]
    ]
    class_changes = [
        validation["class_agreement_change"]
        for fold in folds
        for validation in fold["validation"]
    ]
    passes = all(value is not None and value > 0 for value in rmse_changes) and all(
        value is not None and value >= 0 for value in class_changes
    )
    report = {
        "status": "yellow" if passes else "red",
        "scientific_equivalence": "cross_validated_proxy_not_cima_equivalent",
        "fold_count": len(folds),
        "validated_frame_count": len(rmse_changes),
        "distinct_model_run_count": len(model_run_groups),
        "split_strategy": split_strategy,
        "parameters": {
            "minimum_base_value": minimum_base_value,
            "minimum_factor": minimum_factor,
            "maximum_factor": maximum_factor,
            "regularization_radius_cells": regularization_radius_cells,
        },
        "summary": {
            "passes_all_folds": passes,
            "median_rmse_reduction_fraction": float(np.median(rmse_changes)),
            "median_class_agreement_change": float(np.median(class_changes)),
            "minimum_rmse_reduction_fraction": float(np.min(rmse_changes)),
            "minimum_class_agreement_change": float(np.min(class_changes)),
        },
        "folds": folds,
    }
    report_path = output_directory / "cross-validation.json"
    report["report_path"] = str(report_path)
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return report
