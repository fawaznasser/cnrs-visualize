from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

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


@router.get("/prometheus", response_class=PlainTextResponse)
def prometheus_metrics():
    datasets = db.fetch_one("SELECT COUNT(*) AS count FROM datasets")["count"]
    assets = db.fetch_one("SELECT COUNT(*) AS count FROM dataset_assets")["count"]
    runs = db.fetch_one("SELECT COUNT(*) AS count FROM model_runs")["count"]
    failures = db.fetch_one(
        "SELECT COUNT(*) AS count FROM pipeline_job_runs WHERE status = 'failed'"
    )["count"]
    corrupt = db.fetch_one(
        "SELECT COALESCE(SUM(corrupt_file_count), 0) AS count FROM quality_reports"
    )["count"]
    published = db.fetch_one(
        "SELECT COALESCE(SUM(published_product_count), 0) AS count FROM quality_reports"
    )["count"]
    wildfire_runs = db.fetch_all(
        """
        SELECT product_key, status, quality_status, COUNT(*) AS count
        FROM wildfire_product_runs
        GROUP BY product_key, status, quality_status
        """
    )
    wildfire_lines = []
    for row in wildfire_runs:
        labels = (
            f'product="{row["product_key"]}",status="{row["status"]}",'
            f'quality="{row["quality_status"]}"'
        )
        wildfire_lines.append(
            f"risico_product_runs_total{{{labels}}} {row['count']}"
        )
    return "\n".join([
        "# HELP climate_datasets_total Number of registered datasets.",
        "# TYPE climate_datasets_total gauge",
        f"climate_datasets_total {datasets}",
        "# HELP climate_assets_total Number of registered assets.",
        "# TYPE climate_assets_total gauge",
        f"climate_assets_total {assets}",
        "# HELP risico_model_runs_total Number of wildfire model runs.",
        "# TYPE risico_model_runs_total gauge",
        f"risico_model_runs_total {runs}",
        "# HELP pipeline_failures_total Number of failed pipeline job records.",
        "# TYPE pipeline_failures_total counter",
        f"pipeline_failures_total {failures}",
        "# HELP pipeline_corrupt_files_total Corrupt files reported by quality checks.",
        "# TYPE pipeline_corrupt_files_total counter",
        f"pipeline_corrupt_files_total {corrupt}",
        "# HELP pipeline_published_products_total Published products reported by quality checks.",
        "# TYPE pipeline_published_products_total counter",
        f"pipeline_published_products_total {published}",
        "# HELP risico_product_runs_total Wildfire product executions by state and quality.",
        "# TYPE risico_product_runs_total gauge",
        *wildfire_lines,
        "",
    ])
