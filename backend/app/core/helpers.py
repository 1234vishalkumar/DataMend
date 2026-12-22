"""Shared audit logging and dataset access helpers."""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.storage import get_storage
from app.models.entities import AuditLog, Dataset, DatasetPermission, DatasetVersion, Notification, User


def log_audit(
    db: Session,
    user_id: Optional[str],
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    details: Optional[dict] = None,
    ip_address: Optional[str] = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details_json=details or {},
            ip_address=ip_address,
        )
    )


def notify(
    db: Session,
    user_id: str,
    title: str,
    message: str,
    level: str = "info",
    link: Optional[str] = None,
) -> None:
    db.add(
        Notification(
            user_id=user_id,
            title=title,
            message=message,
            level=level,
            link=link,
        )
    )


def get_authorized_dataset(
    db: Session,
    user: User,
    dataset_id: str,
    require_edit: bool = False,
) -> Dataset:
    dataset = db.query(Dataset).filter(Dataset.id == dataset_id).first()
    if not dataset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    if user.role == "admin" or dataset.owner_id == user.id:
        return dataset
    perm = (
        db.query(DatasetPermission)
        .filter(
            DatasetPermission.dataset_id == dataset_id,
            DatasetPermission.user_id == user.id,
        )
        .first()
    )
    if not perm:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to dataset")
    if require_edit and perm.access_level not in ("edit", "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Edit permission required")
    return dataset


def get_current_parquet_path(db: Session, dataset: Dataset, version: Optional[int] = None):
    target_v = version or dataset.current_version
    ver = (
        db.query(DatasetVersion)
        .filter(
            DatasetVersion.dataset_id == dataset.id,
            DatasetVersion.version_number == target_v,
        )
        .first()
    )
    if not ver:
        raise HTTPException(status_code=404, detail=f"Version {target_v} not found")
    path = get_storage().resolve_path(ver.storage_key)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Dataset storage file is missing")
    return path, ver


def list_accessible_datasets(db: Session, user: User) -> list[Dataset]:
    if user.role == "admin":
        return db.query(Dataset).order_by(Dataset.updated_at.desc()).all()
    shared_ids = [
        p.dataset_id
        for p in db.query(DatasetPermission)
        .filter(DatasetPermission.user_id == user.id)
        .all()
    ]
    from sqlalchemy import or_

    return (
        db.query(Dataset)
        .filter(or_(Dataset.owner_id == user.id, Dataset.id.in_(shared_ids) if shared_ids else False))
        .order_by(Dataset.updated_at.desc())
        .all()
    )
