import hashlib
import json
from datetime import datetime
from typing import Any


def build_cache_key(kind: str, payload: dict[str, Any]) -> str:
    payload_copy = json.loads(json.dumps(payload, default=str, sort_keys=True))
    raw = json.dumps({"kind": kind, "payload": payload_copy}, sort_keys=True)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return f"{kind}:{digest}"


def parse_time(value: str | None):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None