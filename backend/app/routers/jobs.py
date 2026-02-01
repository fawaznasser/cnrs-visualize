from celery.result import AsyncResult
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.celery_app import celery_app

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{job_id}")
def get_job(job_id: str):
    result = AsyncResult(job_id, app=celery_app)
    return {
        "id": job_id,
        "status": result.status,
        "ready": result.ready(),
        "successful": result.successful() if result.ready() else False,
    }


@router.get("/{job_id}/result")
def get_job_result(job_id: str):
    result = AsyncResult(job_id, app=celery_app)
    if not result.ready():
        return JSONResponse(
            status_code=202,
            content={
                "id": job_id,
                "status": result.status,
                "ready": False,
            },
        )
    return {"id": job_id, "status": result.status, "result": result.result}