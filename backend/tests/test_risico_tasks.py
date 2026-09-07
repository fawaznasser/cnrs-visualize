from datetime import datetime, timedelta, timezone

from app.risico.tasks import _forecast_freshness, _quality_report_details, ingest_firms


class QualitySettings:
    lebanon_bbox = (34.5, 32.8, 37.0, 35.2)


def test_forecast_freshness_uses_model_cycle_and_never_negative_latency():
    now = datetime(2026, 7, 29, 12, tzinfo=timezone.utc)

    assert _forecast_freshness(now, now - timedelta(hours=6)) == (
        "green",
        6 * 3600,
    )
    assert _forecast_freshness(now, now - timedelta(hours=24)) == (
        "yellow",
        24 * 3600,
    )
    assert _forecast_freshness(now, now + timedelta(hours=3)) == ("green", 0)


def test_quality_report_details_are_json_serializable():
    now = datetime(2026, 7, 29, 12, tzinfo=timezone.utc)
    details = _quality_report_details(
        QualitySettings(),
        {"latest_valid_time": now, "latest_retrieval": now + timedelta(minutes=5)},
    )

    assert details["latest_valid_time"] == "2026-07-29T12:00:00+00:00"
    assert details["latest_retrieval_time"] == "2026-07-29T12:05:00+00:00"


def test_ingest_firms_caps_area_queries_at_five_days(monkeypatch):
    requested_days = []

    class FakeClient:
        def __init__(self, *_args, **_kwargs):
            pass

        def fetch_area(self, _bbox, *, days, source):
            requested_days.append((days, source))
            return []

    class FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def cursor(self):
            return FakeCursor()

        def commit(self):
            return None

    monkeypatch.setattr("app.risico.tasks.FirmsClient", FakeClient)
    monkeypatch.setattr("app.risico.tasks.db.get_conn", FakeConnection)

    result = ingest_firms.run(hours=240, sources=["VIIRS_SNPP_NRT"])

    assert requested_days == [(5, "VIIRS_SNPP_NRT")]
    assert result["source_errors"] == {}
