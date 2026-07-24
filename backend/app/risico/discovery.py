import base64
import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from xml.etree import ElementTree

import requests

from app.risico.config import RisicoSettings
from app.risico.errors import ErrorCategory, PipelineError
from app.risico.models import DiscoveryCandidate
from app.risico.security import redact_mapping, redact_text, redact_url
from app.risico.storage import validate_raster_bytes


SERVICE_PATTERNS = (
    ("WCS", re.compile(r"(?i)(service=wcs|/wcs(?:/|$|\?))")),
    ("WFS", re.compile(r"(?i)(service=wfs|/wfs(?:/|$|\?))")),
    ("WMS", re.compile(r"(?i)(service=wms|/wms(?:/|$|\?))")),
    ("GEOSERVER_REST", re.compile(r"(?i)/geoserver/rest(?:/|$)")),
    ("DDS", re.compile(r"(?i)(/dds(?:/|$)|opendap|\.dds(?:$|\?))")),
    ("NETCDF", re.compile(r"(?i)\.(nc|nc4|cdf)(?:$|\?)")),
    ("GRIB", re.compile(r"(?i)\.(grib|grb|grib2|grb2)(?:$|\?)")),
    ("GEOTIFF", re.compile(r"(?i)\.(tif|tiff)(?:$|\?)")),
    ("JSON_API", re.compile(r"(?i)(application/json|/api/|\.json(?:$|\?))")),
)
SECRET_HEADER_NAMES = {"authorization", "cookie", "set-cookie", "x-api-key", "proxy-authorization"}


def _query(url: str) -> dict[str, list[str]]:
    return {key.lower(): values for key, values in parse_qs(urlsplit(url).query).items()}


def _operation(url: str, request_body: str = "") -> str:
    values = _query(url)
    request = " ".join(values.get("request", []))
    combined = f"{url} {request_body} {request}".lower()
    for name in ("getcoverage", "describecoverage", "getfeatureinfo", "getmap", "getfeature", "getcapabilities"):
        if name in combined:
            return name.upper()
    return ""


def _service_type(url: str, content_type: str, body: str) -> str:
    combined = f"{url} {content_type} {body[:2000]}"
    operation = _operation(url, body)
    for service, pattern in SERVICE_PATTERNS:
        if pattern.search(combined):
            if service in {"WMS", "WCS", "WFS"} and operation:
                return f"{service}_{operation}"
            return service
    return "UNKNOWN"


def _classification(service_type: str, content_type: str) -> tuple[bool, int, str, str]:
    content_type = content_type.lower()
    if service_type in {"NETCDF", "GRIB", "GEOTIFF", "DDS", "JSON_API"}:
        return True, 1, "Download numerical source", "The response can preserve numerical values and metadata."
    if service_type.startswith("WCS_"):
        return True, 2, "Use WCS GetCoverage", "WCS GetCoverage is intended for numerical raster access."
    if service_type.startswith("WFS_") or service_type == "WFS":
        return True, 3, "Inspect WFS schema and numerical attributes", "WFS can carry numerical feature attributes."
    if "GETFEATUREINFO" in service_type:
        return False, 4, "Use only for point validation", "GetFeatureInfo is limited to inspection, not gridded processing."
    if "GETMAP" in service_type or service_type == "WMS" or content_type.startswith("image/"):
        return False, 5, "Visualization only", "Rendered WMS images encode values as colors and are unsuitable for calculations."
    return False, 5, "Inspect metadata", "The endpoint type is not sufficient to establish numerical suitability."


def _search_layer_names(text: str, terms: tuple[str, ...]) -> list[str]:
    candidates = set()
    decoded = redact_text(text)
    for term in terms:
        pattern = re.compile(rf"(?i)[A-Za-z0-9_.:-]*{re.escape(term)}[A-Za-z0-9_.: -]*")
        for match in pattern.findall(decoded):
            cleaned = " ".join(match.split()).strip(" :-")
            if cleaned:
                candidates.add(cleaned[:240])
    return sorted(candidates)


def _decode_har_content(content: dict[str, Any]) -> str:
    text = content.get("text") or ""
    if content.get("encoding") == "base64":
        try:
            return base64.b64decode(text).decode("utf-8", errors="replace")
        except (ValueError, TypeError):
            return ""
    return str(text)


def analyze_har(path: Path, search_terms: tuple[str, ...]) -> dict:
    document = json.loads(path.read_text(encoding="utf-8"))
    entries = document.get("log", {}).get("entries", [])
    results: list[DiscoveryCandidate] = []

    for entry in entries:
        request = entry.get("request", {})
        response = entry.get("response", {})
        url = str(request.get("url") or "")
        post_text = str(request.get("postData", {}).get("text") or "")
        response_content = response.get("content", {})
        response_text = _decode_har_content(response_content)
        content_type = str(response_content.get("mimeType") or "")
        service_type = _service_type(url, content_type, f"{post_text}\n{response_text}")
        layer_names = _search_layer_names(
            f"{url}\n{post_text}\n{response_text}",
            search_terms,
        )
        if service_type == "UNKNOWN" and not layer_names:
            continue
        numeric, rank, action, reason = _classification(service_type, content_type)
        headers = {
            str(item.get("name", "")): (
                "[REDACTED]"
                if str(item.get("name", "")).lower() in SECRET_HEADER_NAMES
                else redact_text(str(item.get("value", "")))
            )
            for item in request.get("headers", [])
        }
        base_metadata = {
            "method": request.get("method"),
            "status": response.get("status"),
            "headers": redact_mapping(headers),
            "candidate_layers": layer_names,
            "response_size": response_content.get("size"),
        }
        if layer_names:
            for layer_name in layer_names:
                results.append(
                    DiscoveryCandidate(
                        service_type=service_type,
                        base_url=redact_url(url),
                        layer_name=layer_name,
                        supports_numeric_data=numeric,
                        authentication_required=any(
                            str(item.get("name", "")).lower() in SECRET_HEADER_NAMES
                            for item in request.get("headers", [])
                        ),
                        recommended_action=action,
                        suitability_reason=reason,
                        response_content_type=content_type or None,
                        rank=rank,
                        metadata=base_metadata,
                    )
                )
        else:
            results.append(
                DiscoveryCandidate(
                    service_type=service_type,
                    base_url=redact_url(url),
                    supports_numeric_data=numeric,
                    authentication_required=any(
                        str(item.get("name", "")).lower() in SECRET_HEADER_NAMES
                        for item in request.get("headers", [])
                    ),
                    recommended_action=action,
                    suitability_reason=reason,
                    response_content_type=content_type or None,
                    rank=rank,
                    metadata=base_metadata,
                )
            )

    deduplicated: dict[tuple[str, str, str | None], DiscoveryCandidate] = {}
    for result in results:
        key = (result.service_type, result.base_url, result.layer_name)
        deduplicated[key] = result
    ranked = sorted(deduplicated.values(), key=lambda item: (item.rank, item.service_type, item.layer_name or ""))
    return {
        "source_file": path.name,
        "search_terms": list(search_terms),
        "candidate_count": len(ranked),
        "secrets_redacted": True,
        "candidates": [item.model_dump(mode="json") for item in ranked],
    }


def analyze_request_list(path: Path, search_terms: tuple[str, ...]) -> dict:
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    entries = []
    for line in lines:
        service_type = _service_type(line, "", "")
        layer_names = _search_layer_names(line, search_terms)
        if service_type == "UNKNOWN" and not layer_names:
            continue
        numeric, rank, action, reason = _classification(service_type, "")
        entries.append(
            DiscoveryCandidate(
                service_type=service_type,
                base_url=redact_url(line),
                layer_name=layer_names[0] if layer_names else None,
                supports_numeric_data=numeric,
                recommended_action=action,
                suitability_reason=reason,
                rank=rank,
            ).model_dump(mode="json")
        )
    return {
        "source_file": path.name,
        "search_terms": list(search_terms),
        "candidate_count": len(entries),
        "secrets_redacted": True,
        "candidates": entries,
    }


class GeoServerClient:
    def __init__(self, base_url: str, settings: RisicoSettings):
        self.base_url = base_url
        self.settings = settings
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "cnrs-risico-pipeline/1.0"})
        if settings.dewetra_bearer_token:
            self.session.headers["Authorization"] = f"Bearer {settings.dewetra_bearer_token}"
        elif settings.dewetra_username and settings.dewetra_password:
            self.session.auth = (settings.dewetra_username, settings.dewetra_password)
        if settings.dewetra_cookie_file:
            self._load_cookie_file(settings.dewetra_cookie_file)

    def _load_cookie_file(self, path: Path) -> None:
        if not path.exists():
            raise PipelineError(ErrorCategory.CONFIGURATION_ERROR, f"Cookie file does not exist: {path}")
        document = json.loads(path.read_text(encoding="utf-8"))
        for item in document:
            if item.get("name") and item.get("value"):
                self.session.cookies.set(item["name"], item["value"], domain=item.get("domain"))

    def _request(self, params: dict[str, Any]) -> requests.Response:
        last_error: Exception | None = None
        for attempt in range(self.settings.request_retries):
            try:
                response = self.session.get(
                    self.base_url,
                    params=params,
                    timeout=self.settings.request_timeout_seconds,
                )
                if response.status_code == 401:
                    raise PipelineError(ErrorCategory.AUTHENTICATION_FAILED, "OGC authentication failed")
                if response.status_code == 403:
                    raise PipelineError(ErrorCategory.ACCESS_FORBIDDEN, "OGC access forbidden")
                if response.status_code == 429:
                    raise PipelineError(ErrorCategory.RATE_LIMITED, "OGC rate limit reached", retryable=True)
                if response.status_code >= 500:
                    raise PipelineError(
                        ErrorCategory.SOURCE_UNAVAILABLE,
                        f"OGC service returned HTTP {response.status_code}",
                        retryable=True,
                    )
                response.raise_for_status()
                return response
            except (requests.RequestException, PipelineError) as exc:
                last_error = exc
                if isinstance(exc, PipelineError) and not exc.retryable:
                    raise
                if attempt + 1 >= self.settings.request_retries:
                    raise PipelineError(ErrorCategory.SOURCE_UNAVAILABLE, str(exc), retryable=True) from exc
        raise PipelineError(ErrorCategory.SOURCE_UNAVAILABLE, str(last_error or "OGC request failed"))

    def get_capabilities(self, service: str, version: str | None = None) -> bytes:
        params = {"service": service.upper(), "request": "GetCapabilities"}
        if version:
            params["version"] = version
        response = self._request(params)
        content_type = response.headers.get("content-type", "").lower()
        if "html" in content_type:
            raise PipelineError(ErrorCategory.INVALID_CONTENT_TYPE, "Capabilities returned HTML")
        return response.content

    def describe_coverage(self, coverage_id: str, version: str = "2.0.1") -> bytes:
        response = self._request(
            {
                "service": "WCS",
                "version": version,
                "request": "DescribeCoverage",
                "coverageId": coverage_id,
            }
        )
        return response.content

    def get_coverage(
        self,
        coverage_id: str,
        *,
        bbox: tuple[float, float, float, float] | None = None,
        crs: str | None = None,
        width: int | None = None,
        height: int | None = None,
        resolution: tuple[float, float] | None = None,
        time_value: str | None = None,
        output_format: str = "image/tiff",
        version: str = "2.0.1",
    ) -> tuple[bytes, dict]:
        params: dict[str, Any] = {
            "service": "WCS",
            "version": version,
            "request": "GetCoverage",
            "coverageId": coverage_id,
            "format": output_format,
        }
        if bbox:
            west, south, east, north = bbox
            params["subset"] = [f"Long({west},{east})", f"Lat({south},{north})"]
        if crs:
            params["outputCrs"] = crs
        if width:
            params["width"] = width
        if height:
            params["height"] = height
        if resolution:
            params["resx"], params["resy"] = resolution
        if time_value:
            params.setdefault("subset", [])
            params["subset"].append(f'time("{time_value}")')
        response = self._request(params)
        content_type = response.headers.get("content-type", "").split(";")[0].lower()
        if not any(value in content_type for value in ("tiff", "geotiff", "netcdf", "grib", "octet-stream")):
            raise PipelineError(
                ErrorCategory.INVALID_CONTENT_TYPE,
                f"GetCoverage returned {content_type or 'unknown content type'}",
            )
        validation = validate_raster_bytes(response.content) if "tiff" in content_type else {"content_type": content_type}
        return response.content, validation

    def get_map(
        self,
        layer: str,
        bbox: tuple[float, float, float, float],
        *,
        crs: str = "EPSG:4326",
        width: int = 1024,
        height: int = 1024,
        time_value: str | None = None,
        style: str = "",
        image_format: str = "image/png",
    ) -> bytes:
        params: dict[str, Any] = {
            "service": "WMS",
            "version": "1.3.0",
            "request": "GetMap",
            "layers": layer,
            "styles": style,
            "bbox": ",".join(str(value) for value in bbox),
            "crs": crs,
            "width": width,
            "height": height,
            "format": image_format,
            "transparent": "true",
        }
        if time_value:
            params["time"] = time_value
        response = self._request(params)
        if not response.headers.get("content-type", "").lower().startswith("image/"):
            raise PipelineError(ErrorCategory.INVALID_CONTENT_TYPE, "GetMap did not return an image")
        return response.content

    def get_feature_info(
        self,
        layer: str,
        bbox: tuple[float, float, float, float],
        x: int,
        y: int,
        *,
        width: int = 101,
        height: int = 101,
        crs: str = "EPSG:4326",
        info_format: str = "application/json",
    ) -> Any:
        response = self._request(
            {
                "service": "WMS",
                "version": "1.3.0",
                "request": "GetFeatureInfo",
                "layers": layer,
                "query_layers": layer,
                "bbox": ",".join(str(value) for value in bbox),
                "crs": crs,
                "width": width,
                "height": height,
                "i": x,
                "j": y,
                "info_format": info_format,
            }
        )
        return response.json() if "json" in response.headers.get("content-type", "").lower() else response.text


def parse_capabilities(content: bytes, base_url: str, search_terms: tuple[str, ...]) -> dict:
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError as exc:
        raise PipelineError(ErrorCategory.CORRUPT_FILE, f"Invalid capabilities XML: {exc}") from exc

    service_hint = root.tag.split("}")[-1].replace("_Capabilities", "").replace("Capabilities", "").upper()
    if "WMS" in root.tag.upper():
        service_hint = "WMS"
    elif "WCS" in root.tag.upper():
        service_hint = "WCS"
    elif "WFS" in root.tag.upper():
        service_hint = "WFS"

    layers = []
    for element in root.iter():
        local = element.tag.split("}")[-1]
        if local not in {"Layer", "CoverageSummary", "FeatureType"}:
            continue
        values: dict[str, str] = {}
        for child in element.iter():
            child_local = child.tag.split("}")[-1]
            if child_local in {"Name", "Title", "Abstract", "CoverageId"} and child.text:
                values.setdefault(child_local, child.text.strip())
        name = values.get("CoverageId") or values.get("Name")
        searchable = f"{name or ''} {values.get('Title', '')} {values.get('Abstract', '')}".lower()
        if not name or not any(term.lower() in searchable for term in search_terms):
            continue
        numeric = service_hint in {"WCS", "WFS"}
        supported_crs = sorted({
            child.text.strip()
            for child in element.iter()
            if child.tag.split("}")[-1] in {"CRS", "SRS", "SupportedCRS"}
            and child.text
            and child.text.strip()
        })
        styles = sorted({
            child.text.strip()
            for style in element.iter()
            if style.tag.split("}")[-1] == "Style"
            for child in style.iter()
            if child.tag.split("}")[-1] == "Name" and child.text and child.text.strip()
        })
        time_values = []
        time_dimension = False
        for child in element.iter():
            child_local = child.tag.split("}")[-1]
            child_name = str(child.attrib.get("name", "")).lower()
            if child_local in {"Dimension", "Extent"} and child_name == "time":
                time_dimension = True
                if child.text:
                    time_values.extend(value.strip() for value in child.text.split(",") if value.strip())
        bbox = None
        for child in element.iter():
            child_local = child.tag.split("}")[-1]
            if child_local == "EX_GeographicBoundingBox":
                values_by_name = {
                    grandchild.tag.split("}")[-1]: grandchild.text
                    for grandchild in child
                    if grandchild.text
                }
                try:
                    bbox = [
                        float(values_by_name["westBoundLongitude"]),
                        float(values_by_name["southBoundLatitude"]),
                        float(values_by_name["eastBoundLongitude"]),
                        float(values_by_name["northBoundLatitude"]),
                    ]
                except (KeyError, TypeError, ValueError):
                    bbox = None
                break
            if child_local in {"WGS84BoundingBox", "Envelope"}:
                lower = next(
                    (item.text for item in child.iter() if item.tag.split("}")[-1] == "LowerCorner" and item.text),
                    None,
                )
                upper = next(
                    (item.text for item in child.iter() if item.tag.split("}")[-1] == "UpperCorner" and item.text),
                    None,
                )
                if lower and upper:
                    try:
                        lower_values = [float(value) for value in lower.split()]
                        upper_values = [float(value) for value in upper.split()]
                        bbox = [lower_values[0], lower_values[1], upper_values[0], upper_values[1]]
                    except (ValueError, IndexError):
                        bbox = None
                    break
        layers.append(
            {
                "provider": "GeoServer/OGC",
                "layer_name": name,
                "layer_title": values.get("Title"),
                "abstract": values.get("Abstract"),
                "service_type": service_hint,
                "base_endpoint": redact_url(base_url),
                "bounding_box": bbox,
                "native_crs": supported_crs[0] if supported_crs else None,
                "supported_crs": supported_crs,
                "time_dimension": time_dimension,
                "available_timestamps": time_values,
                "styles": styles,
                "data_classification": "numerical" if numeric else "rendered",
                "supports_numeric_data": numeric,
                "recommended_action": (
                    "Use GetCoverage" if service_hint == "WCS"
                    else "Inspect numerical attributes" if service_hint == "WFS"
                    else "Visualization only; locate WCS or downloadable data"
                ),
            }
        )
    return {
        "service_type": service_hint,
        "base_url": redact_url(base_url),
        "layer_count": len(layers),
        "layers": layers,
        "secrets_redacted": True,
        "source_checksum": hashlib.sha256(content).hexdigest(),
    }


def persist_discovered_layers(report: dict, raw_metadata_path: str | None = None) -> int:
    from datetime import datetime
    from psycopg.types.json import Json

    from app import db

    count = 0
    with db.get_conn() as conn:
        with conn.cursor() as cur:
            for layer in report.get("layers", []):
                bbox = layer.get("bounding_box")
                timestamps = []
                for value in layer.get("available_timestamps") or []:
                    if "/" in value:
                        continue
                    try:
                        timestamps.append(datetime.fromisoformat(value.replace("Z", "+00:00")))
                    except ValueError:
                        continue
                cur.execute(
                    """
                    INSERT INTO source_services (
                        provider, layer_name, layer_title, abstract, service_type,
                        base_endpoint, bbox, native_crs, supported_crs, time_dimension,
                        available_timestamps, style, data_classification, authentication_required,
                        source_checksum,
                        raw_metadata_path, metadata
                    ) VALUES (
                        %(provider)s, %(layer_name)s, %(layer_title)s, %(abstract)s,
                        %(service_type)s, %(base_endpoint)s,
                        CASE WHEN %(bbox)s::jsonb IS NULL THEN NULL ELSE
                            ST_MakeEnvelope(
                                (%(bbox)s::jsonb->>0)::double precision,
                                (%(bbox)s::jsonb->>1)::double precision,
                                (%(bbox)s::jsonb->>2)::double precision,
                                (%(bbox)s::jsonb->>3)::double precision,
                                4326
                            )
                        END,
                        %(native_crs)s, %(supported_crs)s, %(time_dimension)s,
                        %(timestamps)s, %(style)s, %(classification)s, %(authentication_required)s,
                        %(source_checksum)s,
                        %(raw_metadata_path)s, %(metadata)s
                    )
                    ON CONFLICT (service_type, base_endpoint, layer_name) DO UPDATE
                    SET layer_title = EXCLUDED.layer_title,
                        abstract = EXCLUDED.abstract,
                        bbox = EXCLUDED.bbox,
                        native_crs = EXCLUDED.native_crs,
                        supported_crs = EXCLUDED.supported_crs,
                        time_dimension = EXCLUDED.time_dimension,
                        available_timestamps = EXCLUDED.available_timestamps,
                        style = EXCLUDED.style,
                        data_classification = EXCLUDED.data_classification,
                        source_checksum = EXCLUDED.source_checksum,
                        raw_metadata_path = EXCLUDED.raw_metadata_path,
                        metadata = EXCLUDED.metadata,
                        updated_at = now()
                    """,
                    {
                        "provider": layer.get("provider") or "GeoServer/OGC",
                        "layer_name": layer.get("layer_name"),
                        "layer_title": layer.get("layer_title"),
                        "abstract": layer.get("abstract"),
                        "service_type": layer.get("service_type") or report.get("service_type"),
                        "base_endpoint": layer.get("base_endpoint") or report.get("base_url"),
                        "bbox": Json(bbox) if bbox else None,
                        "native_crs": layer.get("native_crs"),
                        "supported_crs": layer.get("supported_crs") or [],
                        "time_dimension": bool(layer.get("time_dimension")),
                        "timestamps": timestamps,
                        "style": ",".join(layer.get("styles") or []),
                        "classification": layer.get("data_classification") or "unknown",
                        "authentication_required": bool(layer.get("authentication_required")),
                        "source_checksum": report.get("source_checksum"),
                        "raw_metadata_path": raw_metadata_path,
                        "metadata": Json(layer),
                    },
                )
                count += 1
        conn.commit()
    return count
