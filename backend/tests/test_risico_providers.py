from datetime import datetime, timezone

from app.risico.providers import latest_ecmwf_cycle


def test_latest_ecmwf_cycle_uses_full_ifs_runs_only():
    now = datetime(2026, 7, 20, 20, 0, tzinfo=timezone.utc)

    assert latest_ecmwf_cycle(now) == datetime(2026, 7, 20, 12, 0, tzinfo=timezone.utc)


def test_latest_ecmwf_cycle_rolls_back_across_midnight():
    now = datetime(2026, 7, 20, 6, 0, tzinfo=timezone.utc)

    assert latest_ecmwf_cycle(now) == datetime(2026, 7, 19, 12, 0, tzinfo=timezone.utc)
