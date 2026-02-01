import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from psycopg import sql

from app import db
from app.db import get_conn

router = APIRouter(prefix="/identify", tags=["identify"])

SAFE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class IdentifyVectorRequest(BaseModel):
    layer: str = Field(..., description="Vector table name (pg_tileserv layer)")
    lng: float
    lat: float
    tolerance_px: int = 5
    filters: dict | None = None


@router.post("/vector")
def identify_vector(payload: IdentifyVectorRequest):
    table_name = payload.layer

    if not SAFE_IDENTIFIER.match(table_name):
        raise HTTPException(status_code=400, detail="Invalid layer name")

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
        table=sql.Identifier(table_name),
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
