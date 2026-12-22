"""Visualization recommendation & ECharts server-side data aggregation routes."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.helpers import get_authorized_dataset, get_current_parquet_path
from app.core.security import get_current_user
from app.engine.recommender import query_chart_data, recommend_charts
from app.engine.utils import read_parquet
from app.models.entities import User

router = APIRouter(prefix="/charts", tags=["charts"])


class ChartQueryRequest(BaseModel):
    chart_type: str = "bar"
    x_column: Optional[str] = None
    y_column: Optional[str] = None
    series_column: Optional[str] = None
    aggregation: str = "sum"
    sort_order: str = "desc"
    limit: int = 30
    filters: list[dict[str, Any]] = []


@router.get("/{dataset_id}/recommend")
def get_recommendations(dataset_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = get_authorized_dataset(db, user, dataset_id)
    path, _ = get_current_parquet_path(db, d)
    df = read_parquet(path)
    return {"dataset_id": d.id, "recommendations": recommend_charts(df)}


@router.post("/{dataset_id}/query")
def run_chart_query(
    dataset_id: str,
    payload: ChartQueryRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    d = get_authorized_dataset(db, user, dataset_id)
    path, _ = get_current_parquet_path(db, d)
    df = read_parquet(path)
    try:
        return query_chart_data(
            df,
            chart_type=payload.chart_type,
            x_column=payload.x_column,
            y_column=payload.y_column,
            series_column=payload.series_column,
            aggregation=payload.aggregation,
            sort_order=payload.sort_order,
            limit=max(1, min(payload.limit, 200)),
            filters=payload.filters,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
