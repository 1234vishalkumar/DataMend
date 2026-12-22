"""Background job runner abstracting Celery+Redis (prod) and ThreadPool (local dev)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from app.core.database import SessionLocal
from app.models.entities import BackgroundJob

_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="datamend-job")


def submit_job(
    job_type: str,
    owner_id: Optional[str],
    target_id: Optional[str],
    fn: Callable[..., dict[str, Any]],
    *args,
    **kwargs,
) -> str:
    """Create a persisted BackgroundJob row and dispatch asynchronously."""
    with SessionLocal() as db:
        job = BackgroundJob(
            owner_id=owner_id,
            job_type=job_type,
            target_id=target_id,
            status="queued",
            progress=0,
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        job_id = job.id

    def _runner():
        with SessionLocal() as db:
            row = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
            if row:
                row.status = "running"
                row.progress = 10
                row.updated_at = datetime.now(timezone.utc)
                db.commit()
        try:
            result = fn(*args, **kwargs)
            with SessionLocal() as db:
                row = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
                if row:
                    row.status = "completed"
                    row.progress = 100
                    row.result_json = result if isinstance(result, dict) else {"value": str(result)}
                    row.updated_at = datetime.now(timezone.utc)
                    db.commit()
        except Exception as exc:
            with SessionLocal() as db:
                row = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
                if row:
                    row.status = "failed"
                    row.error_message = str(exc)
                    row.updated_at = datetime.now(timezone.utc)
                    db.commit()

    _executor.submit(_runner)
    return job_id
