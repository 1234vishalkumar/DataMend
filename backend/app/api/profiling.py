"""Data profiling endpoints."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.datasets import _sync_dataset_columns
from app.core.database import get_db
from app.core.helpers import get_authorized_dataset, get_current_parquet_path
from app.core.security import get_current_user
from app.engine.profiler import profile_dataset
from app.engine.utils import read_parquet
from app.models.entities import User

router = APIRouter(prefix="/profiling", tags=["profiling"])


@router.get("/{dataset_id}/profile")
def get_profile(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id)
    if d.profile_json:
        return {"dataset_id": d.id, "dataset_name": d.name, "version": d.current_version, "profile": d.profile_json}
    path, ver = get_current_parquet_path(db, d)
    df = read_parquet(path)
    profile = profile_dataset(df)
    d.profile_json = profile
    d.quality_score = profile["overall_quality_score"]
    d.profile_updated_at = datetime.now(timezone.utc)
    _sync_dataset_columns(db, d, profile)
    db.commit()
    return {"dataset_id": d.id, "dataset_name": d.name, "version": ver.version_number, "profile": profile}


@router.post("/{dataset_id}/profile/refresh")
def refresh_profile(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id)
    path, ver = get_current_parquet_path(db, d)
    df = read_parquet(path)
    profile = profile_dataset(df)
    d.profile_json = profile
    d.quality_score = profile["overall_quality_score"]
    d.quality_status = "healthy" if d.quality_score >= 85 else ("warning" if d.quality_score >= 65 else "critical")
    d.profile_updated_at = datetime.now(timezone.utc)
    _sync_dataset_columns(db, d, profile)
    db.commit()
    return {"dataset_id": d.id, "version": ver.version_number, "profile": profile}


@router.get("/{dataset_id}/columns/{column_name}")
def get_column_profile(
    dataset_id: str,
    column_name: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    d = get_authorized_dataset(db, user, dataset_id)
    prof = d.profile_json
    if not prof:
        path, _ = get_current_parquet_path(db, d)
        prof = profile_dataset(read_parquet(path))
    for col in prof.get("columns", []):
        if col["name"] == column_name:
            return col
    raise HTTPException(status_code=404, detail=f"Column '{column_name}' not found")
