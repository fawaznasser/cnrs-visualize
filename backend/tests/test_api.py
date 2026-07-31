from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.risico.products import FireProductKey, get_product


def test_health_endpoint():
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_data_sources_endpoint(monkeypatch):
    monkeypatch.setattr(db, "fetch_all", lambda *_args, **_kwargs: [])
    response = TestClient(app).get("/data-sources")
    assert response.status_code == 200
    assert response.json() == []


def test_fire_products_latest_run_matches_current_contract(monkeypatch):
    product = get_product(FireProductKey.RISICO_LIBANO)
    current_run_id = uuid4()
    rows = [
        {
            "product_key": product.key.value,
            "run_id": current_run_id,
            "model_run_time": datetime(2026, 7, 27, tzinfo=timezone.utc),
            "execution_mode": "scheduled",
            "status": "complete",
            "processing_version": product.processing_version,
            "configuration_checksum": product.configuration_checksum,
            "started_at": None,
            "completed_at": None,
            "output_count": 1,
            "quality_status": "green",
            "quality_checks": [],
            "error_category": None,
            "error_message": None,
            "metadata": {"role": "authoritative_operational_product"},
        },
        {
            "product_key": product.key.value,
            "run_id": uuid4(),
            "model_run_time": datetime(2026, 7, 26, 12, tzinfo=timezone.utc),
            "execution_mode": "scheduled",
            "status": "complete",
            "processing_version": "risico-2023-7b3dff7ace2f-ppf-v1",
            "configuration_checksum": "legacy-local-contract",
            "started_at": None,
            "completed_at": None,
            "output_count": 10,
            "quality_status": "yellow",
            "quality_checks": [],
            "error_category": None,
            "error_message": None,
            "metadata": {"scientific_equivalence": "unvalidated_neutral_ppf"},
        },
    ]

    def fetch_all(query, *_args, **_kwargs):
        return [] if "FROM datasets" in query else rows

    monkeypatch.setattr(db, "fetch_all", fetch_all)

    response = TestClient(app).get("/risico/fire-products")

    assert response.status_code == 200
    libano = next(
        item
        for item in response.json()["products"]
        if item["key"] == FireProductKey.RISICO_LIBANO.value
    )
    assert libano["latest_run"]["run_id"] == str(current_run_id)
    assert libano["latest_run"]["processing_version"] == product.processing_version
