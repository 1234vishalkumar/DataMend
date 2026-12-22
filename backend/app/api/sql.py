"""DuckDB read-only SQL workspace routes."""
from __future__ import annotations

import uuid
from typing import Optional

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.helpers import get_current_parquet_path, list_accessible_datasets
from app.core.security import get_current_user
from app.core.storage import get_storage
from app.engine.exporter import export_dataframe
from app.engine.sql_engine import execute_duckdb_query, validate_readonly_sql
from app.engine.utils import sanitize_identifier
from app.models.entities import SQLQuery, SQLView, User

router = APIRouter(prefix="/sql", tags=["sql"])


class ExecuteSQLRequest(BaseModel):
    query: str
    max_rows: Optional[int] = 1000
    save_as_name: Optional[str] = None


class SavedViewRequest(BaseModel):
    name: str
    description: str = ""
    query_text: str


class ExportSQLRequest(BaseModel):
    query: str
    file_format: str = "csv"


def _build_dataset_aliases(db: Session, user: User):
    datasets = list_accessible_datasets(db, user)
    seen: dict[str, int] = {}
    aliases = []
    schema_info = []
    for d in datasets:
        base = sanitize_identifier(d.name, fallback="dataset")
        if base in seen:
            seen[base] += 1
            alias = f"{base}_{seen[base]}"
        else:
            seen[base] = 0
            alias = base
        try:
            path, _ = get_current_parquet_path(db, d)
            aliases.append((alias, path))
            schema_info.append(
                {
                    "dataset_id": d.id,
                    "dataset_name": d.name,
                    "table_name": alias,
                    "row_count": d.row_count,
                    "columns": [
                        {"name": c.name, "type": c.inferred_type}
                        for c in d.columns
                    ],
                }
            )
        except Exception:
            continue
    return aliases, schema_info


@router.get("/schema")
def sql_schema(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _, schema_info = _build_dataset_aliases(db, user)
    views = db.query(SQLView).filter(SQLView.owner_id == user.id).all()
    return {
        "tables": schema_info,
        "views": [{"id": v.id, "name": v.name, "description": v.description, "query_text": v.query_text} for v in views],
    }


@router.post("/execute")
def execute_sql(payload: ExecuteSQLRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    aliases, _ = _build_dataset_aliases(db, user)
    views = [(v.name, v.query_text) for v in db.query(SQLView).filter(SQLView.owner_id == user.id).all()]
    try:
        result = execute_duckdb_query(payload.query, aliases, saved_views=views, max_rows=payload.max_rows)
        rec = SQLQuery(
            owner_id=user.id,
            name=payload.save_as_name,
            query_text=payload.query,
            is_saved=bool(payload.save_as_name),
            duration_ms=result["duration_ms"],
            row_count=result["row_count"],
            status="success",
        )
        db.add(rec)
        db.commit()
        return {**result, "query_id": rec.id}
    except Exception as exc:
        rec = SQLQuery(
            owner_id=user.id,
            name=payload.save_as_name,
            query_text=payload.query,
            is_saved=False,
            status="error",
            error_message=str(exc),
        )
        db.add(rec)
        db.commit()
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/history")
def sql_history(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(SQLQuery).filter(SQLQuery.owner_id == user.id).order_by(SQLQuery.created_at.desc()).limit(80).all()
    # Deduplicate identical consecutive queries
    deduped = []
    last_norm = None
    for r in rows:
        norm = " ".join((r.query_text or "").strip().split()).lower()
        if norm == last_norm and not r.is_saved:
            continue
        last_norm = norm
        deduped.append(
            {
                "id": r.id,
                "name": r.name,
                "query_text": r.query_text,
                "is_saved": r.is_saved,
                "duration_ms": r.duration_ms,
                "row_count": r.row_count,
                "status": r.status,
                "error_message": r.error_message,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )
        if len(deduped) >= 35:
            break
    return {"history": deduped}


class SaveAsDatasetRequest(BaseModel):
    query: str
    name: str


@router.post("/save-as-dataset", status_code=201)
def save_query_as_dataset(payload: SaveAsDatasetRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    from app.api.datasets import _persist_new_dataset

    aliases, _ = _build_dataset_aliases(db, user)
    views = [(v.name, v.query_text) for v in db.query(SQLView).filter(SQLView.owner_id == user.id).all()]
    result = execute_duckdb_query(payload.query, aliases, saved_views=views, max_rows=10_000)
    df = pd.DataFrame(result["rows"], columns=result["columns"])
    raw_key = get_storage().save_bytes("raw", "csv", df.to_csv(index=False).encode("utf-8"))
    ds = _persist_new_dataset(
        db,
        user,
        name=payload.name.strip() or "SQL Result",
        description="Materialized from SQL Workspace query.",
        project_name="SQL Views",
        source_filename=f"{sanitize_identifier(payload.name, 'sql_result')}.csv",
        file_format="csv",
        file_size_bytes=0,
        raw_key=raw_key,
        df=df,
        meta={"source_sql": payload.query},
    )
    return {"id": ds.id, "name": ds.name, "row_count": ds.row_count, "column_count": ds.column_count}


@router.get("/saved")
def saved_queries(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = (
        db.query(SQLQuery)
        .filter(SQLQuery.owner_id == user.id, SQLQuery.is_saved.is_(True))
        .order_by(SQLQuery.created_at.desc())
        .all()
    )
    return {"queries": [{"id": r.id, "name": r.name, "query_text": r.query_text, "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]}


@router.delete("/saved/{query_id}")
def delete_saved_query(query_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    r = db.query(SQLQuery).filter(SQLQuery.id == query_id, SQLQuery.owner_id == user.id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Query not found")
    db.delete(r)
    db.commit()
    return {"status": "deleted"}


@router.post("/views", status_code=201)
def create_view(payload: SavedViewRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        safe_q = validate_readonly_sql(payload.query_text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    alias = sanitize_identifier(payload.name, fallback="view")
    v = SQLView(owner_id=user.id, name=alias, description=payload.description, query_text=safe_q)
    db.add(v)
    db.commit()
    db.refresh(v)
    return {"id": v.id, "name": v.name, "description": v.description, "query_text": v.query_text}


@router.delete("/views/{view_id}")
def delete_view(view_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    v = db.query(SQLView).filter(SQLView.id == view_id, SQLView.owner_id == user.id).first()
    if not v:
        raise HTTPException(status_code=404, detail="View not found")
    db.delete(v)
    db.commit()
    return {"status": "deleted"}


@router.post("/export")
def export_sql(payload: ExportSQLRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    aliases, _ = _build_dataset_aliases(db, user)
    views = [(v.name, v.query_text) for v in db.query(SQLView).filter(SQLView.owner_id == user.id).all()]
    try:
        result = execute_duckdb_query(payload.query, aliases, saved_views=views, max_rows=10_000)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    df = pd.DataFrame(result["rows"], columns=result["columns"])
    fmt = payload.file_format.lower()
    if fmt not in ("csv", "xlsx", "parquet", "json"):
        raise HTTPException(status_code=400, detail="Format must be csv, xlsx, parquet, or json")
    path = get_storage().resolve_path(f"exports/sql_{uuid.uuid4().hex[:10]}.{fmt}")
    export_dataframe(df, path, fmt)
    return FileResponse(path=str(path), filename=f"query_result.{fmt}")
