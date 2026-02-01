# Ingestion Scripts

For cron-style batch refreshes, use `backend/scripts/run_refresh.py`.
It reads `backend/scripts/sources.json` and queues Celery ingestion tasks.