from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from app.risico.parity import _comparison, _native_frame, _raster_frame
from app.risico.portrayal import RISICO_FLI_CLASS_BREAKS
from app.risico.public_calibration import (
    _read_aligned,
    _read_base,
    catalog_calibration_pairs,
)


def _native_report(pairs, native_root: Path, candidate_name: str) -> dict:
    reports = []
    for pair in pairs:
        if pair.model_run_time is None:
            continue
        run_key = pair.model_run_time.strftime("%Y%m%dT%H%M%SZ")
        native_path = native_root / run_key / "outputs" / "I.nc"
        if not native_path.is_file():
            reports.append(
                {
                    "model_run_time": pair.model_run_time.isoformat(),
                    "valid_time": pair.valid_time.isoformat(),
                    "status": "missing_native_output",
                    "native_path": str(native_path),
                }
            )
            continue

        native, native_grid = _native_frame(native_path, "I", pair.valid_time)
        native_reference, _ = _raster_frame(pair.reference_path, target=native_grid)
        published, _ = _raster_frame(pair.local_base_path, target=native_grid)
        common_scientific_domain = (
            np.isfinite(native_reference)
            & np.isfinite(published)
            & np.isfinite(native)
        )
        published = np.where(common_scientific_domain, published, np.nan)
        native = np.where(common_scientific_domain, native, np.nan)
        native_reference = np.where(
            common_scientific_domain,
            native_reference,
            np.nan,
        )
        published_metrics = _comparison(
            native_reference,
            published,
            list(RISICO_FLI_CLASS_BREAKS),
        )
        native_metrics = _comparison(
            native_reference,
            native,
            list(RISICO_FLI_CLASS_BREAKS),
        )
        reports.append(
            {
                "model_run_time": pair.model_run_time.isoformat(),
                "valid_time": pair.valid_time.isoformat(),
                "lead_time_hours": int(
                    (pair.valid_time - pair.model_run_time).total_seconds() / 3600
                ),
                "scientific_domain_cells": int(common_scientific_domain.sum()),
                "status": "compared",
                "published_baseline": published_metrics,
                "native_candidate": native_metrics,
                "rmse_change": (
                    native_metrics["rmse"] - published_metrics["rmse"]
                    if native_metrics["rmse"] is not None
                    and published_metrics["rmse"] is not None
                    else None
                ),
                "class_agreement_change": (
                    native_metrics["class_agreement"]
                    - published_metrics["class_agreement"]
                    if native_metrics["class_agreement"] is not None
                    and published_metrics["class_agreement"] is not None
                    else None
                ),
                "acceptance": {
                    "rmse_improved": (
                        native_metrics["rmse"] is not None
                        and published_metrics["rmse"] is not None
                        and native_metrics["rmse"] < published_metrics["rmse"]
                    ),
                    "class_agreement_improved": (
                        native_metrics["class_agreement"] is not None
                        and published_metrics["class_agreement"] is not None
                        and native_metrics["class_agreement"]
                        > published_metrics["class_agreement"]
                    ),
                },
                "native_path": str(native_path),
                "reference_path": str(pair.reference_path),
            }
        )

    compared = [report for report in reports if report["status"] == "compared"]
    improved_rmse = [
        report
        for report in compared
        if report["rmse_change"] is not None and report["rmse_change"] < 0
    ]
    improved_classes = [
        report
        for report in compared
        if report["class_agreement_change"] is not None
        and report["class_agreement_change"] > 0
    ]
    safe = (
        bool(compared)
        and len(improved_rmse) == len(compared)
        and len(improved_classes) == len(compared)
    )
    baseline_match = bool(compared) and all(
        abs(report["rmse_change"] or 0.0) < 1e-9
        and abs(report["class_agreement_change"] or 0.0) < 1e-12
        for report in compared
    )
    return {
        "status": "green" if safe or baseline_match else "red",
        "candidate": candidate_name,
        "publication_recommendation": (
            "publish_improvement"
            if safe
            else "retain_accepted_baseline"
            if baseline_match
            else "reject"
        ),
        "acceptance_rule": (
            "Every exact paired frame must reduce RMSE and improve class agreement."
        ),
        "compared_frames": len(compared),
        "rmse_improved_frames": len(improved_rmse),
        "class_agreement_improved_frames": len(improved_classes),
        "frames": reports,
    }


def median_ratio(pair) -> float:
    local, profile = _read_base(pair.local_base_path)
    reference = _read_aligned(pair.reference_path, profile)
    common = np.isfinite(local) & np.isfinite(reference) & (local >= 50)
    return float(np.median(reference[common] / local[common]))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--native-root",
        type=Path,
        help="Compare native I.nc frames against exact CIMA pairs before publication.",
    )
    parser.add_argument("--candidate-name", default="native_candidate")
    parser.add_argument(
        "--output",
        type=Path,
        help="Write the complete machine-readable acceptance report atomically.",
    )
    args = parser.parse_args()
    pairs = catalog_calibration_pairs()
    if args.native_root:
        report = _native_report(pairs, args.native_root, args.candidate_name)
        payload = json.dumps(report, indent=2, sort_keys=True)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            temporary = args.output.with_suffix(args.output.suffix + ".part")
            temporary.write_text(payload, encoding="utf-8")
            temporary.replace(args.output)
        print(payload)
        return
    model_runs = sorted({pair.model_run_time for pair in pairs})
    folds = []
    for withheld_run in model_runs:
        training = [pair for pair in pairs if pair.model_run_time != withheld_run]
        leads = np.asarray(
            [
                (pair.valid_time - pair.model_run_time).total_seconds() / 3600
                for pair in training
            ],
            dtype="float64",
        )
        log_ratios = np.log(
            np.asarray([median_ratio(pair) for pair in training], dtype="float64")
        )
        slope, intercept = np.polyfit(leads, log_ratios, 1)
        reports = []
        for pair in [item for item in pairs if item.model_run_time == withheld_run]:
            local, profile = _read_base(pair.local_base_path)
            reference = _read_aligned(pair.reference_path, profile)
            lead = (pair.valid_time - pair.model_run_time).total_seconds() / 3600
            factor = float(np.clip(np.exp(intercept + slope * lead), 0.25, 4.0))
            baseline = _comparison(
                reference,
                local,
                list(RISICO_FLI_CLASS_BREAKS),
            )
            corrected = _comparison(
                reference,
                local * factor,
                list(RISICO_FLI_CLASS_BREAKS),
            )
            reports.append(
                {
                    "valid_time": pair.valid_time.isoformat(),
                    "lead_time_hours": int(lead),
                    "factor": factor,
                    "baseline_rmse": baseline["rmse"],
                    "corrected_rmse": corrected["rmse"],
                    "baseline_class_agreement": baseline["class_agreement"],
                    "corrected_class_agreement": corrected["class_agreement"],
                }
            )
        folds.append(
            {
                "withheld_model_run": withheld_run.isoformat(),
                "training_frame_count": len(training),
                "slope": float(slope),
                "intercept": float(intercept),
                "frames": reports,
            }
        )
    print(json.dumps({"folds": folds}, indent=2))


if __name__ == "__main__":
    main()
