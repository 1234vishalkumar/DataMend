"""Dataset ingestion, preview, CRUD, pagination/filtering, versioning, and downloads."""
from __future__ import annotations

import json
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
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
    notify,
)
from app.core.security import get_current_user
from app.core.storage import get_storage
from app.engine.exporter import export_dataframe
from app.engine.ingestion import (
    inspect_file,
    load_dataframe_from_file,
    merge_dataframes_flexible,
    validate_file_signature,
)
from app.engine.profiler import profile_dataset
from app.engine.quality import detect_schema_drift
from app.engine.utils import df_to_records, read_parquet, schema_snapshot, strip_known_extensions, write_parquet
from app.models.entities import Dataset, DatasetColumn, DatasetVersion, SchemaDriftEvent, User

router = APIRouter(prefix="/datasets", tags=["datasets"])


def _dataset_dto(d: Dataset) -> dict:
    return {
        "id": d.id,
        "name": d.name,
        "description": d.description,
        "tags": d.tags_json or [],
        "project_name": d.project_name,
        "source_type": d.source_type,
        "source_filename": d.source_filename,
        "file_format": d.file_format,
        "file_size_bytes": d.file_size_bytes,
        "current_version": d.current_version,
        "max_version": d.max_version,
        "row_count": d.row_count,
        "column_count": d.column_count,
        "status": d.status,
        "quality_score": d.quality_score,
        "quality_status": d.quality_status,
        "is_demo": d.is_demo,
        "classification": d.classification,
        "metadata": d.metadata_json or {},
        "created_at": d.created_at.isoformat() if d.created_at else None,
        "updated_at": d.updated_at.isoformat() if d.updated_at else None,
    }


def _sync_dataset_columns(db: Session, dataset: Dataset, profile: dict) -> None:
    existing = {c.name: c for c in db.query(DatasetColumn).filter(DatasetColumn.dataset_id == dataset.id).all()}
    seen = set()
    for idx, col in enumerate(profile.get("columns", [])):
        name = col["name"]
        seen.add(name)
        if name in existing:
            rec = existing[name]
            rec.position = idx
            rec.inferred_type = col["logical_type"]
            rec.is_pii = col["is_pii"]
            rec.pii_type = col.get("pii_type")
            rec.nullable = col["missing_count"] > 0
            rec.null_pct = col["missing_pct"]
            rec.distinct_count = col["distinct_count"]
        else:
            db.add(
                DatasetColumn(
                    dataset_id=dataset.id,
                    name=name,
                    position=idx,
                    inferred_type=col["logical_type"],
                    is_pii=col["is_pii"],
                    pii_type=col.get("pii_type"),
                    nullable=col["missing_count"] > 0,
                    null_pct=col["missing_pct"],
                    distinct_count=col["distinct_count"],
                )
            )
    for name, rec in existing.items():
        if name not in seen:
            db.delete(rec)


def _save_upload_to_temp(upload: UploadFile) -> tuple[Path, int, bytes]:
    settings = get_settings()
    suffix = Path(upload.filename or "").suffix.lower()
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    total = 0
    head = b""
    try:
        while True:
            chunk = upload.file.read(1024 * 1024)
            if not chunk:
                break
            if not head:
                head = chunk[:4096]
            total += len(chunk)
            if total > settings.max_upload_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"File exceeds maximum allowed size ({settings.MAX_UPLOAD_SIZE_MB} MB)",
                )
            tmp.write(chunk)
        tmp.close()
        return Path(tmp.name), total, head
    except Exception:
        tmp.close()
        Path(tmp.name).unlink(missing_ok=True)
        raise


@router.get("")
def list_datasets(
    search: Optional[str] = Query(default=None),
    project: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    datasets = list_accessible_datasets(db, user)
    if search:
        s = search.lower()
        datasets = [d for d in datasets if s in d.name.lower() or s in d.description.lower() or s in d.source_filename.lower()]
    if project:
        datasets = [d for d in datasets if d.project_name == project]
    return {"datasets": [_dataset_dto(d) for d in datasets]}


@router.post("/preview")
def preview_upload(
    file: UploadFile = File(...),
    sheet_name: Optional[str] = Form(default=None),
    delimiter: Optional[str] = Form(default=None),
    encoding: Optional[str] = Form(default=None),
    has_header: bool = Form(default=True),
    _user: User = Depends(get_current_user),
):
    tmp_path, size_bytes, head = _save_upload_to_temp(file)
    try:
        fmt = validate_file_signature(file.filename or "", head)
        info = inspect_file(
            tmp_path,
            file_format=fmt,
            sheet_name=sheet_name or None,
            delimiter=delimiter or None,
            encoding=encoding or None,
            has_header=has_header,
        )
        info["filename"] = file.filename
        info["file_size_bytes"] = size_bytes
        return info
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        tmp_path.unlink(missing_ok=True)


def _persist_new_dataset(
    db: Session,
    user: User,
    name: str,
    description: str,
    project_name: str,
    source_filename: str,
    file_format: str,
    file_size_bytes: int,
    raw_key: str,
    df,
    meta: dict,
    is_demo: bool = False,
) -> Dataset:
    dataset_id = str(uuid.uuid4())
    storage = get_storage()
    parquet_key = f"processed/{dataset_id}/v1.parquet"
    parquet_path = storage.resolve_path(parquet_key)
    write_parquet(df, parquet_path)

    profile = profile_dataset(df)
    qscore = profile["overall_quality_score"]
    qstatus = "healthy" if qscore >= 85 else ("warning" if qscore >= 65 else "critical")

    dataset = Dataset(
        id=dataset_id,
        owner_id=user.id,
        workspace_id=user.workspace_id,
        name=strip_known_extensions(name) if name and name.strip() else strip_known_extensions(source_filename),
        description=description.strip(),
        project_name=project_name.strip() or "General",
        source_type="demo" if is_demo else "upload",
        source_filename=Path(source_filename).name,
        file_format=file_format,
        file_size_bytes=file_size_bytes,
        raw_storage_key=raw_key,
        current_version=1,
        max_version=1,
        row_count=int(len(df)),
        column_count=int(len(df.columns)),
        status="ready",
        quality_score=qscore,
        quality_status=qstatus,
        is_demo=is_demo,
        metadata_json=meta,
        profile_json=profile,
        profile_updated_at=datetime.now(timezone.utc),
    )
    db.add(dataset)
    db.flush()

    db.add(
        DatasetVersion(
            dataset_id=dataset.id,
            version_number=1,
            storage_key=parquet_key,
            row_count=int(len(df)),
            column_count=int(len(df.columns)),
            schema_json=schema_snapshot(df),
            summary="Initial import",
            created_by=user.id,
        )
    )
    _sync_dataset_columns(db, dataset, profile)
    log_audit(db, user.id, "dataset.upload", "dataset", dataset.id, {"name": dataset.name, "rows": dataset.row_count})
    notify(
        db,
        user.id,
        f"Dataset imported: {dataset.name}",
        f"{dataset.row_count:,} rows × {dataset.column_count} cols profiled. Quality score: {qscore}/100.",
        level="success" if qscore >= 70 else "warning",
        link=f"/data-sources/{dataset.id}",
    )
    db.commit()
    db.refresh(dataset)
    return dataset


@router.post("/upload", status_code=201)
def upload_dataset(
    file: UploadFile = File(...),
    name: Optional[str] = Form(default=None),
    description: str = Form(default=""),
    project_name: str = Form(default="General"),
    sheet_name: Optional[str] = Form(default=None),
    delimiter: Optional[str] = Form(default=None),
    encoding: Optional[str] = Form(default=None),
    has_header: bool = Form(default=True),
    type_overrides: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    tmp_path, size_bytes, head = _save_upload_to_temp(file)
    try:
        fmt = validate_file_signature(file.filename or "", head)
        overrides = json.loads(type_overrides) if type_overrides else None
        df, meta = load_dataframe_from_file(
            tmp_path,
            file_format=fmt,
            sheet_name=sheet_name or None,
            delimiter=delimiter or None,
            encoding=encoding or None,
            has_header=has_header,
            type_overrides=overrides,
        )
        storage = get_storage()
        with open(tmp_path, "rb") as fh:
            raw_key, _ = storage.save_stream("raw", fmt, fh)
        dataset = _persist_new_dataset(
            db,
            user,
            name=name or Path(file.filename or "dataset").stem,
            description=description,
            project_name=project_name,
            source_filename=file.filename or "upload",
            file_format=fmt,
            file_size_bytes=size_bytes,
            raw_key=raw_key,
            df=df,
            meta=meta,
        )
        return _dataset_dto(dataset)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to parse file: {exc}")
    finally:
        tmp_path.unlink(missing_ok=True)


@router.post("/upload-multi-merge", status_code=201)
def upload_multi_merge(
    files: list[UploadFile] = File(...),
    name: str = Form(default="Merged Dataset"),
    project_name: str = Form(default="General"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required")
    dfs = []
    names = []
    total_size = 0
    raw_keys = []
    storage = get_storage()
    for uf in files:
        tmp_path, sz, head = _save_upload_to_temp(uf)
        try:
            fmt = validate_file_signature(uf.filename or "", head)
            df, _ = load_dataframe_from_file(tmp_path, fmt)
            dfs.append(df)
            names.append(uf.filename or "file")
            total_size += sz
            with open(tmp_path, "rb") as fh:
                rk, _ = storage.save_stream("raw", fmt, fh)
                raw_keys.append(rk)
        finally:
            tmp_path.unlink(missing_ok=True)
    combined, merge_meta = merge_dataframes_flexible(dfs, names)
    dataset = _persist_new_dataset(
        db,
        user,
        name=name,
        description=f"Combined from {len(files)} files: {', '.join(names[:5])}",
        project_name=project_name,
        source_filename=names[0],
        file_format="csv",
        file_size_bytes=total_size,
        raw_key=raw_keys[0],
        df=combined,
        meta=merge_meta,
    )
    return _dataset_dto(dataset)


@router.get("/{dataset_id}")
def get_dataset(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id)
    dto = _dataset_dto(d)
    dto["columns"] = [
        {
            "id": c.id,
            "name": c.name,
            "position": c.position,
            "inferred_type": c.inferred_type,
            "description": c.description,
            "is_pii": c.is_pii,
            "pii_type": c.pii_type,
            "classification": c.classification,
            "null_pct": c.null_pct,
            "distinct_count": c.distinct_count,
        }
        for c in d.columns
    ]
    return dto


class UpdateDatasetRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    project_name: Optional[str] = None
    tags: Optional[list[str]] = None
    classification: Optional[str] = None


@router.patch("/{dataset_id}")
def update_dataset(
    dataset_id: str,
    payload: UpdateDatasetRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    d = get_authorized_dataset(db, user, dataset_id, require_edit=True)
    if payload.name is not None and payload.name.strip():
        d.name = payload.name.strip()
    if payload.description is not None:
        d.description = payload.description
    if payload.project_name is not None:
        d.project_name = payload.project_name.strip() or "General"
    if payload.tags is not None:
        d.tags_json = payload.tags
    if payload.classification is not None:
        d.classification = payload.classification
    log_audit(db, user.id, "dataset.update", "dataset", d.id, payload.model_dump(exclude_none=True))
    db.commit()
    db.refresh(d)
    return _dataset_dto(d)


@router.delete("/{dataset_id}")
def delete_dataset(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id, require_edit=True)
    storage = get_storage()
    storage.delete(d.raw_storage_key)
    for v in d.versions:
        storage.delete(v.storage_key)
    name = d.name
    db.delete(d)
    log_audit(db, user.id, "dataset.delete", "dataset", dataset_id, {"name": name})
    db.commit()
    return {"status": "deleted", "id": dataset_id}


@router.get("/{dataset_id}/rows")
def get_dataset_rows(
    dataset_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    sort_by: Optional[str] = Query(default=None),
    sort_dir: str = Query(default="asc"),
    search: Optional[str] = Query(default=None),
    search_column: Optional[str] = Query(default=None),
    version: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    d = get_authorized_dataset(db, user, dataset_id)
    path, ver = get_current_parquet_path(db, d, version)
    df = read_parquet(path)
    unfiltered_total = int(len(df))
    if search and search.strip():
        s = search.strip().lower()
        if search_column and search_column in df.columns:
            mask = df[search_column].astype(str).str.lower().str.contains(s, na=False, regex=False)
        else:
            mask = df.astype(str).apply(lambda col: col.str.lower().str.contains(s, na=False, regex=False)).any(axis=1)
        df = df.loc[mask]
    total_filtered = int(len(df))
    if sort_by and sort_by in df.columns:
        df = df.sort_values(by=sort_by, ascending=(sort_dir != "desc"), na_position="last")
    start = (page - 1) * page_size
    page_df = df.iloc[start : start + page_size]
    return {
        "dataset_id": d.id,
        "version": ver.version_number,
        "columns": [str(c) for c in df.columns],
        "rows": df_to_records(page_df),
        "total_rows": total_filtered,
        "unfiltered_total": unfiltered_total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total_filtered + page_size - 1) // page_size),
    }


@router.get("/{dataset_id}/versions")
def list_versions(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id)
    return {
        "current_version": d.current_version,
        "versions": [
            {
                "version_number": v.version_number,
                "row_count": v.row_count,
                "column_count": v.column_count,
                "schema": v.schema_json,
                "summary": v.summary,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
            for v in d.versions
        ],
    }


@router.get("/{dataset_id}/versions/diff")
def diff_versions(
    dataset_id: str,
    from_v: int = Query(...),
    to_v: int = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    d = get_authorized_dataset(db, user, dataset_id)
    v1 = db.query(DatasetVersion).filter(DatasetVersion.dataset_id == d.id, DatasetVersion.version_number == from_v).first()
    v2 = db.query(DatasetVersion).filter(DatasetVersion.dataset_id == d.id, DatasetVersion.version_number == to_v).first()
    if not v1 or not v2:
        raise HTTPException(status_code=404, detail="One or both versions not found")
    drift = detect_schema_drift(v1.schema_json or [], v2.schema_json or [])
    return {
        "from_version": from_v,
        "to_version": to_v,
        "row_delta": v2.row_count - v1.row_count,
        "column_delta": v2.column_count - v1.column_count,
        "schema_changes": drift,
    }


@router.post("/{dataset_id}/versions/{version_number}/restore")
def restore_version(
    dataset_id: str,
    version_number: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    d = get_authorized_dataset(db, user, dataset_id, require_edit=True)
    path, ver = get_current_parquet_path(db, d, version_number)
    df = read_parquet(path)
    profile = profile_dataset(df)
    d.current_version = ver.version_number
    d.row_count = ver.row_count
    d.column_count = ver.column_count
    d.profile_json = profile
    d.quality_score = profile["overall_quality_score"]
    d.profile_updated_at = datetime.now(timezone.utc)
    _sync_dataset_columns(db, d, profile)
    log_audit(db, user.id, "dataset.restore_version", "dataset", d.id, {"version": version_number})
    db.commit()
    return _dataset_dto(d)


@router.get("/{dataset_id}/download")
def download_dataset(
    dataset_id: str,
    file_format: str = Query(default="csv"),
    kind: str = Query(default="processed"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    d = get_authorized_dataset(db, user, dataset_id)
    storage = get_storage()
    if kind == "raw":
        raw_path = storage.resolve_path(d.raw_storage_key)
        if not raw_path.exists():
            raise HTTPException(status_code=404, detail="Original raw file not found")
        return FileResponse(path=str(raw_path), filename=d.source_filename)

    parquet_path, _ = get_current_parquet_path(db, d)
    fmt = file_format.lower()
    base_name = strip_known_extensions(d.name)
    if fmt == "parquet":
        return FileResponse(path=str(parquet_path), filename=f"{base_name}_v{d.current_version}.parquet")
    df = read_parquet(parquet_path)
    export_key = f"exports/{d.id}_{uuid.uuid4().hex[:8]}.{fmt}"
    export_path = storage.resolve_path(export_key)
    export_dataframe(df, export_path, fmt)
    return FileResponse(path=str(export_path), filename=f"{base_name}_v{d.current_version}.{fmt}")


def record_new_version(
    db: Session,
    dataset: Dataset,
    df,
    user: User,
    summary: str,
    op_meta: Optional[dict] = None,
) -> DatasetVersion:
    """Persist a new Parquet version, update metadata/profile, and check schema drift."""
    prev_ver = (
        db.query(DatasetVersion)
        .filter(
            DatasetVersion.dataset_id == dataset.id,
            DatasetVersion.version_number == dataset.current_version,
        )
        .first()
    )
    new_v_num = dataset.max_version + 1
    storage = get_storage()
    new_key = f"processed/{dataset.id}/v{new_v_num}.parquet"
    write_parquet(df, storage.resolve_path(new_key))

    new_schema = schema_snapshot(df)
    profile = profile_dataset(df)
    qscore = profile["overall_quality_score"]
    qstatus = "healthy" if qscore >= 85 else ("warning" if qscore >= 65 else "critical")

    ver = DatasetVersion(
        dataset_id=dataset.id,
        version_number=new_v_num,
        storage_key=new_key,
        row_count=int(len(df)),
        column_count=int(len(df.columns)),
        schema_json=new_schema,
        summary=summary,
        operation_json=op_meta,
        created_by=user.id,
    )
    db.add(ver)

    if prev_ver:
        drift = detect_schema_drift(prev_ver.schema_json or [], new_schema)
        if drift["has_drift"]:
            db.add(
                SchemaDriftEvent(
                    dataset_id=dataset.id,
                    from_version=prev_ver.version_number,
                    to_version=new_v_num,
                    severity=drift["severity"],
                    changes_json=drift,
                )
            )

    dataset.current_version = new_v_num
    dataset.max_version = new_v_num
    dataset.row_count = int(len(df))
    dataset.column_count = int(len(df.columns))
    dataset.profile_json = profile
    dataset.quality_score = qscore
    dataset.quality_status = qstatus
    dataset.profile_updated_at = datetime.now(timezone.utc)
    _sync_dataset_columns(db, dataset, profile)
    db.flush()
    return ver
