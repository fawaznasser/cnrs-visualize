from app.risico.validation import _confidence_is_usable, _overall_status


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
