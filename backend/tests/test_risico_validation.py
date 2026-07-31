from collections import defaultdict
from datetime import datetime, timedelta, timezone

from app.risico.validation import (
    _confidence_is_usable,
    _overall_status,
    _timeline_failures,
)


def test_validation_status_is_red_when_any_check_fails():
    checks = [
        {"status": "green"},
        {"status": "yellow"},
        {"status": "red"},
    ]
    assert _overall_status(checks) == "red"


def test_validation_status_remains_yellow_until_scientific_checks_pass():
    checks = [{"status": "green"}, {"status": "yellow"}]
    assert _overall_status(checks) == "yellow"


def test_validation_status_is_green_when_all_checks_pass():
    checks = [{"status": "green"}, {"status": "green"}]
    assert _overall_status(checks) == "green"


def test_firms_confidence_filter_accepts_nominal_high_and_numeric_values():
    assert not _confidence_is_usable("low")
    assert not _confidence_is_usable("29")
    assert _confidence_is_usable("nominal")
    assert _confidence_is_usable("high")
    assert _confidence_is_usable("30")


def test_timeline_validation_keeps_overlapping_forecast_cycles_separate():
    first_run = datetime(2026, 7, 20, tzinfo=timezone.utc)
    second_run = first_run + timedelta(hours=12)
    assets = defaultdict(list)
    for model_run in (first_run, second_run):
        for step in range(0, 13, 3):
            assets["RISICO Local Potential Fireline Intensity"].append(
                {
                    "model_run_time": model_run,
                    "time": model_run + timedelta(hours=step),
                }
            )

    assert _timeline_failures(assets) == []


def test_timeline_validation_reports_gap_with_its_model_run():
    model_run = datetime(2026, 7, 20, tzinfo=timezone.utc)
    assets = {
        "RISICOLEBANON Local PPF Reconstruction": [
            {"model_run_time": model_run, "time": model_run},
            {
                "model_run_time": model_run,
                "time": model_run + timedelta(hours=6),
            },
        ]
    }

    assert _timeline_failures(assets) == [
        {
            "product": "RISICOLEBANON Local PPF Reconstruction",
            "model_run_time": model_run.isoformat(),
            "unexpected_gap_hours": [6],
        }
    ]
