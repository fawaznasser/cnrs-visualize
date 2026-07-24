import json

from app.risico.discovery import analyze_har, parse_capabilities


def test_har_ranks_wcs_above_wms_and_redacts(tmp_path):
    har = {
        "log": {
            "entries": [
                {
                    "request": {
                        "method": "GET",
                        "url": "https://example.test/geoserver/wms?service=WMS&request=GetMap&layers=fire:RISICO_LIBANO&token=secret",
                        "headers": [{"name": "Authorization", "value": "Bearer secret"}],
                    },
                    "response": {"status": 200, "content": {"mimeType": "image/png", "text": ""}},
                },
                {
                    "request": {
                        "method": "GET",
                        "url": "https://example.test/geoserver/wcs?service=WCS&request=GetCoverage&coverageId=fire:RISICO_LIBANO",
                        "headers": [],
                    },
                    "response": {"status": 200, "content": {"mimeType": "image/tiff", "text": ""}},
                },
            ]
        }
    }
    path = tmp_path / "sample.har"
    path.write_text(json.dumps(har), encoding="utf-8")
    report = analyze_har(path, ("RISICO", "LIBANO"))
    assert report["secrets_redacted"] is True
    assert report["candidates"][0]["service_type"] == "WCS_GETCOVERAGE"
    assert report["candidates"][0]["supports_numeric_data"] is True
    assert report["candidates"][-1]["recommended_action"] == "Visualization only"
    serialized = json.dumps(report)
    assert "token=secret" not in serialized
    assert "Bearer secret" not in serialized


def test_capabilities_extracts_matching_coverage():
    xml = b"""<?xml version="1.0"?>
    <wcs:Capabilities xmlns:wcs="http://www.opengis.net/wcs/2.0">
      <wcs:Contents>
        <wcs:CoverageSummary>
          <wcs:CoverageId>fire:RISICOLEBANON_AGGR_2024</wcs:CoverageId>
          <wcs:Title>RISICO Lebanon aggregate</wcs:Title>
        </wcs:CoverageSummary>
      </wcs:Contents>
    </wcs:Capabilities>"""
    report = parse_capabilities(xml, "https://example.test/wcs", ("RISICO", "LEBANON"))
    assert report["service_type"] == "WCS"
    assert report["layer_count"] == 1
    assert report["layers"][0]["supports_numeric_data"] is True


def test_capabilities_extracts_risico_world_aliases():
    xml = b"""<?xml version="1.0"?>
    <wcs:Capabilities xmlns:wcs="http://www.opengis.net/wcs/2.0">
      <wcs:Contents>
        <wcs:CoverageSummary>
          <wcs:CoverageId>fire:FDI_MONDO</wcs:CoverageId>
          <wcs:Title>RISICO World</wcs:Title>
        </wcs:CoverageSummary>
      </wcs:Contents>
    </wcs:Capabilities>"""
    report = parse_capabilities(
        xml,
        "https://example.test/wcs",
        ("RISICO WORLD", "RISICO_WORLD", "FDI MONDO"),
    )
    assert report["layer_count"] == 1
    assert report["layers"][0]["layer_name"] == "fire:FDI_MONDO"
    assert report["layers"][0]["supports_numeric_data"] is True
