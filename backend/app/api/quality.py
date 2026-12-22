"""Data quality rules, validations, history, and schema drift routes."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.helpers import get_authorized_dataset, get_current_parquet_path, notify
from app.core.security import get_current_user
from app.engine.quality import run_quality_assessment
from app.engine.utils import read_parquet
from app.models.entities import DataQualityRule, SchemaDriftEvent, User, ValidationResult

router = APIRouter(prefix="/quality", tags=["quality"])


class RulePayload(BaseModel):
    dataset_id: Optional[str] = None
    name: str
    description: str = ""
    dimension: str = "validity"
    rule_type: str
    column_name: Optional[str] = None
    config_json: dict[str, Any] = {}
    severity: str = "warning"
    enabled: bool = True


def _rule_dto(r: DataQualityRule) -> dict:
    return {
        "id": r.id,
        "dataset_id": r.dataset_id,
        "name": r.name,
        "description": r.description,
        "dimension": r.dimension,
        "rule_type": r.rule_type,
        "column_name": r.column_name,
        "config_json": r.config_json or {},
        "severity": r.severity,
        "enabled": r.enabled,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.get("/rules")
def list_rules(
    dataset_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    q = db.query(DataQualityRule).filter(DataQualityRule.owner_id == user.id)
    if dataset_id:
        q = q.filter(or_(DataQualityRule.dataset_id == dataset_id, DataQualityRule.dataset_id.is_(None)))
    return {"rules": [_rule_dto(r) for r in q.order_by(DataQualityRule.created_at.desc()).all()]}


@router.post("/rules", status_code=201)
def create_rule(payload: RulePayload, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if payload.dataset_id:
        get_authorized_dataset(db, user, payload.dataset_id)
    if payload.rule_type == "range":
        cfg = payload.config_json or {}
        min_v = cfg.get("min")
        max_v = cfg.get("max")
        has_min = min_v is not None and str(min_v).strip() != ""
        has_max = max_v is not None and str(max_v).strip() != ""
        if not has_min and not has_max:
            raise HTTPException(
                status_code=400,
                detail="Numeric Range rules require at least a Min value or Max value.",
            )
        if has_min and has_max and float(min_v) > float(max_v):
            raise HTTPException(
                status_code=400,
                detail="Min value cannot be greater than Max value.",
            )
    rule = DataQualityRule(owner_id=user.id, **payload.model_dump())
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return _rule_dto(rule)


@router.patch("/rules/{rule_id}")
def update_rule(
    rule_id: str,
    payload: RulePayload,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rule = db.query(DataQualityRule).filter(DataQualityRule.id == rule_id, DataQualityRule.owner_id == user.id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(rule, k, v)
    db.commit()
    db.refresh(rule)
    return _rule_dto(rule)


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rule = db.query(DataQualityRule).filter(DataQualityRule.id == rule_id, DataQualityRule.owner_id == user.id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    db.delete(rule)
    db.commit()
    return {"status": "deleted"}


@router.post("/{dataset_id}/validate")
def validate_dataset(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id)
    path, ver = get_current_parquet_path(db, d)
    df = read_parquet(path)
    rules = (
        db.query(DataQualityRule)
        .filter(
            DataQualityRule.owner_id == user.id,
            DataQualityRule.enabled.is_(True),
            or_(DataQualityRule.dataset_id == d.id, DataQualityRule.dataset_id.is_(None)),
        )
        .all()
    )
    assessment = run_quality_assessment(df, [_rule_dto(r) for r in rules])
    vr = ValidationResult(
        dataset_id=d.id,
        version_number=ver.version_number,
        overall_score=assessment["overall_score"],
        dimension_scores_json=assessment["dimension_scores"],
        rules_total=assessment["rules_total"],
        rules_passed=assessment["rules_passed"],
        rules_failed=assessment["rules_failed"],
        details_json=assessment["details"],
        created_by=user.id,
    )
    db.add(vr)
    d.quality_score = assessment["overall_score"]
    d.quality_status = assessment["quality_status"]
    if assessment["rules_failed"] > 0:
        notify(
            db,
            user.id,
            f"Quality validation: {assessment['rules_failed']} rule(s) failed",
            f"Dataset '{d.name}' scored {assessment['overall_score']}/100.",
            level="warning",
            link="/data-quality",
        )
    db.commit()
    return {"id": vr.id, "dataset_id": d.id, "version": ver.version_number, **assessment}


@router.get("/{dataset_id}/baseline")
def baseline_quality_scores(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Return cached 6-dimension baseline quality scores computed from real dataset data (no — dashes on load)."""
    d = get_authorized_dataset(db, user, dataset_id)
    path, ver = get_current_parquet_path(db, d)
    df = read_parquet(path)
    rules = (
        db.query(DataQualityRule)
        .filter(
            DataQualityRule.owner_id == user.id,
            DataQualityRule.enabled.is_(True),
            or_(DataQualityRule.dataset_id == d.id, DataQualityRule.dataset_id.is_(None)),
        )
        .all()
    )
    assessment = run_quality_assessment(df, [_rule_dto(r) for r in rules])
    return {"dataset_id": d.id, "version": ver.version_number, **assessment}


@router.get("/{dataset_id}/failing-rows/{rule_id}")
def export_failing_rows(
    dataset_id: str,
    rule_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Download a CSV of rows violating a specific data quality rule."""
    import re as _re
    import uuid as _uuid
    import pandas as _pd
    from fastapi.responses import FileResponse
    from app.core.storage import get_storage
    from app.engine.sandbox import evaluate_expression

    d = get_authorized_dataset(db, user, dataset_id)
    rule = db.query(DataQualityRule).filter(DataQualityRule.id == rule_id, DataQualityRule.owner_id == user.id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    path, _ = get_current_parquet_path(db, d)
    df = read_parquet(path)
    col = rule.column_name
    cfg = rule.config_json or {}
    mask = _pd.Series(False, index=df.index)

    if rule.rule_type == "not_null" and col in df.columns:
        mask = df[col].isna() | (df[col].astype(str).str.strip() == "")
    elif rule.rule_type == "unique" and col in df.columns:
        mask = df[col].duplicated(keep=False) & df[col].notna()
    elif rule.rule_type == "range" and col in df.columns:
        num = _pd.to_numeric(df[col], errors="coerce")
        if cfg.get("min") is not None:
            mask = mask | (num < float(cfg["min"]))
        if cfg.get("max") is not None:
            mask = mask | (num > float(cfg["max"]))
        mask = mask | (df[col].notna() & num.isna())
    elif rule.rule_type == "regex" and col in df.columns:
        pat = _re.compile(str(cfg.get("pattern", ".*")))
        mask = df[col].notna() & ~df[col].astype(str).map(lambda v: bool(pat.match(v)))
    elif rule.rule_type == "date_valid" and col in df.columns:
        dt = _pd.to_datetime(df[col], errors="coerce")
        mask = df[col].notna() & dt.isna()
    elif rule.rule_type == "expression":
        mask = ~evaluate_expression(df, str(cfg.get("expression", ""))).fillna(False).astype(bool)

    failing = df.loc[mask]
    out_path = get_storage().resolve_path(f"exports/dq_fail_{_uuid.uuid4().hex[:8]}.csv")
    failing.to_csv(out_path, index=False)
    return FileResponse(path=str(out_path), filename=f"failing_rows_{rule.name.replace(' ', '_')}.csv")


@router.get("/{dataset_id}/results")
def validation_results(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id)
    rows = (
        db.query(ValidationResult)
        .filter(ValidationResult.dataset_id == d.id)
        .order_by(ValidationResult.created_at.desc())
        .limit(20)
        .all()
    )
    return {
        "results": [
            {
                "id": r.id,
                "version_number": r.version_number,
                "overall_score": r.overall_score,
                "dimension_scores": r.dimension_scores_json,
                "rules_total": r.rules_total,
                "rules_passed": r.rules_passed,
                "rules_failed": r.rules_failed,
                "details": r.details_json,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.get("/{dataset_id}/drift")
def drift_events(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id)
    events = (
        db.query(SchemaDriftEvent)
        .filter(SchemaDriftEvent.dataset_id == d.id)
        .order_by(SchemaDriftEvent.created_at.desc())
        .all()
    )
    return {
        "events": [
            {
                "id": e.id,
                "from_version": e.from_version,
                "to_version": e.to_version,
                "severity": e.severity,
                "changes": e.changes_json,
                "acknowledged": e.acknowledged,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in events
        ]
    }


@router.post("/drift/{event_id}/acknowledge")
def acknowledge_drift(event_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    ev = db.query(SchemaDriftEvent).filter(SchemaDriftEvent.id == event_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Event not found")
    get_authorized_dataset(db, user, ev.dataset_id)
    ev.acknowledged = True
    db.commit()
    return {"status": "acknowledged"}
