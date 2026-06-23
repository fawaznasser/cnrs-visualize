from fastapi import APIRouter

from app import db

router = APIRouter(prefix="/metrics", tags=["metrics"])


@router.get("")
def metrics():
    datasets = db.fetch_one("SELECT COUNT(*) AS count FROM datasets")
    assets = db.fetch_one("SELECT COUNT(*) AS count FROM dataset_assets")
    variables = db.fetch_one("SELECT COUNT(*) AS count FROM dataset_variables")
    return {
        "datasets": datasets["count"],
        "assets": assets["count"],
        "variables": variables["count"],
    }
