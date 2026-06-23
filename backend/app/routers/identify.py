import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from psycopg import sql

from app import db
from app.db import get_conn
from app.raster_utils import ensure_local_copy
import rasterio

router = APIRouter(prefix="/identify", tags=["identify"])

SAFE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def parse_table_identifier(name: str) -> list[str]:
    parts = [part.strip() for part in name.split(".") if part.strip()]
    if not parts:
        raise HTTPException(status_code=400, detail="Invalid layer name")
    if len(parts) > 3:
        raise HTTPException(status_code=400, detail="Invalid layer name")
    if not all(SAFE_IDENTIFIER.match(part) for part in parts):
        raise HTTPException(status_code=400, detail="Invalid layer name")
    return parts


class IdentifyVectorRequest(BaseModel):
    layer: str = Field(..., description="Vector table name (pg_tileserv layer)")
    lng: float
    lat: float
    tolerance_px: int = 5
    filters: dict | None = None


class IdentifyRasterRequest(BaseModel):
    dataset_id: str
    variable_key: str
    time: str | None = None
    lng: float
    lat: float
    uri: str | None = None


@router.post("/vector")
def identify_vector(payload: IdentifyVectorRequest):
    table_name = payload.layer
    table_parts = parse_table_identifier(table_name)

    asset = db.fetch_one(
        """
        SELECT uri FROM dataset_assets
        WHERE asset_type = 'vector_table' AND uri = %(layer)s
        """,
        {"layer": table_name},
    )
    if not asset:
        raise HTTPException(status_code=404, detail="Layer not found in catalog")

    tolerance_deg = max(payload.tolerance_px, 1) * 0.0001

    where_clauses = [
        sql.SQL(
            "ST_DWithin(geom, ST_SetSRID(ST_Point(%(lng)s, %(lat)s), 4326), %(tol)s)"
        )
    ]
    params = {"lng": payload.lng, "lat": payload.lat, "tol": tolerance_deg}

    if payload.filters:
        for key, value in payload.filters.items():
            key = str(key)
            if not SAFE_IDENTIFIER.match(key):
                continue
            param_key = f"f_{key}"
            where_clauses.append(
                sql.SQL("{} = ").format(sql.Identifier(key)) + sql.Placeholder(param_key)
            )
            params[param_key] = value

    query = sql.SQL(
        "SELECT to_jsonb(t) - 'geom' AS properties, ST_AsGeoJSON(geom) AS geometry "
        "FROM {table} t WHERE {where} LIMIT 10"
    ).format(
        table=sql.SQL(".").join(sql.Identifier(part) for part in table_parts),
        where=sql.SQL(" AND ").join(where_clauses),
    )

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()

    features = []
    for row in rows:
        features.append({
            "properties": row["properties"],
            "geometry": row["geometry"],
        })

    return {"features": features}


@router.post("/raster")
def identify_raster(payload: IdentifyRasterRequest):
    if payload.uri:
        path = ensure_local_copy(payload.uri)
    else:
        asset = db.fetch_one(
            """
            SELECT uri FROM dataset_assets
            WHERE dataset_id = %(dataset_id)s AND variable_key = %(variable_key)s
            AND (%(time)s::timestamptz IS NULL OR time = %(time)s::timestamptz)
            ORDER BY time DESC NULLS LAST
            LIMIT 1
            """,
            {
                "dataset_id": payload.dataset_id,
                "variable_key": payload.variable_key,
                "time": payload.time,
            },
        )
        if not asset:
            raise HTTPException(status_code=404, detail="Raster asset not found")
        path = ensure_local_copy(asset["uri"])

    with rasterio.open(path) as src:
        for value in src.sample([(payload.lng, payload.lat)]):
            val = float(value[0]) if value is not None else None
            return {"value": val}

    return {"value": None}
