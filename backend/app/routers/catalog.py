from fastapi import APIRouter, HTTPException

from app import db

router = APIRouter(prefix="/datasets", tags=["datasets"])


@router.get("")
def list_datasets(
    category: str | None = None,
    data_type: str | None = None,
    priority: str | None = None,
    provider: str | None = None,
    include: str | None = None,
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

    query = "SELECT * FROM dataset_assets WHERE " + " AND ".join(where) + " ORDER BY time DESC NULLS LAST"
    if time:
        query += " LIMIT 1"

    return db.fetch_all(query, params)
