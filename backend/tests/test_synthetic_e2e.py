from app.risico.synthetic import run_small_lebanon_test


def test_small_lebanon_end_to_end(tmp_path):
    report = run_small_lebanon_test(tmp_path)
    assert report["fixture"] is True
    assert report["operational_data"] is False
    assert report["validation"]["crs"] == "EPSG:4326"
    assert len(report["aggregations"]) == 2
