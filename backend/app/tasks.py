import hashlib
import json
import os
from datetime import datetime, timedelta, timezone

import numpy as np
import psycopg
import rasterio
import rasterstats
from psycopg.rows import dict_row
from psycopg.types.json import Json
from shapely.geometry import shape

from app.celery_app import celery_app
from app.redis_utils import get_redis, updates_channel
from app.utils import build_cache_key, parse_time
from app.raster_utils import ensure_local_copy, to_cog, data_dir, reproject_to_match


DEFAULT_DATABASE_URL = "postgresql://climate:climate@localhost:5432/climate"
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "3600"))
DERIVED_DATASET_ID = "99999999-9999-9999-9999-999999999999"
DOWNLOAD_ON_INGEST = os.getenv("DOWNLOAD_ON_INGEST", "true").lower() in {"1", "true", "yes"}


def _db_connect():
    return psycopg.connect(os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL), row_factory=dict_row)


def _now():
    return datetime.now(timezone.utc)


def _cache_get(cache_key: str):
    redis_client = get_redis()
    cached = redis_client.get(cache_key)
    if cached:
        return json.loads(cached)

    with _db_connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT result, expires_at
                FROM analytics_cache
                WHERE cache_key = %(cache_key)s
                """,
                {"cache_key": cache_key},
            )
            row = cur.fetchone()
            if not row:
                return None
            expires_at = row.get("expires_at")
            if expires_at and expires_at <= _now():
                return None
            return row.get("result")


def _cache_set(cache_key: str, result: dict):
    redis_client = get_redis()
    redis_client.setex(cache_key, CACHE_TTL_SECONDS, json.dumps(result))

    with _db_connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO analytics_cache (cache_key, result, created_at, expires_at)
                VALUES (%(cache_key)s, %(result)s, %(created_at)s, %(expires_at)s)
                ON CONFLICT (cache_key) DO UPDATE
                SET result = EXCLUDED.result,
                    created_at = EXCLUDED.created_at,
                    expires_at = EXCLUDED.expires_at
                """,
                {
                    "cache_key": cache_key,
                    "result": Json(result),
                    "created_at": _now(),
                    "expires_at": _now() + timedelta(seconds=CACHE_TTL_SECONDS),
                },
            )
            conn.commit()


def _publish(event_type: str, payload: dict):
    message = {"type": event_type, "payload": payload, "timestamp": _now().isoformat()}
    redis_client = get_redis()
    redis_client.publish(updates_channel(), json.dumps(message))


def _ensure_derived_dataset(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO datasets (id, name, provider, category, data_type, format, license, is_free, access_type, notes)
            VALUES (%(id)s, 'Derived Layers', 'Inhouse', 'static', 'raster', 'COG', 'Internal', true, 'public', 'Derived outputs')
            ON CONFLICT (id) DO NOTHING
            """,
            {"id": DERIVED_DATASET_ID},
        )
        conn.commit()


def _ensure_variable(conn, dataset_id: str, variable_key: str, display_name: str):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id FROM dataset_variables
            WHERE dataset_id = %(dataset_id)s AND variable_key = %(variable_key)s
            """,
            {"dataset_id": dataset_id, "variable_key": variable_key},
        )
        if cur.fetchone():
            return
        cur.execute(
            """
            INSERT INTO dataset_variables (dataset_id, variable_key, display_name, units, priority, style_default)
            VALUES (%(dataset_id)s, %(variable_key)s, %(display_name)s, 'unitless', 'medium', '{}')
            """,
            {
                "dataset_id": dataset_id,
                "variable_key": variable_key,
                "display_name": display_name,
            },
        )
        conn.commit()


def _insert_asset(conn, dataset_id: str, variable_key: str, asset_type: str, uri: str, time_value=None):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id FROM dataset_assets
            WHERE dataset_id = %(dataset_id)s AND variable_key = %(variable_key)s AND uri = %(uri)s
            """,
            {"dataset_id": dataset_id, "variable_key": variable_key, "uri": uri},
        )
        existing = cur.fetchone()
        if existing:
            return existing["id"]

        cur.execute(
            """
            INSERT INTO dataset_assets (dataset_id, variable_key, asset_type, time, uri)
            VALUES (%(dataset_id)s, %(variable_key)s, %(asset_type)s, %(time)s, %(uri)s)
            RETURNING id
            """,
            {
                "dataset_id": dataset_id,
                "variable_key": variable_key,
                "asset_type": asset_type,
                "time": time_value,
                "uri": uri,
            },
        )
        row = cur.fetchone()
        conn.commit()
        return row["id"]


def _update_dataset_time_bounds(conn, dataset_id: str, time_value):
    if not time_value:
        return
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE datasets
            SET min_time = CASE
                    WHEN min_time IS NULL OR %(time)s < min_time THEN %(time)s
                    ELSE min_time
                END,
                max_time = CASE
                    WHEN max_time IS NULL OR %(time)s > max_time THEN %(time)s
                    ELSE max_time
                END,
                updated_at = NOW()
            WHERE id = %(dataset_id)s
            """,
            {"dataset_id": dataset_id, "time": time_value},
        )
        conn.commit()


def _fetch_assets(conn, dataset_id: str, variable_key: str, time_range: dict | None):
    params = {"dataset_id": dataset_id, "variable_key": variable_key}
    where = ["dataset_id = %(dataset_id)s", "variable_key = %(variable_key)s"]

    if time_range:
        start = parse_time(time_range.get("start")) if time_range.get("start") else None
        end = parse_time(time_range.get("end")) if time_range.get("end") else None
        if start:
            where.append("time >= %(start)s")
            params["start"] = start
        if end:
            where.append("time <= %(end)s")
            params["end"] = end

    query = "SELECT id, time, uri FROM dataset_assets WHERE " + " AND ".join(where) + " ORDER BY time ASC"
    with conn.cursor() as cur:
        cur.execute(query, params)
        return cur.fetchall()


def _fetch_zones(conn, table: str, ids: list[str]):
    if not ids:
        return {}
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT id, ST_AsGeoJSON(geom) AS geom FROM {table} WHERE id = ANY(%(ids)s)",
            {"ids": ids},
        )
        rows = cur.fetchall()
    return {row["id"]: row["geom"] for row in rows}


def _open_raster(uri: str):
    path = ensure_local_copy(uri)
    return rasterio.open(path)


def _evaluate_expression(expression: str, input_arrays: dict[str, np.ndarray]):
    try:
        import numexpr as ne

        return ne.evaluate(expression, local_dict=input_arrays)
    except Exception:
        return eval(expression, {"__builtins__": {}}, input_arrays)


@celery_app.task(name="analytics.zonal")
def compute_zonal_stats(payload: dict):
    cache_key = build_cache_key("zonal", payload)
    cached = _cache_get(cache_key)
    if cached:
        return {"cache_key": cache_key, "cached": True, "result": cached}

    dataset_id = payload.get("dataset_id")
    variable_key = payload.get("variable_key")
    zone_ids = payload.get("zone_ids") or []
    reducer = payload.get("reducer") or "mean"
    if reducer not in {"mean", "sum", "min", "max", "median"}:
        reducer = "mean"
    time_range = payload.get("time_range") or {}

    with _db_connect() as conn:
        assets = _fetch_assets(conn, dataset_id, variable_key, time_range)
        zones = _fetch_zones(conn, payload.get("zone_layer"), zone_ids)

    if not assets:
        return {"cache_key": cache_key, "cached": False, "result": {"series": [], "note": "No assets"}}

    if not zones:
        return {"cache_key": cache_key, "cached": False, "result": {"series": [], "note": "No zones"}}

    features = {}
    for zone_id, geom_json in zones.items():
        geom = json.loads(geom_json)
        features[zone_id] = shape(geom)

    series = []
    for zone_id in zone_ids:
        if zone_id not in features:
            continue
        values = []
        for asset in assets:
            with _open_raster(asset["uri"]) as src:
                stats = rasterstats.zonal_stats(
                    [features[zone_id]],
                    src.read(1, masked=True),
                    affine=src.transform,
                    stats=[reducer],
                    nodata=src.nodata,
                )
            value = stats[0].get(reducer)
            values.append({"time": asset["time"].isoformat() if asset["time"] else None, "value": value})
        series.append({"zone_id": zone_id, "values": values})

    result = {
        "dataset_id": dataset_id,
        "variable_key": variable_key,
        "zone_layer": payload.get("zone_layer"),
        "zone_ids": zone_ids,
        "reducer": reducer,
        "time_range": time_range,
        "series": series,
    }

    _cache_set(cache_key, result)
    _publish("job_finished", {"job_type": "zonal", "cache_key": cache_key})
    return {"cache_key": cache_key, "cached": False, "result": result}


@celery_app.task(name="analytics.point_timeseries")
def compute_point_timeseries(payload: dict):
    cache_key = build_cache_key("point", payload)
    cached = _cache_get(cache_key)
    if cached:
        return {"cache_key": cache_key, "cached": True, "result": cached}

    dataset_id = payload.get("dataset_id")
    variable_key = payload.get("variable_key")
    points = payload.get("points") or []
    reducer = payload.get("reducer") or "mean"
    time_range = payload.get("time_range") or {}

    with _db_connect() as conn:
        assets = _fetch_assets(conn, dataset_id, variable_key, time_range)

    series = []
    for idx, point in enumerate(points):
        values = []
        for asset in assets:
            with _open_raster(asset["uri"]) as src:
                for value in src.sample([(point.get("lng"), point.get("lat"))]):
                    val = float(value[0]) if value is not None else None
                    values.append({"time": asset["time"].isoformat() if asset["time"] else None, "value": val})
        series.append({"point_id": idx + 1, "point": point, "values": values})

    result = {
        "dataset_id": dataset_id,
        "variable_key": variable_key,
        "points": points,
        "reducer": reducer,
        "time_range": time_range,
        "series": series,
    }

    _cache_set(cache_key, result)
    _publish("job_finished", {"job_type": "point_timeseries", "cache_key": cache_key})
    return {"cache_key": cache_key, "cached": False, "result": result}


@celery_app.task(name="analytics.raster_math")
def compute_raster_math(payload: dict):
    cache_key = build_cache_key("raster_math", payload)
    cached = _cache_get(cache_key)
    if cached:
        return {"cache_key": cache_key, "cached": True, "result": cached}

    output_name = payload.get("output_name", "derived")
    expression = payload.get("expression")
    inputs = payload.get("inputs") or []

    if not inputs:
        return {"cache_key": cache_key, "cached": False, "result": {"error": "No inputs"}}

    with _db_connect() as conn:
        _ensure_derived_dataset(conn)
        _ensure_variable(conn, DERIVED_DATASET_ID, output_name, output_name)

    # Resolve input URIs
    input_arrays = {}
    reference = None
    reference_profile = None

    try:
        for item in inputs:
            label = item.get("label")
            uri = item.get("uri")
            if not uri:
                with _db_connect() as conn:
                    rows = _fetch_assets(
                        conn,
                        item.get("dataset_id"),
                        item.get("variable_key"),
                        {"start": item.get("time"), "end": item.get("time")},
                    )
                if not rows:
                    continue
                uri = rows[-1]["uri"]

            path = ensure_local_copy(uri)
            if reference is None:
                reference = rasterio.open(path)
                reference_profile = reference.profile
                input_arrays[label] = reference.read(1)
            else:
                with rasterio.open(path) as src:
                    aligned, profile = reproject_to_match(src, reference)
                    input_arrays[label] = aligned
    finally:
        if reference is not None:
            reference.close()

    if not input_arrays or reference is None:
        return {"cache_key": cache_key, "cached": False, "result": {"error": "Inputs missing"}}

    result_array = _evaluate_expression(expression, input_arrays)

    output_dir = data_dir() / "derived"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{output_name}-{_now().strftime('%Y%m%dT%H%M%SZ')}.tif"

    profile = reference_profile.copy()
    profile.update(dtype=result_array.dtype, count=1, compress="deflate")

    with rasterio.open(output_path, "w", **profile) as dst:
        dst.write(result_array, 1)

    cog_path = to_cog(output_path, output_path.stem)

    with _db_connect() as conn:
        asset_id = _insert_asset(
            conn,
            DERIVED_DATASET_ID,
            output_name,
            "raster_cog",
            f"file://{cog_path.as_posix()}",
            _now(),
        )

    result = {
        "dataset_id": DERIVED_DATASET_ID,
        "variable_key": output_name,
        "asset_id": asset_id,
        "output_uri": f"file://{cog_path.as_posix()}",
        "expression": expression,
        "inputs": inputs,
    }

    _cache_set(cache_key, result)
    _publish("job_finished", {"job_type": "raster_math", "cache_key": cache_key})
    return {"cache_key": cache_key, "cached": False, "result": result}


@celery_app.task(name="ingest.dataset_asset")
def ingest_dataset_asset(payload: dict):
    dataset_id = payload.get("dataset_id")
    variable_key = payload.get("variable_key")
    asset_type = payload.get("asset_type", "raster_cog")
    uri = payload.get("uri")
    time_value = payload.get("time")

    if not (dataset_id and variable_key and uri):
        return {"status": "error", "message": "Missing dataset_id, variable_key, or uri"}

    time_parsed = None
    if time_value:
        try:
            time_parsed = datetime.fromisoformat(str(time_value).replace("Z", "+00:00"))
        except ValueError:
            time_parsed = None

    final_uri = uri

    if asset_type == "raster_cog" and DOWNLOAD_ON_INGEST:
        local_path = ensure_local_copy(uri)
        cog_path = to_cog(local_path, local_path.stem)
        final_uri = f"file://{cog_path.as_posix()}"

    with _db_connect() as conn:
        asset_id = _insert_asset(conn, dataset_id, variable_key, asset_type, final_uri, time_parsed)
        _update_dataset_time_bounds(conn, dataset_id, time_parsed)

    _publish("dataset_updated", {"dataset_id": dataset_id, "variable_key": variable_key})
    if time_parsed:
        _publish(
            "new_time_available",
            {"dataset_id": dataset_id, "variable_key": variable_key, "time": time_parsed.isoformat()},
        )
    return {"status": "ok", "asset_id": asset_id, "uri": final_uri}
