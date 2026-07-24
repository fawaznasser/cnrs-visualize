import hashlib
import mimetypes
import os
import time
from pathlib import Path
from typing import Iterable

import rasterio
import requests
from rasterio.io import MemoryFile

from app.risico.errors import ErrorCategory, PipelineError


HTML_PREFIXES = (b"<!doctype html", b"<html", b"<?xml")


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def deterministic_path(
    root: Path,
    stage: str,
    provider: str,
    product: str,
    run_time: str,
    filename: str,
) -> Path:
    if stage not in {"raw", "interim", "processed", "published", "quarantine"}:
        raise PipelineError(ErrorCategory.CONFIGURATION_ERROR, f"Unsupported storage stage: {stage}")
    safe_parts = [
        part.replace("..", "").replace("\\", "_").replace("/", "_")
        for part in (provider, product, run_time, filename)
    ]
    return root / stage / safe_parts[0] / safe_parts[1] / safe_parts[2] / safe_parts[3]


def _raise_http_error(response: requests.Response) -> None:
    if response.status_code == 401:
        raise PipelineError(ErrorCategory.AUTHENTICATION_FAILED, "Source authentication failed")
    if response.status_code == 403:
        raise PipelineError(ErrorCategory.ACCESS_FORBIDDEN, "Source access is forbidden")
    if response.status_code == 404:
        raise PipelineError(ErrorCategory.PRODUCT_NOT_FOUND, "Source product was not found")
    if response.status_code == 429:
        raise PipelineError(ErrorCategory.RATE_LIMITED, "Source rate limit reached", retryable=True)
    if response.status_code >= 500:
        raise PipelineError(ErrorCategory.SOURCE_UNAVAILABLE, f"Source returned HTTP {response.status_code}", retryable=True)
    response.raise_for_status()


def atomic_download(
    session: requests.Session,
    url: str,
    target: Path,
    *,
    timeout_seconds: int,
    retries: int,
    expected_content_types: Iterable[str] = (),
    minimum_bytes: int = 1,
) -> tuple[Path, str, int, str]:
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + ".part")
    expected = tuple(expected_content_types)
    last_error: Exception | None = None

    for attempt in range(retries):
        try:
            with session.get(url, stream=True, timeout=timeout_seconds) as response:
                _raise_http_error(response)
                content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                if expected and not any(content_type.startswith(item.lower()) for item in expected):
                    raise PipelineError(
                        ErrorCategory.INVALID_CONTENT_TYPE,
                        f"Expected {expected}, received {content_type or 'unknown'}",
                    )
                byte_count = 0
                with part.open("wb") as handle:
                    for chunk in response.iter_content(1024 * 1024):
                        if chunk:
                            handle.write(chunk)
                            byte_count += len(chunk)
                    handle.flush()
                    os.fsync(handle.fileno())
                if byte_count < minimum_bytes:
                    raise PipelineError(ErrorCategory.CORRUPT_FILE, f"Downloaded file is only {byte_count} bytes")
                prefix = part.read_bytes()[:64].lower().lstrip()
                if any(prefix.startswith(marker) for marker in HTML_PREFIXES):
                    raise PipelineError(
                        ErrorCategory.INVALID_CONTENT_TYPE,
                        "Source returned an HTML/XML error document instead of data",
                    )
                checksum = sha256_file(part)
                part.replace(target)
                return target, checksum, byte_count, content_type
        except (requests.RequestException, PipelineError) as exc:
            last_error = exc
            if part.exists():
                part.unlink()
            retryable = not isinstance(exc, PipelineError) or exc.retryable
            if not retryable or attempt + 1 >= retries:
                raise
            time.sleep(min(60, 2 ** attempt))

    raise PipelineError(ErrorCategory.SOURCE_UNAVAILABLE, str(last_error or "Download failed"), retryable=True)


def validate_raster(path: Path) -> dict:
    try:
        with rasterio.open(path) as src:
            if src.width <= 0 or src.height <= 0 or src.count <= 0:
                raise PipelineError(ErrorCategory.CORRUPT_FILE, "Raster has invalid dimensions")
            if src.crs is None:
                raise PipelineError(ErrorCategory.CORRUPT_FILE, "Raster has no CRS")
            return {
                "driver": src.driver,
                "width": src.width,
                "height": src.height,
                "count": src.count,
                "crs": src.crs.to_string(),
                "bounds": tuple(src.bounds),
                "nodata": src.nodata,
            }
    except rasterio.errors.RasterioError as exc:
        raise PipelineError(ErrorCategory.CORRUPT_FILE, f"Raster validation failed: {exc}") from exc


def validate_raster_bytes(content: bytes) -> dict:
    prefix = content[:64].lower().lstrip()
    if any(prefix.startswith(marker) for marker in HTML_PREFIXES):
        raise PipelineError(ErrorCategory.INVALID_CONTENT_TYPE, "Response is an error document, not raster data")
    try:
        with MemoryFile(content) as memory_file:
            with memory_file.open() as src:
                return {
                    "driver": src.driver,
                    "width": src.width,
                    "height": src.height,
                    "count": src.count,
                    "crs": src.crs.to_string() if src.crs else None,
                }
    except rasterio.errors.RasterioError as exc:
        guessed = mimetypes.guess_type("response.tif")[0]
        raise PipelineError(ErrorCategory.CORRUPT_FILE, f"Response is not readable raster data ({guessed}): {exc}") from exc
