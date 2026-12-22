"""Automated cleaning, Power Query-style steps, undo/redo, fuzzy duplicates, and recipes."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.datasets import _sync_dataset_columns, record_new_version
from app.core.database import get_db
from app.core.helpers import get_authorized_dataset, get_current_parquet_path, log_audit
from app.core.security import get_current_user
from app.engine.cleaner import apply_operation, detect_issues, find_fuzzy_duplicates, preview_operation
from app.engine.profiler import profile_dataset
from app.engine.utils import read_parquet
from app.models.entities import (
    CleaningOperation,
    DatasetVersion,
    TransformationPipeline,
    TransformationStep,
    User,
)

router = APIRouter(prefix="/cleaning", tags=["cleaning"])


class OperationRequest(BaseModel):
    op_type: str
    params: dict[str, Any] = {}


class PipelineCreateRequest(BaseModel):
    name: str
    description: str = ""
    source_dataset_id: Optional[str] = None
    steps: list[dict[str, Any]] = []


@router.get("/{dataset_id}/issues")
def list_issues(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id)
    path, ver = get_current_parquet_path(db, d)
    df = read_parquet(path)
    issues = detect_issues(df)
    return {"dataset_id": d.id, "version": ver.version_number, "issues": issues}


@router.post("/{dataset_id}/preview")
def preview_cleaning(
    dataset_id: str,
    payload: OperationRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    d = get_authorized_dataset(db, user, dataset_id)
    path, _ = get_current_parquet_path(db, d)
    df = read_parquet(path)
    try:
        return preview_operation(df, payload.op_type, payload.params)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{dataset_id}/apply")
def apply_cleaning(
    dataset_id: str,
    payload: OperationRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    d = get_authorized_dataset(db, user, dataset_id, require_edit=True)
    path, prev_ver = get_current_parquet_path(db, d)
    df = read_parquet(path)
    try:
        new_df, stats = apply_operation(df, payload.op_type, payload.params)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    # Safe no-op: do not create a redundant version when zero rows/values changed
    if stats.get("no_op"):
        return {
            "operation_id": None,
            "version": d.current_version,
            "quality_score": d.quality_score,
            "row_count": d.row_count,
            "column_count": d.column_count,
            "no_op": True,
            "message": stats.get("message") or "No changes were needed.",
            "stats": stats,
        }

    ver = record_new_version(
        db,
        d,
        new_df,
        user,
        summary=stats["summary"],
        op_meta={"op_type": payload.op_type, "params": payload.params},
    )
    op_rec = CleaningOperation(
        dataset_id=d.id,
        user_id=user.id,
        version_from=prev_ver.version_number,
        version_to=ver.version_number,
        op_type=payload.op_type,
        params_json=payload.params,
        summary=stats["summary"],
        rows_affected=stats["rows_affected"],
        columns_affected=stats["cols_affected"],
        status="applied",
        result_json=stats,
    )
    db.add(op_rec)
    log_audit(db, user.id, "cleaning.apply", "dataset", d.id, stats)
    db.commit()
    return {
        "operation_id": op_rec.id,
        "version": ver.version_number,
        "quality_score": d.quality_score,
        "row_count": d.row_count,
        "column_count": d.column_count,
        "stats": stats,
    }


@router.post("/{dataset_id}/undo")
def undo_cleaning(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id, require_edit=True)
    if d.current_version <= 1:
        raise HTTPException(status_code=400, detail="Already at original version (nothing to undo)")
    op = (
        db.query(CleaningOperation)
        .filter(
            CleaningOperation.dataset_id == d.id,
            CleaningOperation.version_to == d.current_version,
        )
        .first()
    )
    target_v = op.version_from if op else d.current_version - 1
    path, ver = get_current_parquet_path(db, d, target_v)
    df = read_parquet(path)
    profile = profile_dataset(df)
    if op:
        op.status = "reverted"
    d.current_version = ver.version_number
    d.row_count = ver.row_count
    d.column_count = ver.column_count
    d.profile_json = profile
    d.quality_score = profile["overall_quality_score"]
    d.profile_updated_at = datetime.now(timezone.utc)
    _sync_dataset_columns(db, d, profile)
    db.commit()
    return {"status": "undone", "current_version": d.current_version, "row_count": d.row_count, "quality_score": d.quality_score}


@router.post("/{dataset_id}/redo")
def redo_cleaning(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id, require_edit=True)
    next_op = (
        db.query(CleaningOperation)
        .filter(
            CleaningOperation.dataset_id == d.id,
            CleaningOperation.version_from == d.current_version,
            CleaningOperation.status == "reverted",
        )
        .order_by(CleaningOperation.created_at.desc())
        .first()
    )
    if not next_op:
        raise HTTPException(status_code=400, detail="No undone step available to redo")
    path, ver = get_current_parquet_path(db, d, next_op.version_to)
    df = read_parquet(path)
    profile = profile_dataset(df)
    next_op.status = "applied"
    d.current_version = ver.version_number
    d.row_count = ver.row_count
    d.column_count = ver.column_count
    d.profile_json = profile
    d.quality_score = profile["overall_quality_score"]
    d.profile_updated_at = datetime.now(timezone.utc)
    _sync_dataset_columns(db, d, profile)
    db.commit()
    return {"status": "redone", "current_version": d.current_version, "row_count": d.row_count, "quality_score": d.quality_score}


@router.get("/{dataset_id}/history")
def cleaning_history(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id)
    ops = (
        db.query(CleaningOperation)
        .filter(CleaningOperation.dataset_id == d.id)
        .order_by(CleaningOperation.created_at.asc())
        .all()
    )
    return {
        "current_version": d.current_version,
        "operations": [
            {
                "id": o.id,
                "version_from": o.version_from,
                "version_to": o.version_to,
                "op_type": o.op_type,
                "params": o.params_json,
                "summary": o.summary,
                "rows_affected": o.rows_affected,
                "columns_affected": o.columns_affected,
                "status": o.status,
                "created_at": o.created_at.isoformat() if o.created_at else None,
            }
            for o in ops
        ],
    }


@router.get("/{dataset_id}/fuzzy-duplicates")
def fuzzy_duplicates(
    dataset_id: str,
    column: str,
    threshold: float = 0.85,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    d = get_authorized_dataset(db, user, dataset_id)
    path, _ = get_current_parquet_path(db, d)
    df = read_parquet(path)
    try:
        return {"column": column, "pairs": find_fuzzy_duplicates(df, column, threshold)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/pipelines/list")
def list_pipelines(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    pipes = (
        db.query(TransformationPipeline)
        .filter(TransformationPipeline.owner_id == user.id)
        .order_by(TransformationPipeline.updated_at.desc())
        .all()
    )
    return {
        "pipelines": [
            {
                "id": p.id,
                "name": p.name,
                "description": p.description,
                "source_dataset_id": p.source_dataset_id,
                "steps": [
                    {
                        "id": s.id,
                        "step_order": s.step_order,
                        "op_type": s.op_type,
                        "label": s.label,
                        "params": s.params_json,
                        "enabled": s.enabled,
                    }
                    for s in p.steps
                ],
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in pipes
        ]
    }


@router.post("/pipelines", status_code=201)
def create_pipeline(
    payload: PipelineCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    pipe = TransformationPipeline(
        owner_id=user.id,
        name=payload.name.strip(),
        description=payload.description,
        source_dataset_id=payload.source_dataset_id,
    )
    db.add(pipe)
    db.flush()
    for idx, step in enumerate(payload.steps):
        db.add(
            TransformationStep(
                pipeline_id=pipe.id,
                step_order=idx,
                op_type=step["op_type"],
                label=step.get("label") or step["op_type"],
                params_json=step.get("params") or {},
                enabled=bool(step.get("enabled", True)),
            )
        )
    db.commit()
    db.refresh(pipe)
    return {"id": pipe.id, "name": pipe.name, "steps_count": len(pipe.steps)}


@router.post("/pipelines/{pipeline_id}/apply/{dataset_id}")
def apply_pipeline_to_dataset(
    pipeline_id: str,
    dataset_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    pipe = db.query(TransformationPipeline).filter(
        TransformationPipeline.id == pipeline_id,
        TransformationPipeline.owner_id == user.id,
    ).first()
    if not pipe:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    d = get_authorized_dataset(db, user, dataset_id, require_edit=True)
    path, prev_ver = get_current_parquet_path(db, d)
    df = read_parquet(path)
    executed = []
    for step in pipe.steps:
        if not step.enabled:
            continue
        try:
            df, stats = apply_operation(df, step.op_type, step.params_json or {})
            executed.append(stats)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Step '{step.label}' failed: {exc}")
    ver = record_new_version(db, d, df, user, summary=f"Applied pipeline '{pipe.name}' ({len(executed)} steps)")
    db.add(
        CleaningOperation(
            dataset_id=d.id,
            user_id=user.id,
            version_from=prev_ver.version_number,
            version_to=ver.version_number,
            op_type="pipeline",
            params_json={"pipeline_id": pipe.id, "pipeline_name": pipe.name},
            summary=f"Applied recipe '{pipe.name}' ({len(executed)} steps)",
            rows_affected=sum(x["rows_affected"] for x in executed),
            columns_affected=len(df.columns),
            status="applied",
            result_json={"steps": executed},
        )
    )
    db.commit()
    return {"version": ver.version_number, "steps_executed": executed, "quality_score": d.quality_score}


@router.delete("/pipelines/{pipeline_id}")
def delete_pipeline(pipeline_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    pipe = db.query(TransformationPipeline).filter(
        TransformationPipeline.id == pipeline_id,
        TransformationPipeline.owner_id == user.id,
    ).first()
    if not pipe:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    db.delete(pipe)
    db.commit()
    return {"status": "deleted"}
