import os
import re
import shutil
import hashlib
from pathlib import Path
from urllib.parse import urlparse

import requests
import rasterio
from rasterio.warp import reproject, Resampling
from rio_cogeo.cogeo import cog_translate
from rio_cogeo.profiles import cog_profiles


DEFAULT_DATA_DIR = "/data"


def data_dir() -> Path:
    return Path(os.getenv("DATA_DIR", DEFAULT_DATA_DIR))


def _safe_filename(value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    suffix = Path(urlparse(value).path).name or "asset"
    return f"{digest}-{suffix}"


def _is_remote(uri: str) -> bool:
    return uri.startswith("http://") or uri.startswith("https://")


def _is_file_uri(uri: str) -> bool:
    return uri.startswith("file://")


def uri_to_path(uri: str) -> Path:
    if _is_file_uri(uri):
        return Path(uri.replace("file://", "", 1))
    return Path(uri)


def ensure_local_copy(uri: str) -> Path:
    target_root = data_dir() / "raw"
    target_root.mkdir(parents=True, exist_ok=True)

    if _is_remote(uri):
        filename = _safe_filename(uri)
        target = target_root / filename
        if target.exists():
            return target
        with requests.get(uri, stream=True, timeout=120) as response:
            response.raise_for_status()
            with open(target, "wb") as handle:
                shutil.copyfileobj(response.raw, handle)
        return target

    path = uri_to_path(uri)
    if path.exists():
        return path

    raise FileNotFoundError(f"Asset not found: {uri}")


def to_cog(source_path: Path, output_name: str | None = None) -> Path:
    target_root = data_dir() / "cog"
    target_root.mkdir(parents=True, exist_ok=True)
    output_name = output_name or source_path.stem
    target = target_root / f"{output_name}.tif"

    profile = cog_profiles.get("deflate")
    with rasterio.open(source_path) as src:
        cog_translate(src, target, profile, in_memory=False)
    return target


def align_to_reference(src_path: Path, reference_path: Path) -> tuple[rasterio.DatasetReader, dict]:
    src = rasterio.open(src_path)
    ref = rasterio.open(reference_path)

    if (
        src.crs == ref.crs
        and src.transform == ref.transform
        and src.width == ref.width
        and src.height == ref.height
    ):
        return src, src.profile

    profile = ref.profile.copy()
    profile.update(dtype=src.dtypes[0], count=src.count)
    data = rasterio.band(src, 1)
    dest = rasterio.band(ref, 1)

    # We'll reproject later using rasterio.warp.reproject into an array.
    return src, profile


def reproject_to_match(src_dataset, reference_dataset):
    profile = reference_dataset.profile.copy()
    profile.update(dtype=src_dataset.dtypes[0], count=1)
    import numpy as np

    data = np.zeros((reference_dataset.height, reference_dataset.width), dtype=src_dataset.dtypes[0])
    reproject(
        source=rasterio.band(src_dataset, 1),
        destination=data,
        src_transform=src_dataset.transform,
        src_crs=src_dataset.crs,
        dst_transform=reference_dataset.transform,
        dst_crs=reference_dataset.crs,
        resampling=Resampling.bilinear,
    )
    return data, profile
