from collections import defaultdict
from datetime import datetime, timedelta, timezone

from app.risico.validation import (
    _asset_constraint,
    _confidence_is_usable,
    _core_product_freshness_check,
    _is_required_variable,
    _local_scientific_configuration_check,
    _overall_status,
    _timeline_failures,
)


class ScientificSettings:
    risico_warm_state_mode = "cold_start"
    risico_ppf_path = None
    risico_profile = "research_unvalidated"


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


def test_core_product_freshness_reports_stale_and_missing_products():
    now = datetime(2026, 8, 3, 12, tzinfo=timezone.utc)
    check = _core_product_freshness_check(
        [
            {
                "product_key": "risicolebanon",
                "model_run_time": now - timedelta(hours=40),
            }
        ],
        now=now,
    )

    assert check["status"] == "red"
    assert {item["status"] for item in check["details"]["products"]} == {"red"}


def test_local_scientific_configuration_exposes_uncalibrated_inputs():
    check = _local_scientific_configuration_check(ScientificSettings())

    assert check["status"] == "yellow"
    assert len(check["details"]["issues"]) == 3


def test_multivariable_risicolebanon_assets_use_variable_specific_ranges():
    assert _asset_constraint("RISICOLEBANON", "V") == (0.0, None)
    assert _asset_constraint("RISICOLEBANON", "dffm") == (0.0, 100.0)
    assert _asset_constraint("RISICOLEBANON", "W") == (0.0, 7.0)
    assert _asset_constraint("RISICOLEBANON", "unknown") is None


def test_local_aggregate_accepts_all_configured_resolution_statistics():
    assert _asset_constraint("RISICOLEBANON_AGGR", "CAZA__P75_MEAN_V") == (
        0.0,
        None,
    )


def test_authoritative_aggregate_accepts_namespaced_variable_key():
    assert _asset_constraint(
        "RISICO LIBANO AGGR",
        "MOHAFAZA__GEN-PERC75-V",
    ) == (0.0, None)
    assert _is_required_variable(
        "RISICO LIBANO AGGR",
        "MOHAFAZA__GEN-PERC75-V",
    )
    assert not _is_required_variable(
        "RISICO LIBANO AGGR",
        "MOHAFAZA__OTHER",
    )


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
