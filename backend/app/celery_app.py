import os

from celery import Celery
from celery.schedules import crontab


redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")

celery_app = Celery(
    "worker",
    broker=redis_url,
    backend=redis_url,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    enable_utc=True,
    timezone="UTC",
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "risico-quality-report-hourly": {
            "task": "risico.generate_quality_report",
            "schedule": 3600.0,
        },
        "risico-firms-hourly": {
            "task": "risico.ingest_firms",
            "schedule": 3600.0,
        },
        "risico-cima-reference-daily": {
            "task": "risico.ingest_cima_ippf",
            "schedule": crontab(minute=10, hour=3),
        },
        "risico-cima-risicolebanon-daily": {
            "task": "risico.ingest_cima_risicolebanon",
            "schedule": crontab(minute=20, hour=3),
        },
        "risico-static-weekly": {
            "task": "risico.ingest_static_layers",
            "schedule": crontab(minute=15, hour=2, day_of_week="sun"),
            "args": ("default",),
        },
        "risico-fuel-map-weekly": {
            "task": "risico.ingest_vegetation",
            "schedule": crontab(minute=45, hour=2, day_of_week="sun"),
        },
        "risico-operational-six-hourly": {
            "task": "risico.run_operational_cycle",
            "schedule": crontab(minute=30, hour="*/6"),
        },
        "risico-libano-aggr-six-hourly": {
            "task": "risico.aggregate_libano",
            "schedule": crontab(minute=45, hour="*/6"),
        },
        "risicolebanon-aggr-six-hourly": {
            "task": "risico.aggregate_risicolebanon",
            "schedule": crontab(minute=50, hour="*/6"),
        },
    },
)
