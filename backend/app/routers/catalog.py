import hashlib
from datetime import timedelta
from pathlib import Path

import numpy as np
import rasterio
from fastapi import APIRouter, HTTPException
import os
from rasterio.features import shapes
from urllib.parse import quote
from rasterio.warp import Resampling, reproject
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

from app import db
from app.raster_utils import data_dir, ensure_local_copy, to_cog
from app.utils import parse_time

router = APIRouter(prefix="/datasets", tags=["datasets"])


def _fetch_assets_in_window(
    dataset_id: str,
    variable_key: str,
    anchor_time: str,
    start_time: str,
    end_time: str,
    direction: str,
):
    comparator = ">" if direction == "future" else "<="
    query = f"""
        SELECT id, time, uri
        FROM dataset_assets
        WHERE dataset_id = %(dataset_id)s
          AND variable_key = %(variable_key)s
          AND time IS NOT NULL
          AND time {comparator} %(anchor_time)s::timestamptz
          AND time >= %(start_time)s::timestamptz
          AND time <= %(end_time)s::timestamptz
        ORDER BY time ASC
    """
    return db.fetch_all(
        query,
        {
            "dataset_id": dataset_id,
            "variable_key": variable_key,
            "anchor_time": anchor_time,
            "start_time": start_time,
            "end_time": end_time,
        },
    )


def _load_aligned_array(src: rasterio.DatasetReader, reference: rasterio.DatasetReader):
    if (
        src.crs == reference.crs
        and src.transform == reference.transform
        and src.width == reference.width
        and src.height == reference.height
    ):
        return src.read(1, masked=True).astype("float32").filled(np.nan)

    aligned = np.full((reference.height, reference.width), np.nan, dtype="float32")
    reproject(
        source=rasterio.band(src, 1),
        destination=aligned,
        src_transform=src.transform,
        src_crs=src.crs,
        src_nodata=src.nodata,
        dst_transform=reference.transform,
        dst_crs=reference.crs,
        dst_nodata=np.nan,
        resampling=Resampling.bilinear,
    )
    return aligned


def _cumulative_output_paths(cache_key: str):
    root = data_dir() / "derived" / "cumulative"
    root.mkdir(parents=True, exist_ok=True)
    raw_path = root / f"{cache_key}.tif"
    cog_path = root / f"{cache_key}-cog.tif"
    return raw_path, cog_path


def _classed_zones_output(
    classed: np.ndarray,
    breaks: list[float],
    transform,
    simplify_tolerance: float = 0.0,
    contour_smoothing: bool = False,
    zone_smoothing: bool = False,
):
    features = []
    zone_id = 1

    for class_index in sorted(int(value) for value in np.unique(classed) if int(value) > 0):
        class_mask = classed == class_index
        polygons = []
        for geom, value in shapes(class_mask.astype("uint8"), mask=class_mask, transform=transform):
            if not value:
                continue
            polygons.append(shape(geom))

        if not polygons:
            continue

        merged = unary_union(polygons)
        geometries = [merged] if merged.geom_type == "Polygon" else list(getattr(merged, "geoms", []))
        class_min = breaks[class_index - 1]
        class_max = breaks[class_index]

        for geometry in geometries:
            if geometry.is_empty:
                continue
            if simplify_tolerance > 0:
                geometry = geometry.simplify(simplify_tolerance, preserve_topology=True)
            if zone_smoothing and simplify_tolerance > 0:
                soften = simplify_tolerance * 1.2
                geometry = (
                    geometry
                    .buffer(soften, join_style=1, resolution=6)
                    .buffer(-soften * 0.92, join_style=1, resolution=6)
                )
                if geometry.is_empty:
                    continue
                geometry = geometry.simplify(simplify_tolerance * 0.55, preserve_topology=True)
            if contour_smoothing and simplify_tolerance > 0:
                # Use a stronger rounded buffer cycle so contours read like weather fields,
                # not like softened pixel blocks.
                soften = simplify_tolerance * 2.4
                geometry = (
                    geometry
                    .buffer(soften, join_style=1, resolution=8)
                    .buffer(-soften * 0.95, join_style=1, resolution=8)
                    .buffer(soften * 0.35, join_style=1, resolution=8)
                    .buffer(-soften * 0.35, join_style=1, resolution=8)
                )
                if geometry.is_empty:
                    continue
                geometry = geometry.simplify(simplify_tolerance * 0.8, preserve_topology=True)
            features.append(
                {
                    "type": "Feature",
                    "id": zone_id,
                    "properties": {
                        "zone_id": zone_id,
                        "class_index": class_index - 1,
                        "class_min": float(class_min),
                        "class_max": float(class_max),
                        "area": float(geometry.area),
                    },
                    "geometry": mapping(geometry),
                }
            )
            zone_id += 1

    return {"type": "FeatureCollection", "features": features}


def _halo_feature_collection(
    zones: dict,
    halo_distance: float,
    simplify_tolerance: float = 0.0,
):
    if halo_distance <= 0:
        return {"type": "FeatureCollection", "features": []}

    features = []
    for feature in zones.get("features", []):
        geometry = shape(feature["geometry"])
        if geometry.is_empty:
            continue
        halo = geometry.buffer(halo_distance, join_style=1, resolution=8)
        if halo.is_empty:
            continue
        if simplify_tolerance > 0:
            halo = halo.simplify(simplify_tolerance, preserve_topology=True)
        features.append(
            {
                "type": "Feature",
                "id": feature.get("id"),
                "properties": dict(feature.get("properties", {})),
                "geometry": mapping(halo),
            }
        )
    return {"type": "FeatureCollection", "features": features}


@router.get("")
def list_datasets(
    category: str | None = None,
    data_type: str | None = None,
    priority: str | None = None,
    provider: str | None = None,
    include: str | None = None,
    include_empty: bool = False,
):
    where = []
    params: dict[str, str] = {}

    if category:
        where.append("d.category = %(category)s")
        params["category"] = category
    if data_type:
        where.append("d.data_type = %(data_type)s")
        params["data_type"] = data_type
    if provider:
        where.append("d.provider = %(provider)s")
        params["provider"] = provider
    if priority:
        where.append(
            "EXISTS (SELECT 1 FROM dataset_variables v WHERE v.dataset_id = d.id AND v.priority = %(priority)s)"
        )
        params["priority"] = priority
    if not include_empty:
        where.append("EXISTS (SELECT 1 FROM dataset_assets a WHERE a.dataset_id = d.id)")

    query = (
        "SELECT d.id, d.name, d.provider, d.category, d.data_type, d.format, "
        "d.license, d.is_free, d.access_type, d.base_url, d.notes, "
        "ST_AsGeoJSON(d.bbox) AS bbox, d.min_time, d.max_time, "
        "d.time_step_seconds, d.created_at, d.updated_at "
        "FROM datasets d"
    )
    if where:
        query += " WHERE " + " AND ".join(where)
    query += " ORDER BY d.name"

    datasets = db.fetch_all(query, params)

    include_vars = include and "variables" in include
    if include_vars:
        for dataset in datasets:
            dataset["variables"] = db.fetch_all(
                "SELECT * FROM dataset_variables WHERE dataset_id = %(dataset_id)s ORDER BY priority DESC, display_name",
                {"dataset_id": dataset["id"]},
            )

    return datasets


@router.get("/{dataset_id}")
def get_dataset(dataset_id: str):
    dataset = db.fetch_one(
        """
        SELECT id, name, provider, category, data_type, format, license, is_free, access_type,
               base_url, notes, ST_AsGeoJSON(bbox) AS bbox, min_time, max_time,
               time_step_seconds, created_at, updated_at
        FROM datasets
        WHERE id = %(id)s
        """,
        {"id": dataset_id},
    )
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
    return dataset


@router.get("/{dataset_id}/variables")
def list_variables(dataset_id: str):
    dataset = db.fetch_one("SELECT id FROM datasets WHERE id = %(id)s", {"id": dataset_id})
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
    return db.fetch_all(
        "SELECT * FROM dataset_variables WHERE dataset_id = %(dataset_id)s ORDER BY priority DESC, display_name",
        {"dataset_id": dataset_id},
    )


@router.get("/{dataset_id}/assets")
def list_assets(
    dataset_id: str,
    variable_key: str | None = None,
    time: str | None = None,
):
    dataset = db.fetch_one("SELECT id FROM datasets WHERE id = %(id)s", {"id": dataset_id})
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    where = ["dataset_id = %(dataset_id)s"]
    params: dict[str, str] = {"dataset_id": dataset_id}

    if variable_key:
        where.append("variable_key = %(variable_key)s")
        params["variable_key"] = variable_key

    if time:
        where.append("time <= %(time)s")
        params["time"] = time

    query = (
        "SELECT * FROM dataset_assets WHERE "
        + " AND ".join(where)
        + " ORDER BY time DESC NULLS LAST, model_run_time DESC NULLS LAST"
    )
    if time:
        query += " LIMIT 1"

    return db.fetch_all(query, params)


@router.get("/{dataset_id}/assets/{asset_id}/tile_url")
def get_tile_url(dataset_id: str, asset_id: str):
    asset = db.fetch_one(
        """
        SELECT asset_type, uri, checksum
        FROM dataset_assets
        WHERE id = %(asset_id)s AND dataset_id = %(dataset_id)s
        """,
        {"asset_id": asset_id, "dataset_id": dataset_id},
    )
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    if asset["asset_type"] != "raster_cog":
        raise HTTPException(status_code=400, detail="Not a raster asset")

    titiler_base = os.getenv("TITILER_PUBLIC_BASE_URL", "/titiler")
    encoded = quote(asset["uri"], safe=":/")
    revision = quote(str(asset.get("checksum") or asset_id), safe="")
    return {
        "tile_url": (
            f"{titiler_base}/cog/tiles/WebMercatorQuad/{{z}}/{{x}}/{{y}}.png"
            f"?url={encoded}&_v={revision}"
        )
    }


@router.get("/{dataset_id}/cumulative")
def get_cumulative_raster(
    dataset_id: str,
    variable_key: str,
    anchor_time: str,
    direction: str = "past",
    window_hours: int = 24,
):
    dataset = db.fetch_one("SELECT id, name FROM datasets WHERE id = %(id)s", {"id": dataset_id})
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
    if direction not in {"past", "future"}:
        raise HTTPException(status_code=400, detail="direction must be past or future")
    if window_hours <= 0 or window_hours > 240:
        raise HTTPException(status_code=400, detail="window_hours out of supported range")

    anchor = parse_time(anchor_time)
    if not anchor:
        raise HTTPException(status_code=400, detail="Invalid anchor_time")

    start = anchor - timedelta(hours=window_hours) if direction == "past" else anchor
    end = anchor if direction == "past" else anchor + timedelta(hours=window_hours)

    assets = _fetch_assets_in_window(
        dataset_id,
        variable_key,
        anchor.isoformat(),
        start.isoformat(),
        end.isoformat(),
        direction,
    )
    if not assets:
        raise HTTPException(status_code=404, detail="No raster assets found in the requested window")

    signature = "|".join(f"{asset['id']}:{asset['time'].isoformat() if asset['time'] else 'none'}" for asset in assets)
    digest = hashlib.sha256(
        f"{dataset_id}|{variable_key}|{direction}|{window_hours}|{anchor.isoformat()}|{signature}".encode("utf-8")
    ).hexdigest()[:20]
    raw_path, cog_path = _cumulative_output_paths(f"{variable_key}-{direction}-{window_hours}h-{digest}")

    if not cog_path.exists():
        reference_path = ensure_local_copy(assets[0]["uri"])
        with rasterio.open(reference_path) as reference:
            total = np.zeros((reference.height, reference.width), dtype="float32")
            valid_mask = np.zeros((reference.height, reference.width), dtype=bool)

            for asset in assets:
                asset_path = ensure_local_copy(asset["uri"])
                with rasterio.open(asset_path) as src:
                    aligned = _load_aligned_array(src, reference)
                    total += np.nan_to_num(aligned, nan=0.0)
                    valid_mask |= ~np.isnan(aligned)

            output = np.where(valid_mask, total, -9999).astype("float32")
            profile = reference.profile.copy()
            profile.update(dtype="float32", count=1, compress="deflate", nodata=-9999)

            with rasterio.open(raw_path, "w", **profile) as dst:
                dst.write(output, 1)

        generated_cog = to_cog(raw_path, cog_path.stem)
        if generated_cog != cog_path:
            if cog_path.exists():
                cog_path.unlink()
            Path(generated_cog).replace(cog_path)

    return {
        "dataset_id": dataset_id,
        "variable_key": variable_key,
        "dataset_name": dataset["name"],
        "direction": direction,
        "window_hours": window_hours,
        "asset_count": len(assets),
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "anchor_time": anchor.isoformat(),
        "uri": f"file://{cog_path.as_posix()}",
        "label": f"{direction.title()} cumulative {window_hours}h",
    }


@router.get("/{dataset_id}/zones")
def get_zones_overlay(
    dataset_id: str,
    variable_key: str,
    time: str | None = None,
    uri: str | None = None,
    min_value: float | None = None,
    breaks: str | None = None,
    contour: bool = False,
    smooth: bool = False,
):
    dataset = db.fetch_one("SELECT id, name FROM datasets WHERE id = %(id)s", {"id": dataset_id})
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    source_uri = uri
    if not source_uri:
        where = ["dataset_id = %(dataset_id)s", "variable_key = %(variable_key)s"]
        params: dict[str, str] = {"dataset_id": dataset_id, "variable_key": variable_key}
        if time:
            where.append("time <= %(time)s")
            params["time"] = time
        asset = db.fetch_one(
            "SELECT uri FROM dataset_assets WHERE " + " AND ".join(where) + " ORDER BY time DESC NULLS LAST LIMIT 1",
            params,
        )
        if not asset:
            raise HTTPException(status_code=404, detail="Raster asset not found")
        source_uri = asset["uri"]

    raster_path = ensure_local_copy(source_uri)
    with rasterio.open(raster_path) as src:
        array = src.read(1, masked=True).astype("float32")
        data = array.filled(np.nan)
        valid = np.isfinite(data)

        if min_value is None:
            if dataset["name"] == "MODIS Snow":
                min_value = 1.0
            elif dataset["name"] == "VIIRS FAPAR":
                min_value = 0.08
            elif dataset["name"] == "ACMAD CDI":
                min_value = 0.5
            else:
                min_value = 0.0

        active_mask = valid & (data > float(min_value))
        if not np.any(active_mask):
            raise HTTPException(status_code=404, detail="No active cells above threshold")

        if breaks:
            try:
                break_values = [float(value) for value in breaks.split(",") if value.strip()]
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="Invalid breaks parameter") from exc
        else:
            upper = float(np.nanmax(data[active_mask]))
            if upper <= float(min_value):
                upper = float(min_value) + 1.0
            break_values = list(np.linspace(float(min_value), upper, 6))

        break_values = sorted(set(break_values))
        if len(break_values) < 2:
            raise HTTPException(status_code=400, detail="At least two breaks are required")

        if break_values[0] > float(min_value):
            break_values.insert(0, float(min_value))

        classed = np.zeros(data.shape, dtype="uint8")
        for class_index in range(1, len(break_values)):
            lower = break_values[class_index - 1]
            upper = break_values[class_index]
            if class_index == len(break_values) - 1:
                class_mask = active_mask & (data >= lower) & (data <= upper)
            else:
                class_mask = active_mask & (data >= lower) & (data < upper)
            classed[class_mask] = class_index

        simplify_tolerance = max(abs(src.transform.a), abs(src.transform.e)) * (
            0.55 if contour else 0.24 if smooth else 0.15
        )
        zones = _classed_zones_output(
            classed,
            break_values,
            src.transform,
            simplify_tolerance=simplify_tolerance,
            contour_smoothing=contour,
            zone_smoothing=smooth and not contour,
        )
        halo_distance = max(abs(src.transform.a), abs(src.transform.e)) * (
            0.7 if contour else 0.36 if smooth else 0.0
        )
        halo_zones = _halo_feature_collection(
            zones,
            halo_distance=halo_distance,
            simplify_tolerance=simplify_tolerance * 0.6 if simplify_tolerance > 0 else 0.0,
        )

    return {
        "dataset_id": dataset_id,
        "variable_key": variable_key,
        "dataset_name": dataset["name"],
        "threshold": float(min_value),
        "contour": contour,
        "smooth": smooth,
        "class_breaks": break_values,
        "feature_count": len(zones["features"]),
        "halo_zones": halo_zones,
        "zones": zones,
    }
