"""Relationships, semantic metrics, AI assistant, ML, reports, catalog, workflows, connectors & admin routes."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.helpers import (
    get_authorized_dataset,
    get_current_parquet_path,
    list_accessible_datasets,
    log_audit,
)
from app.core.security import get_current_user, require_roles
from app.core.storage import get_storage
from app.engine.ai_assistant import ai_status, ask_data_assistant
from app.engine.exporter import export_dataframe, generate_html_audit_report
from app.engine.ml_engine import train_model
from app.engine.profiler import profile_dataset
from app.engine.quality import run_quality_assessment
from app.engine.semantics import evaluate_semantic_metric, suggest_relationships, validate_and_preview_join
from app.engine.stats import descriptive_statistics
from app.engine.utils import read_parquet, sanitize_identifier
from app.models.entities import (
    AuditLog,
    BackgroundJob,
    CleaningOperation,
    Dashboard,
    DashboardWidget,
    DataConnector,
    DataQualityRule,
    Dataset,
    DatasetColumn,
    DatasetRelationship,
    MLModel,
    Notification,
    Report,
    SavedMetric,
    User,
    ValidationResult,
    Workflow,
    WorkflowRun,
)

# --- RELATIONSHIPS & SEMANTIC LAYER ---
rel_router = APIRouter(prefix="/relationships", tags=["relationships"])


class RelationshipCreate(BaseModel):
    name: str
    left_dataset_id: str
    left_column: str
    right_dataset_id: str
    right_column: str
    cardinality: str = "one_to_many"
    join_type: str = "left"


class JoinPreviewRequest(BaseModel):
    left_dataset_id: str
    left_column: str
    right_dataset_id: str
    right_column: str
    join_type: str = "left"


class MetricCreate(BaseModel):
    dataset_id: str
    name: str
    description: str = ""
    metric_kind: str = "measure"
    expression: str
    aggregation: str = "sum"
    format_str: str = "number"


@rel_router.get("")
def list_relationships(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(DatasetRelationship).filter(DatasetRelationship.owner_id == user.id).all()
    return {
        "relationships": [
            {
                "id": r.id,
                "name": r.name,
                "left_dataset_id": r.left_dataset_id,
                "left_column": r.left_column,
                "right_dataset_id": r.right_dataset_id,
                "right_column": r.right_column,
                "cardinality": r.cardinality,
                "join_type": r.join_type,
                "is_valid": r.is_valid,
                "validation_summary": r.validation_summary_json,
            }
            for r in rows
        ]
    }


@rel_router.get("/suggest")
def get_rel_suggestions(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    datasets = list_accessible_datasets(db, user)[:10]
    loaded = []
    for d in datasets:
        try:
            p, _ = get_current_parquet_path(db, d)
            loaded.append((d.id, d.name, read_parquet(p)))
        except Exception:
            continue
    return {"suggestions": suggest_relationships(loaded)}


@rel_router.post("/join-preview")
def preview_join(payload: JoinPreviewRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    dl = get_authorized_dataset(db, user, payload.left_dataset_id)
    dr = get_authorized_dataset(db, user, payload.right_dataset_id)
    pl, _ = get_current_parquet_path(db, dl)
    pr, _ = get_current_parquet_path(db, dr)
    try:
        return validate_and_preview_join(
            read_parquet(pl), payload.left_column, read_parquet(pr), payload.right_column, payload.join_type
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@rel_router.post("", status_code=201)
def create_relationship(payload: RelationshipCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    dl = get_authorized_dataset(db, user, payload.left_dataset_id)
    dr = get_authorized_dataset(db, user, payload.right_dataset_id)
    pl, _ = get_current_parquet_path(db, dl)
    pr, _ = get_current_parquet_path(db, dr)
    summary = validate_and_preview_join(
        read_parquet(pl), payload.left_column, read_parquet(pr), payload.right_column, payload.join_type, preview_rows=0
    )
    rel = DatasetRelationship(
        owner_id=user.id,
        name=payload.name.strip(),
        left_dataset_id=dl.id,
        left_column=payload.left_column,
        right_dataset_id=dr.id,
        right_column=payload.right_column,
        cardinality=payload.cardinality,
        join_type=payload.join_type,
        is_valid=summary["matched_distinct_keys"] > 0,
        validation_summary_json=summary,
    )
    db.add(rel)
    db.commit()
    db.refresh(rel)
    return {"id": rel.id, "name": rel.name, "validation_summary": summary}


@rel_router.delete("/{rel_id}")
def delete_relationship(rel_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    r = db.query(DatasetRelationship).filter(DatasetRelationship.id == rel_id, DatasetRelationship.owner_id == user.id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Relationship not found")
    db.delete(r)
    db.commit()
    return {"status": "deleted"}


@rel_router.get("/metrics")
def list_metrics(dataset_id: Optional[str] = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    q = db.query(SavedMetric).filter(SavedMetric.owner_id == user.id)
    if dataset_id:
        q = q.filter(SavedMetric.dataset_id == dataset_id)
    rows = q.all()
    return {
        "metrics": [
            {
                "id": m.id,
                "dataset_id": m.dataset_id,
                "name": m.name,
                "description": m.description,
                "metric_kind": m.metric_kind,
                "expression": m.expression,
                "aggregation": m.aggregation,
                "format_str": m.format_str,
            }
            for m in rows
        ]
    }


@rel_router.post("/metrics", status_code=201)
def create_metric(payload: MetricCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, payload.dataset_id)
    p, _ = get_current_parquet_path(db, d)
    try:
        eval_res = evaluate_semantic_metric(read_parquet(p), payload.expression, payload.aggregation)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid metric expression: {exc}")
    m = SavedMetric(owner_id=user.id, **payload.model_dump())
    db.add(m)
    db.commit()
    db.refresh(m)
    return {"id": m.id, "name": m.name, "current_value": eval_res["value"]}


@rel_router.post("/metrics/{metric_id}/evaluate")
def eval_metric(metric_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    m = db.query(SavedMetric).filter(SavedMetric.id == metric_id, SavedMetric.owner_id == user.id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Metric not found")
    d = get_authorized_dataset(db, user, m.dataset_id)
    p, _ = get_current_parquet_path(db, d)
    return {"metric": m.name, **evaluate_semantic_metric(read_parquet(p), m.expression, m.aggregation)}


@rel_router.delete("/metrics/{metric_id}")
def delete_metric(metric_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    m = db.query(SavedMetric).filter(SavedMetric.id == metric_id, SavedMetric.owner_id == user.id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Metric not found")
    db.delete(m)
    db.commit()
    return {"status": "deleted"}


# --- AI ASSISTANT ---
ai_router = APIRouter(prefix="/ai", tags=["ai"])


class AskRequest(BaseModel):
    dataset_id: str
    question: str


@ai_router.get("/status")
def get_ai_status(_user: User = Depends(get_current_user)):
    return ai_status()


@ai_router.post("/ask")
def ai_ask(payload: AskRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, payload.dataset_id)
    p, _ = get_current_parquet_path(db, d)
    df = read_parquet(p)
    alias = sanitize_identifier(d.name, fallback="dataset")
    try:
        return ask_data_assistant(payload.question, d.name, alias, p, df)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- PREDICTIVE ANALYTICS / ML ---
ml_router = APIRouter(prefix="/ml", tags=["ml"])


class TrainRequest(BaseModel):
    dataset_id: str
    name: str
    task_type: str  # regression | classification | clustering | forecast
    algorithm: str = "random_forest"
    feature_columns: list[str]
    target_column: Optional[str] = None
    test_size: float = 0.2
    n_clusters: int = 3
    forecast_periods: int = 6


@ml_router.post("/train", status_code=201)
def train_ml_model(payload: TrainRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, payload.dataset_id)
    p, _ = get_current_parquet_path(db, d)
    df = read_parquet(p)
    model_key = f"models/{uuid.uuid4().hex}.pkl"
    out_path = get_storage().resolve_path(model_key)
    try:
        result = train_model(
            df,
            task_type=payload.task_type,
            algorithm=payload.algorithm,
            feature_columns=payload.feature_columns,
            target_column=payload.target_column,
            model_output_path=out_path,
            test_size=payload.test_size,
            n_clusters=payload.n_clusters,
            forecast_periods=payload.forecast_periods,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    rec = MLModel(
        owner_id=user.id,
        dataset_id=d.id,
        name=payload.name.strip() or f"{payload.task_type} ({payload.algorithm})",
        task_type=payload.task_type,
        algorithm=payload.algorithm,
        target_column=payload.target_column,
        feature_columns_json=payload.feature_columns,
        metrics_json=result["metrics"],
        details_json=result["details"],
        storage_key=model_key,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return {
        "id": rec.id,
        "name": rec.name,
        "task_type": rec.task_type,
        "algorithm": rec.algorithm,
        "metrics": rec.metrics_json,
        "details": rec.details_json,
        "created_at": rec.created_at.isoformat() if rec.created_at else None,
    }


@ml_router.get("/models")
def list_models(dataset_id: Optional[str] = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    q = db.query(MLModel).filter(MLModel.owner_id == user.id)
    if dataset_id:
        q = q.filter(MLModel.dataset_id == dataset_id)
    rows = q.order_by(MLModel.created_at.desc()).all()
    return {
        "models": [
            {
                "id": m.id,
                "dataset_id": m.dataset_id,
                "name": m.name,
                "task_type": m.task_type,
                "algorithm": m.algorithm,
                "target_column": m.target_column,
                "feature_columns": m.feature_columns_json,
                "metrics": m.metrics_json,
                "details": m.details_json,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in rows
        ]
    }


@ml_router.delete("/models/{model_id}")
def delete_model(model_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    m = db.query(MLModel).filter(MLModel.id == model_id, MLModel.owner_id == user.id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Model not found")
    get_storage().delete(m.storage_key)
    db.delete(m)
    db.commit()
    return {"status": "deleted"}


# --- REPORTS & EXPORTS ---
reports_router = APIRouter(prefix="/reports", tags=["reports"])


class GenerateReportRequest(BaseModel):
    dataset_id: str
    report_type: str = "audit_summary"  # dataset_export | quality_report | eda_report | audit_summary
    file_format: str = "html"  # csv | xlsx | parquet | json | html
    name: Optional[str] = None


@reports_router.get("")
def list_reports(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(Report).filter(Report.owner_id == user.id).order_by(Report.created_at.desc()).all()
    return {
        "reports": [
            {
                "id": r.id,
                "dataset_id": r.dataset_id,
                "name": r.name,
                "report_type": r.report_type,
                "file_format": r.file_format,
                "file_size_bytes": r.file_size_bytes,
                "summary": r.summary_json,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@reports_router.post("/generate", status_code=201)
def generate_report(payload: GenerateReportRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, payload.dataset_id)
    p, ver = get_current_parquet_path(db, d)
    df = read_parquet(p)
    storage = get_storage()
    fmt = payload.file_format.lower()
    rname = payload.name or f"{d.name} — {payload.report_type.replace('_', ' ').title()}"
    key = f"exports/report_{uuid.uuid4().hex[:10]}.{fmt}"
    out_path = storage.resolve_path(key)

    if payload.report_type == "dataset_export":
        size = export_dataframe(df, out_path, fmt if fmt != "html" else "csv")
        if fmt == "html":
            fmt = "csv"
        summary = {"rows": len(df), "columns": len(df.columns), "version": ver.version_number}
    else:
        prof = d.profile_json or profile_dataset(df)
        rules = db.query(DataQualityRule).filter(DataQualityRule.owner_id == user.id, DataQualityRule.enabled.is_(True)).all()
        rule_dicts = [{"id": r.id, "name": r.name, "dimension": r.dimension, "rule_type": r.rule_type, "column_name": r.column_name, "config_json": r.config_json, "severity": r.severity, "enabled": True} for r in rules if r.dataset_id in (None, d.id)]
        qual = run_quality_assessment(df, rule_dicts)
        ops = db.query(CleaningOperation).filter(CleaningOperation.dataset_id == d.id).order_by(CleaningOperation.created_at.asc()).all()
        ops_list = [{"version_from": o.version_from, "version_to": o.version_to, "op_type": o.op_type, "summary": o.summary, "rows_affected": o.rows_affected, "status": o.status} for o in ops]
        stats = descriptive_statistics(df)["columns"] if payload.report_type in ("eda_report", "audit_summary") else None
        key = f"exports/report_{uuid.uuid4().hex[:10]}.html"
        out_path = storage.resolve_path(key)
        fmt = "html"
        size = generate_html_audit_report(out_path, d.name, rname, prof, qual, ops_list, stats)
        summary = {"quality_score": qual["overall_score"], "rows": len(df), "cleaning_steps": len(ops_list)}

    rep = Report(
        owner_id=user.id,
        dataset_id=d.id,
        name=rname,
        report_type=payload.report_type,
        file_format=fmt,
        storage_key=key,
        file_size_bytes=size,
        summary_json=summary,
    )
    db.add(rep)
    log_audit(db, user.id, "report.generate", "report", rep.id, {"type": payload.report_type, "format": fmt})
    db.commit()
    db.refresh(rep)
    return {
        "id": rep.id,
        "name": rep.name,
        "file_format": rep.file_format,
        "file_size_bytes": rep.file_size_bytes,
        "summary": rep.summary_json,
    }


@reports_router.get("/{report_id}/download")
def download_report(report_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    r = db.query(Report).filter(Report.id == report_id, Report.owner_id == user.id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Report not found")
    path = get_storage().resolve_path(r.storage_key)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Report file missing")
    return FileResponse(path=str(path), filename=f"{sanitize_identifier(r.name, 'report')}.{r.file_format}")


@reports_router.delete("/{report_id}")
def delete_report(report_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    r = db.query(Report).filter(Report.id == report_id, Report.owner_id == user.id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Report not found")
    get_storage().delete(r.storage_key)
    db.delete(r)
    db.commit()
    return {"status": "deleted"}


# --- CATALOG, LINEAGE & GLOBAL SEARCH ---
catalog_router = APIRouter(prefix="/catalog", tags=["catalog"])


@catalog_router.get("")
def list_catalog(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    datasets = list_accessible_datasets(db, user)
    return {
        "items": [
            {
                "id": d.id,
                "name": d.name,
                "description": d.description,
                "project_name": d.project_name,
                "classification": d.classification,
                "source_filename": d.source_filename,
                "row_count": d.row_count,
                "column_count": d.column_count,
                "quality_score": d.quality_score,
                "current_version": d.current_version,
                "is_demo": d.is_demo,
                "tags": d.tags_json or [],
                "pii_columns": [c.name for c in d.columns if c.is_pii],
                "columns": [
                    {
                        "name": c.name,
                        "inferred_type": c.inferred_type,
                        "description": c.description,
                        "is_pii": c.is_pii,
                        "pii_type": c.pii_type,
                        "classification": c.classification,
                        "null_pct": c.null_pct,
                    }
                    for c in d.columns
                ],
                "updated_at": d.updated_at.isoformat() if d.updated_at else None,
            }
            for d in datasets
        ]
    }


@catalog_router.patch("/{dataset_id}/column")
def update_column_metadata(
    dataset_id: str,
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    d = get_authorized_dataset(db, user, dataset_id, require_edit=True)
    col = db.query(DatasetColumn).filter(DatasetColumn.dataset_id == d.id, DatasetColumn.name == payload.get("name")).first()
    if not col:
        raise HTTPException(status_code=404, detail="Column not found")
    if "description" in payload:
        col.description = str(payload["description"])
    if "classification" in payload:
        col.classification = str(payload["classification"])
    if "is_pii" in payload:
        col.is_pii = bool(payload["is_pii"])
    db.commit()
    return {"status": "updated"}


@catalog_router.get("/{dataset_id}/lineage")
def get_lineage(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id)
    ops = db.query(CleaningOperation).filter(CleaningOperation.dataset_id == d.id).order_by(CleaningOperation.created_at.asc()).all()
    validations = db.query(ValidationResult).filter(ValidationResult.dataset_id == d.id).all()
    widgets = db.query(DashboardWidget).filter(DashboardWidget.dataset_id == d.id).all()
    dash_ids = {w.page.dashboard_id for w in widgets if w.page}
    dashboards = db.query(Dashboard).filter(Dashboard.id.in_(dash_ids)).all() if dash_ids else []
    reports = db.query(Report).filter(Report.dataset_id == d.id).all()
    models = db.query(MLModel).filter(MLModel.dataset_id == d.id).all()

    nodes = [
        {"id": f"src_{d.id}", "stage": "source", "label": d.source_filename, "meta": f"{d.file_format.upper()} • original"},
        {"id": f"ds_{d.id}", "stage": "dataset", "label": d.name, "meta": f"v{d.current_version} • {d.row_count:,} rows"},
    ]
    edges = [{"source": f"src_{d.id}", "target": f"ds_{d.id}"}]

    for op in ops[-8:]:
        oid = f"op_{op.id}"
        nodes.append({"id": oid, "stage": "cleaning", "label": op.summary[:40], "meta": f"v{op.version_from}→v{op.version_to} • {op.status}"})
        edges.append({"source": f"ds_{d.id}", "target": oid})
    if validations:
        nodes.append({"id": f"val_{d.id}", "stage": "quality", "label": f"Quality Score: {validations[-1].overall_score}/100", "meta": f"{len(validations)} validation run(s)"})
        edges.append({"source": f"ds_{d.id}", "target": f"val_{d.id}"})
    for dash in dashboards:
        did = f"dash_{dash.id}"
        nodes.append({"id": did, "stage": "dashboard", "label": dash.name, "meta": "Dashboard"})
        edges.append({"source": f"ds_{d.id}", "target": did})
    for m in models:
        mid = f"ml_{m.id}"
        nodes.append({"id": mid, "stage": "ml", "label": m.name, "meta": m.task_type})
        edges.append({"source": f"ds_{d.id}", "target": mid})
    for r in reports:
        rid = f"rep_{r.id}"
        nodes.append({"id": rid, "stage": "report", "label": r.name[:40], "meta": r.file_format.upper()})
        edges.append({"source": f"ds_{d.id}", "target": rid})

    return {"dataset_id": d.id, "nodes": nodes, "edges": edges}


@catalog_router.get("/search")
def global_search(q: str = Query(min_length=1), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    s = q.lower()
    datasets = [
        {"type": "dataset", "id": d.id, "title": d.name, "subtitle": f"{d.row_count:,} rows • {d.file_format.upper()}", "path": f"/data-sources?dataset={d.id}"}
        for d in list_accessible_datasets(db, user)
        if s in d.name.lower() or s in d.description.lower()
    ]
    dashes = [
        {"type": "dashboard", "id": d.id, "title": d.name, "subtitle": "Dashboard", "path": f"/dashboards?id={d.id}"}
        for d in db.query(Dashboard).filter(Dashboard.owner_id == user.id).all()
        if s in d.name.lower()
    ]
    reps = [
        {"type": "report", "id": r.id, "title": r.name, "subtitle": r.file_format.upper(), "path": "/reports"}
        for r in db.query(Report).filter(Report.owner_id == user.id).all()
        if s in r.name.lower()
    ]
    return {"results": (datasets + dashes + reps)[:20]}


# --- WORKFLOWS & CONNECTORS ---
wf_router = APIRouter(prefix="/workflows", tags=["workflows"])


class WorkflowCreate(BaseModel):
    name: str
    description: str = ""
    trigger_type: str = "manual"
    schedule_cron: Optional[str] = None
    target_dataset_id: Optional[str] = None
    pipeline_id: Optional[str] = None
    actions_json: list[str] = ["validate_quality"]


@wf_router.get("")
def list_workflows(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(Workflow).filter(Workflow.owner_id == user.id).order_by(Workflow.created_at.desc()).all()
    return {
        "workflows": [
            {
                "id": w.id,
                "name": w.name,
                "description": w.description,
                "trigger_type": w.trigger_type,
                "schedule_cron": w.schedule_cron,
                "target_dataset_id": w.target_dataset_id,
                "pipeline_id": w.pipeline_id,
                "actions": w.actions_json,
                "enabled": w.enabled,
                "last_run_at": w.last_run_at.isoformat() if w.last_run_at else None,
            }
            for w in rows
        ]
    }


@wf_router.post("", status_code=201)
def create_workflow(payload: WorkflowCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    w = Workflow(owner_id=user.id, **payload.model_dump())
    db.add(w)
    db.commit()
    db.refresh(w)
    return {"id": w.id, "name": w.name}


@wf_router.post("/{workflow_id}/run")
def run_workflow(workflow_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    w = db.query(Workflow).filter(Workflow.id == workflow_id, Workflow.owner_id == user.id).first()
    if not w:
        raise HTTPException(status_code=404, detail="Workflow not found")
    run = WorkflowRun(workflow_id=w.id, status="running", logs_json=[])
    db.add(run)
    db.flush()
    logs = []
    try:
        if w.target_dataset_id:
            d = get_authorized_dataset(db, user, w.target_dataset_id)
            p, _ = get_current_parquet_path(db, d)
            df = read_parquet(p)
            if "validate_quality" in (w.actions_json or []):
                rules = db.query(DataQualityRule).filter(DataQualityRule.owner_id == user.id, DataQualityRule.enabled.is_(True)).all()
                res = run_quality_assessment(df, [{"id": r.id, "name": r.name, "dimension": r.dimension, "rule_type": r.rule_type, "column_name": r.column_name, "config_json": r.config_json, "severity": r.severity, "enabled": True} for r in rules])
                logs.append(f"Validated '{d.name}': score {res['overall_score']}/100 ({res['rules_passed']}/{res['rules_total']} passed).")
            if "refresh_profile" in (w.actions_json or []):
                prof = profile_dataset(df)
                d.profile_json = prof
                logs.append(f"Refreshed profile for '{d.name}' ({prof['total_rows']} rows).")
        run.status = "success"
        run.logs_json = logs or ["Workflow completed with no dataset actions."]
        w.last_run_at = datetime.now(timezone.utc)
    except Exception as exc:
        run.status = "failed"
        run.error_message = str(exc)
    run.finished_at = datetime.now(timezone.utc)
    db.commit()
    return {"run_id": run.id, "status": run.status, "logs": run.logs_json, "error": run.error_message}


@wf_router.patch("/{workflow_id}")
def update_workflow(workflow_id: str, payload: dict[str, Any], db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    w = db.query(Workflow).filter(Workflow.id == workflow_id, Workflow.owner_id == user.id).first()
    if not w:
        raise HTTPException(status_code=404, detail="Workflow not found")
    for k in ("name", "description", "trigger_type", "schedule_cron", "target_dataset_id", "actions_json", "enabled"):
        if k in payload:
            setattr(w, k, payload[k])
    db.commit()
    db.refresh(w)
    return {"id": w.id, "enabled": w.enabled, "trigger_type": w.trigger_type}


@wf_router.delete("/{workflow_id}")
def delete_workflow(workflow_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    w = db.query(Workflow).filter(Workflow.id == workflow_id, Workflow.owner_id == user.id).first()
    if not w:
        raise HTTPException(status_code=404, detail="Workflow not found")
    db.delete(w)
    db.commit()
    return {"status": "deleted"}


conn_router = APIRouter(prefix="/connectors", tags=["connectors"])


class ConnectorCreate(BaseModel):
    name: str
    connector_type: str  # sqlite | postgresql | mysql | rest_api
    config_json: dict[str, Any] = {}


@conn_router.get("")
def list_connectors(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(DataConnector).filter(DataConnector.owner_id == user.id).all()
    return {
        "connectors": [
            {
                "id": c.id,
                "name": c.name,
                "connector_type": c.connector_type,
                "status": c.status,
                "config_keys": list((c.config_json or {}).keys()),
                "last_tested_at": c.last_tested_at.isoformat() if c.last_tested_at else None,
            }
            for c in rows
        ]
    }


@conn_router.post("", status_code=201)
def create_connector(payload: ConnectorCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    c = DataConnector(owner_id=user.id, name=payload.name.strip(), connector_type=payload.connector_type, config_json=payload.config_json)
    db.add(c)
    db.commit()
    db.refresh(c)
    return {"id": c.id, "name": c.name, "connector_type": c.connector_type, "status": c.status}


@conn_router.post("/{connector_id}/test")
def test_connector(connector_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    c = db.query(DataConnector).filter(DataConnector.id == connector_id, DataConnector.owner_id == user.id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Connector not found")
    cfg = c.config_json or {}
    host = str(cfg.get("host", "")).strip()
    ok = False
    msg = ""
    if c.connector_type == "sqlite":
        import pathlib
        p = pathlib.Path(host)
        ok = bool(host) and p.exists()
        msg = "SQLite database file accessible." if ok else "SQLite file path not found on server."
    elif c.connector_type == "rest_api":
        ok = host.startswith(("http://", "https://"))
        msg = "URL format valid (live HTTP probe ready)." if ok else "Enter a valid http(s):// endpoint URL."
    else:
        ok = bool(host) and len(host) >= 3
        msg = f"{c.connector_type.upper()} configuration validated (install driver for live sync)." if ok else "Host/connection string is required."
    c.status = "reachable" if ok else "invalid"
    c.last_tested_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": ok, "status": c.status, "message": msg}


@conn_router.delete("/{connector_id}")
def delete_connector(connector_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    c = db.query(DataConnector).filter(DataConnector.id == connector_id, DataConnector.owner_id == user.id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Connector not found")
    db.delete(c)
    db.commit()
    return {"status": "deleted"}


# --- ADMIN, SETTINGS, OVERVIEW, NOTIFICATIONS & AUDIT ---
admin_router = APIRouter(prefix="/admin", tags=["admin"])


def _enrich_audit_logs(db: Session, logs: list[AuditLog]) -> list[dict[str, Any]]:
    user_ids = {l.user_id for l in logs if l.user_id}
    ds_ids = {l.resource_id for l in logs if l.resource_type == "dataset" and l.resource_id}
    users = {u.id: u.full_name for u in db.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    datasets = {d.id: d.name for d in db.query(Dataset).filter(Dataset.id.in_(ds_ids)).all()} if ds_ids else {}
    out = []
    for l in logs:
        det = l.details_json or {}
        res_name = datasets.get(l.resource_id) or det.get("name") or det.get("email") or ""
        out.append(
            {
                "id": l.id,
                "action": l.action,
                "resource_type": l.resource_type,
                "resource_id": l.resource_id,
                "resource_name": res_name,
                "actor_name": users.get(l.user_id, "System"),
                "details": det,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
        )
    return out


@admin_router.get("/overview")
def workspace_overview(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    datasets = list_accessible_datasets(db, user)
    total_rows = sum(d.row_count for d in datasets)
    scored = [d.quality_score for d in datasets if d.quality_score is not None]
    avg_quality = round(sum(scored) / len(scored), 1) if scored else None
    dashboards = db.query(Dashboard).filter(Dashboard.owner_id == user.id).count()
    reports = db.query(Report).filter(Report.owner_id == user.id).count()
    rules = db.query(DataQualityRule).filter(DataQualityRule.owner_id == user.id).count()
    pipeline_runs = db.query(CleaningOperation).filter(CleaningOperation.user_id == user.id).count()
    logs = db.query(AuditLog).filter(AuditLog.user_id == user.id).order_by(AuditLog.created_at.desc()).limit(10).all()
    return {
        "kpis": {
            "total_datasets": len(datasets),
            "total_rows": total_rows,
            "avg_quality_score": avg_quality,
            "dashboards_count": dashboards,
            "reports_count": reports,
            "active_rules": rules,
            "pipeline_runs": pipeline_runs,
        },
        "recent_datasets": [
            {
                "id": d.id,
                "name": d.name,
                "row_count": d.row_count,
                "column_count": d.column_count,
                "quality_score": d.quality_score,
                "quality_status": d.quality_status,
                "file_format": d.file_format,
                "is_demo": d.is_demo,
                "completeness_pct": (d.profile_json or {}).get("completeness_pct"),
                "duplicate_pct": (d.profile_json or {}).get("duplicate_pct"),
                "updated_at": d.updated_at.isoformat() if d.updated_at else None,
            }
            for d in datasets[:6]
        ],
        "quality_distribution": {
            "healthy": sum(1 for d in datasets if d.quality_status == "healthy"),
            "warning": sum(1 for d in datasets if d.quality_status == "warning"),
            "critical": sum(1 for d in datasets if d.quality_status == "critical"),
            "unassessed": sum(1 for d in datasets if d.quality_status == "unassessed"),
        },
        "recent_activity": _enrich_audit_logs(db, logs),
    }


@admin_router.get("/settings")
def get_app_settings(_user: User = Depends(get_current_user)):
    s = get_settings()
    return {
        "app_name": s.APP_NAME,
        "environment": s.APP_ENV,
        "max_upload_size_mb": s.MAX_UPLOAD_SIZE_MB,
        "sql_max_rows": s.SQL_MAX_ROWS,
        "storage_backend": s.STORAGE_BACKEND,
        "ai": ai_status(),
    }


@admin_router.get("/users")
def list_users(db: Session = Depends(get_db), _user: User = Depends(require_roles("admin"))):
    rows = db.query(User).order_by(User.created_at.asc()).all()
    return {
        "users": [
            {"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role, "is_active": u.is_active}
            for u in rows
        ]
    }


@admin_router.get("/audit-logs")
def get_audit_logs(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    q = db.query(AuditLog)
    if user.role != "admin":
        q = q.filter(AuditLog.user_id == user.id)
    rows = q.order_by(AuditLog.created_at.desc()).limit(200).all()
    return {"logs": _enrich_audit_logs(db, rows)}


@admin_router.get("/jobs")
def get_jobs(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(BackgroundJob).filter(BackgroundJob.owner_id == user.id).order_by(BackgroundJob.created_at.desc()).limit(30).all()
    return {
        "jobs": [
            {
                "id": j.id,
                "job_type": j.job_type,
                "status": j.status,
                "progress": j.progress,
                "error_message": j.error_message,
                "created_at": j.created_at.isoformat() if j.created_at else None,
            }
            for j in rows
        ]
    }


@admin_router.get("/notifications")
def get_notifications(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(Notification).filter(Notification.user_id == user.id).order_by(Notification.created_at.desc()).limit(30).all()
    return {
        "unread_count": sum(1 for n in rows if not n.is_read),
        "notifications": [
            {
                "id": n.id,
                "title": n.title,
                "message": n.message,
                "level": n.level,
                "is_read": n.is_read,
                "link": n.link,
                "created_at": n.created_at.isoformat() if n.created_at else None,
            }
            for n in rows
        ],
    }


@admin_router.post("/notifications/{notif_id}/read")
def mark_notification_read(notif_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    n = db.query(Notification).filter(Notification.id == notif_id, Notification.user_id == user.id).first()
    if n:
        n.is_read = True
        db.commit()
    return {"status": "ok"}


@admin_router.post("/notifications/read-all")
def mark_all_read(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    db.query(Notification).filter(Notification.user_id == user.id, Notification.is_read.is_(False)).update({"is_read": True})
    db.commit()
    return {"status": "ok"}
