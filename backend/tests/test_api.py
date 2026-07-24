from fastapi.testclient import TestClient

from app import db
from app.main import app


def test_health_endpoint():
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_data_sources_endpoint(monkeypatch):
    monkeypatch.setattr(db, "fetch_all", lambda *_args, **_kwargs: [])
    response = TestClient(app).get("/data-sources")
    assert response.status_code == 200
    assert response.json() == []
