from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.cli import ingest_ecmwf_command


@patch("app.cli._print")
@patch("app.cli.get_risico_settings")
@patch("app.cli.EcmwfOpenWildfireAdapter")
def test_ingest_ecmwf_uses_requested_cycle(adapter_class, get_settings, output):
    adapter = Mock()
    adapter.retrieve.return_value = {"status": "complete"}
    adapter_class.return_value = adapter

    ingest_ecmwf_command(SimpleNamespace(run="2026-07-28T00:00:00Z"))

    adapter.retrieve.assert_called_once_with(
        datetime(2026, 7, 28, 0, 0, tzinfo=timezone.utc)
    )
    output.assert_called_once_with({"status": "complete"})


@patch("app.cli._print")
@patch("app.cli.get_risico_settings")
@patch("app.cli.EcmwfOpenWildfireAdapter")
def test_ingest_ecmwf_latest_defers_cycle_selection(adapter_class, get_settings, output):
    adapter = Mock()
    adapter.retrieve.return_value = {"status": "complete"}
    adapter_class.return_value = adapter

    ingest_ecmwf_command(SimpleNamespace(run="latest"))

    adapter.retrieve.assert_called_once_with(None)
    output.assert_called_once_with({"status": "complete"})
