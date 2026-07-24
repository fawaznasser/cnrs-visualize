import json
import re
from copy import deepcopy
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


SECRET_KEYS = {
    "authorization",
    "cookie",
    "set-cookie",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "apikey",
    "key",
    "signature",
    "sig",
    "password",
    "passwd",
    "secret",
    "x-api-key",
}
SENSITIVE_QUERY_FRAGMENTS = ("token", "key", "sig", "auth", "password", "secret", "credential")
EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
BEARER_RE = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+")


def is_secret_key(key: str) -> bool:
    lowered = key.strip().lower()
    return lowered in SECRET_KEYS or any(fragment in lowered for fragment in SENSITIVE_QUERY_FRAGMENTS)


def redact_text(value: str) -> str:
    value = BEARER_RE.sub(r"\1 [REDACTED]", value)
    return EMAIL_RE.sub("[REDACTED_EMAIL]", value)


def redact_url(url: str) -> str:
    try:
        split = urlsplit(url)
        query = [
            (key, "[REDACTED]" if is_secret_key(key) else redact_text(value))
            for key, value in parse_qsl(split.query, keep_blank_values=True)
        ]
        hostname = split.hostname or ""
        port = f":{split.port}" if split.port else ""
        netloc = f"{hostname}{port}"
        return urlunsplit((split.scheme, netloc, split.path, urlencode(query), split.fragment))
    except ValueError:
        return redact_text(url)


def redact_mapping(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(key): "[REDACTED]" if is_secret_key(str(key)) else redact_mapping(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_mapping(item) for item in value]
    if isinstance(value, str):
        if value.startswith(("http://", "https://")):
            return redact_url(value)
        return redact_text(value)
    return deepcopy(value)


def redacted_json(value: Any) -> str:
    return json.dumps(redact_mapping(value), sort_keys=True)
