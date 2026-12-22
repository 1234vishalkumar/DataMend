"""Exploratory data analysis & statistical computation routes."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.helpers import get_authorized_dataset, get_current_parquet_path
from app.core.security import get_current_user
from app.engine.stats import (
    cohort_analysis,
    correlation_analysis,
    descriptive_statistics,
    distribution_analysis,
    hypothesis_test,
    linear_regression_analysis,
    pareto_abc_analysis,
    trend_analysis,
)
from app.engine.utils import read_parquet
from app.models.entities import User

router = APIRouter(prefix="/analysis", tags=["analysis"])


class ColumnsRequest(BaseModel):
    columns: Optional[list[str]] = None


class CorrRequest(BaseModel):
    columns: Optional[list[str]] = None
    method: str = "pearson"


class HypothesisRequest(BaseModel):
    test_type: str  # one_sample_t | two_sample_t | chi_square | anova
    column_a: str
    column_b: Optional[str] = None
    mu: float = 0.0


class RegressionRequest(BaseModel):
    x_column: str
    y_column: str


class TrendRequest(BaseModel):
    date_column: str
    value_column: str
    frequency: str = "month"
    aggregation: str = "sum"


class ParetoRequest(BaseModel):
    category_column: str
    value_column: str


class DistributionRequest(BaseModel):
    column: str
    bins: int = 20


class CohortRequest(BaseModel):
    entity_column: str
    date_column: str


def _load_df(db: Session, user: User, dataset_id: str):
    d = get_authorized_dataset(db, user, dataset_id)
    path, _ = get_current_parquet_path(db, d)
    return read_parquet(path)


@router.post("/{dataset_id}/descriptive")
def run_descriptive(dataset_id: str, payload: ColumnsRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return descriptive_statistics(_load_df(db, user, dataset_id), payload.columns)


@router.post("/{dataset_id}/correlation")
def run_correlation(dataset_id: str, payload: CorrRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return correlation_analysis(_load_df(db, user, dataset_id), payload.columns, payload.method)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{dataset_id}/hypothesis")
def run_hypothesis(dataset_id: str, payload: HypothesisRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return hypothesis_test(_load_df(db, user, dataset_id), payload.test_type, payload.column_a, payload.column_b, payload.mu)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{dataset_id}/regression")
def run_regression(dataset_id: str, payload: RegressionRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return linear_regression_analysis(_load_df(db, user, dataset_id), payload.x_column, payload.y_column)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{dataset_id}/trend")
def run_trend(dataset_id: str, payload: TrendRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return trend_analysis(_load_df(db, user, dataset_id), payload.date_column, payload.value_column, payload.frequency, payload.aggregation)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{dataset_id}/pareto")
def run_pareto(dataset_id: str, payload: ParetoRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return pareto_abc_analysis(_load_df(db, user, dataset_id), payload.category_column, payload.value_column)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{dataset_id}/distribution")
def run_distribution(dataset_id: str, payload: DistributionRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return distribution_analysis(_load_df(db, user, dataset_id), payload.column, payload.bins)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{dataset_id}/cohort")
def run_cohort(dataset_id: str, payload: CohortRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return cohort_analysis(_load_df(db, user, dataset_id), payload.entity_column, payload.date_column)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
