from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

from app.risico.public_calibration import (
    CALIBRATION_PROFILE,
    CalibrationPair,
    build_reference_fitted_ppf,
    cross_validate_reference_fitted_ppf,
    evaluate_reference_fitted_ppf,
)


def _raster(path: Path, values: np.ndarray, *, nodata: float = -9999) -> Path:
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=values.shape[1],
        height=values.shape[0],
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(34, 35, 0.1, 0.1),
        nodata=nodata,
    ) as target:
        target.write(values.astype("float32"), 1)
    return path


def test_reference_fitted_ppf_uses_ratio_and_keeps_missing_season_neutral(tmp_path):
    local = _raster(
        tmp_path / "local.tif",
        np.array([[10, 20], [40, -9999]], dtype="float32"),
    )
    reference = _raster(
        tmp_path / "reference.tif",
        np.array([[20, 10], [80, -9999]], dtype="float32"),
    )

    report = build_reference_fitted_ppf(
        pairs=[
            CalibrationPair(
                valid_time=datetime(2026, 7, 21, 9, tzinfo=timezone.utc),
                reference_path=reference,
                local_base_path=local,
            )
        ],
        output_path=tmp_path / "ppf.tif",
        minimum_base_value=1,
        regularization_radius_cells=0,
    )

    with rasterio.open(report["output_path"]) as result:
        summer = result.read(1)
        winter = result.read(2)
        assert result.tags()["ppf_profile"] == CALIBRATION_PROFILE
    assert np.allclose(summer, [[2.0, 0.5], [2.0, 2.0]])
    assert np.allclose(winter, 1.0)
    assert report["seasons"]["summer"]["pair_count"] == 1
    assert report["seasons"]["winter"]["evidence"] == "neutral_unity_no_reference_pairs"
    assert report["status"] == "red"


def test_reference_fitted_ppf_uses_median_across_pairs_and_clips(tmp_path):
    local = _raster(tmp_path / "local.tif", np.full((2, 2), 10, dtype="float32"))
    reference_a = _raster(
        tmp_path / "reference-a.tif",
        np.array([[20, 40], [1000, 5]], dtype="float32"),
    )
    reference_b = _raster(
        tmp_path / "reference-b.tif",
        np.array([[40, 20], [1000, 15]], dtype="float32"),
    )
    pairs = [
        CalibrationPair(
            valid_time=datetime(2026, 6, 1, tzinfo=timezone.utc),
            reference_path=reference_a,
            local_base_path=local,
        ),
        CalibrationPair(
            valid_time=datetime(2026, 8, 1, tzinfo=timezone.utc),
            reference_path=reference_b,
            local_base_path=local,
        ),
    ]

    build_reference_fitted_ppf(
        pairs=pairs,
        output_path=tmp_path / "ppf.tif",
        minimum_factor=0.25,
        maximum_factor=8,
        minimum_base_value=1,
        regularization_radius_cells=0,
    )

    with rasterio.open(tmp_path / "ppf.tif") as result:
        assert np.allclose(result.read(1), [[3.0, 3.0], [8.0, 1.0]])


def test_transition_month_is_not_mislabeled_as_a_stable_season(tmp_path):
    local = _raster(tmp_path / "local.tif", np.full((1, 1), 10, dtype="float32"))
    reference = _raster(tmp_path / "reference.tif", np.full((1, 1), 20, dtype="float32"))
    pair = CalibrationPair(
        valid_time=datetime(2026, 5, 1, tzinfo=timezone.utc),
        reference_path=reference,
        local_base_path=local,
    )

    assert pair.season is None


def test_reference_fitted_ppf_regularizes_pixel_scale_noise(tmp_path):
    local = _raster(
        tmp_path / "local.tif",
        np.full((5, 5), 100, dtype="float32"),
    )
    factors = np.ones((5, 5), dtype="float32")
    factors[2, 2] = 4
    reference = _raster(tmp_path / "reference.tif", local_data := factors * 100)

    report = build_reference_fitted_ppf(
        pairs=[
            CalibrationPair(
                valid_time=datetime(2026, 7, 21, 9, tzinfo=timezone.utc),
                reference_path=reference,
                local_base_path=local,
            )
        ],
        output_path=tmp_path / "ppf.tif",
        regularization_radius_cells=1,
    )

    with rasterio.open(report["output_path"]) as result:
        summer = result.read(1)

    assert local_data[2, 2] == 400
    assert 1 < summer[2, 2] < 4
    assert summer[2, 2] == summer[2, 1]
    assert report["limits"]["regularization_radius_cells"] == 1


def test_evaluate_reference_fitted_ppf_reports_withheld_improvement(tmp_path):
    local = _raster(
        tmp_path / "local.tif",
        np.full((2, 2), 100, dtype="float32"),
    )
    reference = _raster(
        tmp_path / "reference.tif",
        np.full((2, 2), 50, dtype="float32"),
    )
    ppf_path = tmp_path / "ppf.tif"
    with rasterio.open(local) as source:
        profile = source.profile.copy()
    profile.update(count=2)
    with rasterio.open(ppf_path, "w", **profile) as target:
        target.write(np.full((2, 2), 0.5, dtype="float32"), 1)
        target.write(np.ones((2, 2), dtype="float32"), 2)

    report = evaluate_reference_fitted_ppf(
        pairs=[
            CalibrationPair(
                valid_time=datetime(2026, 7, 21, 9, tzinfo=timezone.utc),
                reference_path=reference,
                local_base_path=local,
            )
        ],
        ppf_path=ppf_path,
    )

    assert report["status"] == "yellow"
    assert report["folds"][0]["baseline"]["rmse"] == 50
    assert report["folds"][0]["calibrated"]["rmse"] == 0


def test_cross_validation_withholds_complete_model_runs(tmp_path):
    local = _raster(
        tmp_path / "local.tif",
        np.full((2, 2), 100, dtype="float32"),
    )
    reference = _raster(
        tmp_path / "reference.tif",
        np.full((2, 2), 50, dtype="float32"),
    )
    first_run = datetime(2026, 7, 20, tzinfo=timezone.utc)
    second_run = datetime(2026, 7, 21, tzinfo=timezone.utc)
    pairs = [
        CalibrationPair(
            valid_time=datetime(2026, 7, 20, hour, tzinfo=timezone.utc),
            model_run_time=first_run,
            reference_path=reference,
            local_base_path=local,
        )
        for hour in (0, 9)
    ] + [
        CalibrationPair(
            valid_time=datetime(2026, 7, 21, hour, tzinfo=timezone.utc),
            model_run_time=second_run,
            reference_path=reference,
            local_base_path=local,
        )
        for hour in (0, 9)
    ]

    report = cross_validate_reference_fitted_ppf(
        pairs=pairs,
        output_directory=tmp_path / "grouped",
        minimum_base_value=1,
        regularization_radius_cells=0,
    )

    assert report["split_strategy"] == "leave_one_model_run_out"
    assert report["fold_count"] == 2
    assert report["validated_frame_count"] == 4
    assert report["distinct_model_run_count"] == 2
    assert all(len(fold["validation"]) == 2 for fold in report["folds"])


def test_cross_validation_falls_back_to_frames_for_one_model_run(tmp_path):
    local = _raster(
        tmp_path / "local.tif",
        np.full((2, 2), 100, dtype="float32"),
    )
    reference = _raster(
        tmp_path / "reference.tif",
        np.full((2, 2), 50, dtype="float32"),
    )
    model_run = datetime(2026, 7, 20, tzinfo=timezone.utc)
    pairs = [
        CalibrationPair(
            valid_time=datetime(2026, 7, 20, hour, tzinfo=timezone.utc),
            model_run_time=model_run,
            reference_path=reference,
            local_base_path=local,
        )
        for hour in (0, 3, 9)
    ]

    report = cross_validate_reference_fitted_ppf(
        pairs=pairs,
        output_directory=tmp_path / "frame-fallback",
        minimum_base_value=1,
        regularization_radius_cells=0,
    )

    assert report["split_strategy"] == "leave_one_frame_out"
    assert report["fold_count"] == 3
    assert report["validated_frame_count"] == 3
