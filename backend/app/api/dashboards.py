"""Interactive multi-page dashboard builder, layout persistence, and cross-filtered queries."""
from __future__ import annotations

import re
from typing import Any, Optional

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.helpers import get_authorized_dataset, get_current_parquet_path
from app.core.security import get_current_user
from app.engine.recommender import apply_filters, query_chart_data
from app.engine.utils import df_to_records, logical_dtype, read_parquet
from app.models.entities import Dashboard, DashboardPage, DashboardShare, DashboardWidget, User

router = APIRouter(prefix="/dashboards", tags=["dashboards"])


class DashboardCreate(BaseModel):
    name: str
    description: str = ""
    theme: str = "slate"


class PageCreate(BaseModel):
    name: str = "New Page"


class WidgetPayload(BaseModel):
    dataset_id: Optional[str] = None
    widget_type: str = "chart"  # chart | kpi | text | table
    title: str = "Untitled Visual"
    chart_type: Optional[str] = "bar"
    config_json: dict[str, Any] = {}
    layout_json: dict[str, Any] = {"x": 0, "y": 0, "w": 6, "h": 4}
    filters_json: list[dict[str, Any]] = []


class DashboardQueryRequest(BaseModel):
    page_id: Optional[str] = None
    global_filters: list[dict[str, Any]] = []


class AutoGenerateRequest(BaseModel):
    dataset_id: str
    page_id: Optional[str] = None
    mode: str = "replace"  # replace | new_page


_ID_NAME_RE = re.compile(r"(^id$|_id$|id$|^uuid|^guid|record_?id|row_?num|^index$|^key$)", re.IGNORECASE)
_DATE_NAME_RE = re.compile(r"(date|time|month|year|day|created|updated|timestamp)", re.IGNORECASE)
_AVG_NAME_RE = re.compile(r"(rate|ratio|pct|percent|avg|mean|score|rating|price|age|days|duration|temp|index)", re.IGNORECASE)


def _is_id_column(col_name: str, series: pd.Series, total_rows: int) -> bool:
    if total_rows == 0:
        return False
    nunique = int(series.nunique(dropna=True))
    ratio = nunique / max(total_rows, 1)
    if _ID_NAME_RE.search(col_name) and (ratio >= 0.5 or nunique >= 20):
        return True
    if nunique >= 25 and ratio >= 0.95 and not pd.api.types.is_float_dtype(series):
        return True
    return False


def _build_auto_widgets(
    df: pd.DataFrame,
    dataset_id: str,
    page_id: str,
    variant: int = 0,
    used_numeric: Optional[set[str]] = None,
    used_cats: Optional[set[str]] = None,
) -> tuple[list[DashboardWidget], dict[str, Any]]:
    total_rows = len(df)
    cols = [str(c) for c in df.columns]
    numeric_cols: list[str] = []
    date_cols: list[str] = []
    cat_cols: list[tuple[str, int]] = []

    for c in cols:
        s = df[c]
        lt = logical_dtype(s)
        nunique = int(s.nunique(dropna=True))
        if nunique <= 0:
            continue
        if lt == "datetime":
            date_cols.append(c)
            continue
        if lt in ("string", "category") and _DATE_NAME_RE.search(c):
            sample = s.dropna().head(200)
            if len(sample) > 0 and pd.to_datetime(sample, errors="coerce").notna().mean() >= 0.75:
                date_cols.append(c)
                continue
        if _is_id_column(c, s, total_rows):
            continue
        if lt in ("integer", "float") and nunique > 1:
            numeric_cols.append(c)
        elif lt in ("string", "category", "boolean") and 2 <= nunique <= 30:
            cat_cols.append((c, nunique))

    cat_cols.sort(key=lambda item: item[1])

    # Prioritize unused numeric & categorical columns so additional pages explore fresh angles
    used_num_set = used_numeric or set()
    used_cat_set = used_cats or set()
    fresh_nums = [c for c in numeric_cols if c not in used_num_set]
    ordered_nums = fresh_nums + [c for c in numeric_cols if c in used_num_set]
    if variant > 0 and len(ordered_nums) > 1 and not fresh_nums:
        shift = variant % len(ordered_nums)
        ordered_nums = ordered_nums[shift:] + ordered_nums[:shift]

    fresh_cats = [item for item in cat_cols if item[0] not in used_cat_set]
    ordered_cats = fresh_cats + [item for item in cat_cols if item[0] in used_cat_set]
    if variant > 0 and len(ordered_cats) > 1 and not fresh_cats:
        shift = variant % len(ordered_cats)
        ordered_cats = ordered_cats[shift:] + ordered_cats[:shift]

    primary_num = ordered_nums[0] if ordered_nums else None
    secondary_num = ordered_nums[1] if len(ordered_nums) > 1 else None
    primary_date = date_cols[variant % len(date_cols)] if date_cols else None

    bar_cat = next((c for c, n in ordered_cats if 3 <= n <= 20), ordered_cats[0][0] if ordered_cats else None)
    donut_cat = next((c for c, n in ordered_cats if c != bar_cat and n <= 8), None)
    if not donut_cat and bar_cat:
        bar_n = dict(cat_cols).get(bar_cat, 99)
        if bar_n <= 8:
            donut_cat = bar_cat if not any(c != bar_cat for c, n in cat_cols if n <= 8) else None

    mode_idx = variant % 3
    page_theme = (
        "Executive Overview" if mode_idx == 0
        else "Distribution & Concentration" if mode_idx == 1
        else "Correlations & Deep Dive"
    )

    # Top KPI row — vary aggregations/metrics on subsequent pages so KPIs aren't identical
    kpi_specs: list[dict[str, Any]] = []
    if mode_idx == 0:
        kpi_specs.append({"title": "Total Rows", "chart_type": "kpi", "config": {"aggregation": "count"}})
        for nc in (primary_num, secondary_num):
            if nc:
                agg = "mean" if _AVG_NAME_RE.search(nc) else "sum"
                prefix = "Avg" if agg == "mean" else "Total"
                kpi_specs.append({"title": f"{prefix} {nc}", "chart_type": "kpi", "config": {"y_column": nc, "aggregation": agg}})
        kpi_specs.append({"title": "Data Completeness", "chart_type": "kpi", "config": {"aggregation": "completeness"}})
    elif mode_idx == 1:
        if primary_num:
            kpi_specs.append({"title": f"Avg {primary_num}", "chart_type": "kpi", "config": {"y_column": primary_num, "aggregation": "mean"}})
            kpi_specs.append({"title": f"Median {primary_num}", "chart_type": "kpi", "config": {"y_column": primary_num, "aggregation": "median"}})
            kpi_specs.append({"title": f"Max {primary_num}", "chart_type": "kpi", "config": {"y_column": primary_num, "aggregation": "max"}})
        if bar_cat:
            kpi_specs.append({"title": f"Unique {bar_cat}", "chart_type": "kpi", "config": {"y_column": bar_cat, "aggregation": "nunique"}})
        if len(kpi_specs) < 2:
            kpi_specs.append({"title": "Data Completeness", "chart_type": "kpi", "config": {"aggregation": "completeness"}})
    else:
        if primary_num:
            kpi_specs.append({"title": f"Min {primary_num}", "chart_type": "kpi", "config": {"y_column": primary_num, "aggregation": "min"}})
            kpi_specs.append({"title": f"Max {primary_num}", "chart_type": "kpi", "config": {"y_column": primary_num, "aggregation": "max"}})
        if secondary_num:
            kpi_specs.append({"title": f"Avg {secondary_num}", "chart_type": "kpi", "config": {"y_column": secondary_num, "aggregation": "mean"}})
        if donut_cat or bar_cat:
            tc = donut_cat or bar_cat
            kpi_specs.append({"title": f"Distinct {tc}", "chart_type": "kpi", "config": {"y_column": tc, "aggregation": "nunique"}})
        if len(kpi_specs) < 2:
            kpi_specs.append({"title": "Total Rows", "chart_type": "kpi", "config": {"aggregation": "count"}})

    widgets: list[DashboardWidget] = []
    kpi_w = 12 // len(kpi_specs)
    for idx, ks in enumerate(kpi_specs):
        x = idx * kpi_w
        w = (12 - x) if idx == len(kpi_specs) - 1 else kpi_w
        widgets.append(
            DashboardWidget(
                page_id=page_id,
                dataset_id=dataset_id,
                widget_type="kpi",
                title=ks["title"],
                chart_type="kpi",
                config_json=ks["config"],
                layout_json={"x": x, "y": 0, "w": w, "h": 2},
            )
        )

    # Rotate table columns slice across pages so sample previews show more columns
    col_start = (mode_idx * 4) % max(len(cols), 1)
    table_cols = (cols[col_start:] + cols[:col_start])[:6]

    if mode_idx == 0:
        # Variant 0: Executive Overview — Bar + Area/Histogram + Donut + Table
        if bar_cat:
            bar_agg = "mean" if (primary_num and _AVG_NAME_RE.search(primary_num)) else ("sum" if primary_num else "count")
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="chart",
                    title=f"Top 10 {bar_cat} by {primary_num if primary_num else 'Count'}",
                    chart_type="bar",
                    config_json={"x_column": bar_cat, "y_column": primary_num, "aggregation": bar_agg, "limit": 10},
                    layout_json={"x": 0, "y": 2, "w": 6, "h": 4},
                )
            )
        elif primary_num:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="chart",
                    title=f"Distribution of {primary_num}",
                    chart_type="histogram",
                    config_json={"x_column": primary_num, "y_column": primary_num, "aggregation": "count"},
                    layout_json={"x": 0, "y": 2, "w": 6, "h": 4},
                )
            )
        if primary_date:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="chart",
                    title=f"{primary_num if primary_num else 'Records'} over {primary_date}",
                    chart_type="area",
                    config_json={"x_column": primary_date, "y_column": primary_num, "aggregation": "sum" if primary_num else "count", "limit": 36},
                    layout_json={"x": 6 if (bar_cat or primary_num) else 0, "y": 2, "w": 6 if (bar_cat or primary_num) else 12, "h": 4},
                )
            )
        elif primary_num:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="chart",
                    title=f"Distribution of {primary_num}",
                    chart_type="histogram",
                    config_json={"x_column": primary_num, "y_column": primary_num, "aggregation": "count"},
                    layout_json={"x": 6 if bar_cat else 0, "y": 2, "w": 6 if bar_cat else 12, "h": 4},
                )
            )
        if donut_cat:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="chart",
                    title=f"Breakdown by {donut_cat}",
                    chart_type="donut",
                    config_json={"x_column": donut_cat, "y_column": primary_num, "aggregation": "sum" if primary_num else "count", "limit": 8},
                    layout_json={"x": 0, "y": 6, "w": 5, "h": 4},
                )
            )
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="table",
                    title="Data Sample Preview",
                    chart_type="table",
                    config_json={"columns": table_cols},
                    layout_json={"x": 5, "y": 6, "w": 7, "h": 4},
                )
            )
        else:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="table",
                    title="Data Sample Preview",
                    chart_type="table",
                    config_json={"columns": table_cols},
                    layout_json={"x": 0, "y": 6, "w": 12, "h": 4},
                )
            )

    elif mode_idx == 1:
        # Variant 1: Distribution & Concentration — Pareto + Boxplot/Scatter + Horizontal Bar + Table
        if bar_cat:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="chart",
                    title=f"Pareto: {primary_num if primary_num else 'Records'} by {bar_cat}",
                    chart_type="pareto",
                    config_json={"x_column": bar_cat, "y_column": primary_num, "aggregation": "sum" if primary_num else "count", "limit": 12},
                    layout_json={"x": 0, "y": 2, "w": 6, "h": 4},
                )
            )
        if primary_num and secondary_num:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="chart",
                    title=f"{primary_num} vs {secondary_num}",
                    chart_type="scatter",
                    config_json={"x_column": primary_num, "y_column": secondary_num, "aggregation": "none"},
                    layout_json={"x": 6 if bar_cat else 0, "y": 2, "w": 6 if bar_cat else 12, "h": 4},
                )
            )
        elif bar_cat and primary_num:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="chart",
                    title=f"Spread of {primary_num} by {bar_cat}",
                    chart_type="boxplot",
                    config_json={"x_column": bar_cat, "y_column": primary_num, "aggregation": "none", "limit": 8},
                    layout_json={"x": 6, "y": 2, "w": 6, "h": 4},
                )
            )
        elif primary_num:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="chart",
                    title=f"Distribution of {primary_num}",
                    chart_type="histogram",
                    config_json={"x_column": primary_num, "y_column": primary_num, "aggregation": "count"},
                    layout_json={"x": 0, "y": 2, "w": 12, "h": 4},
                )
            )
        if donut_cat or bar_cat:
            hb_cat = donut_cat or bar_cat
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="chart",
                    title=f"Average {primary_num if primary_num else 'Count'} by {hb_cat}",
                    chart_type="horizontal_bar",
                    config_json={"x_column": hb_cat, "y_column": primary_num, "aggregation": "mean" if primary_num else "count", "limit": 10},
                    layout_json={"x": 0, "y": 6, "w": 5, "h": 4},
                )
            )
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="table",
                    title="Additional Columns Preview",
                    chart_type="table",
                    config_json={"columns": table_cols},
                    layout_json={"x": 5, "y": 6, "w": 7, "h": 4},
                )
            )
        else:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="table",
                    title="Additional Columns Preview",
                    chart_type="table",
                    config_json={"columns": table_cols},
                    layout_json={"x": 0, "y": 6, "w": 12, "h": 4},
                )
            )

    else:
        # Variant 2: Correlations & Deep Dive — Heatmap + Treemap + Stacked/Line + Table
        if len(numeric_cols) >= 2:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="chart",
                    title="Numeric Correlation Matrix",
                    chart_type="heatmap",
                    config_json={"x_column": numeric_cols[0], "y_column": numeric_cols[1], "aggregation": "corr"},
                    layout_json={"x": 0, "y": 2, "w": 6, "h": 4},
                )
            )
        if bar_cat:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="chart",
                    title=f"Treemap: {bar_cat}",
                    chart_type="treemap",
                    config_json={"x_column": bar_cat, "y_column": primary_num, "aggregation": "sum" if primary_num else "count", "limit": 12},
                    layout_json={"x": 6 if len(numeric_cols) >= 2 else 0, "y": 2, "w": 6 if len(numeric_cols) >= 2 else 12, "h": 4},
                )
            )
        if bar_cat and donut_cat:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="chart",
                    title=f"{bar_cat} split by {donut_cat}",
                    chart_type="stacked_bar",
                    config_json={"x_column": bar_cat, "y_column": primary_num, "series_column": donut_cat, "aggregation": "sum" if primary_num else "count", "limit": 10},
                    layout_json={"x": 0, "y": 6, "w": 6, "h": 4},
                )
            )
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="table",
                    title="Deep-Dive Sample Table",
                    chart_type="table",
                    config_json={"columns": table_cols},
                    layout_json={"x": 6, "y": 6, "w": 6, "h": 4},
                )
            )
        else:
            widgets.append(
                DashboardWidget(
                    page_id=page_id, dataset_id=dataset_id, widget_type="table",
                    title="Deep-Dive Sample Table",
                    chart_type="table",
                    config_json={"columns": table_cols},
                    layout_json={"x": 0, "y": 6, "w": 12, "h": 4},
                )
            )

    summary = {
        "widgets_created": len(widgets),
        "kpis": len(kpi_specs),
        "theme": page_theme,
        "variant": variant,
        "primary_numeric": primary_num,
        "secondary_numeric": secondary_num,
        "bar_category": bar_cat,
        "donut_category": donut_cat,
        "date_column": primary_date,
    }
    return widgets, summary


def _widget_dto(w: DashboardWidget) -> dict:
    return {
        "id": w.id,
        "page_id": w.page_id,
        "dataset_id": w.dataset_id,
        "widget_type": w.widget_type,
        "title": w.title,
        "chart_type": w.chart_type,
        "config_json": w.config_json or {},
        "layout_json": w.layout_json or {"x": 0, "y": 0, "w": 6, "h": 4},
        "filters_json": w.filters_json or [],
    }


def _dashboard_dto(d: Dashboard, include_pages: bool = True) -> dict:
    out = {
        "id": d.id,
        "name": d.name,
        "description": d.description,
        "theme": d.theme,
        "global_filters": d.global_filters_json or [],
        "is_public": d.is_public,
        "page_count": len(d.pages),
        "updated_at": d.updated_at.isoformat() if d.updated_at else None,
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }
    if include_pages:
        out["pages"] = [
            {
                "id": p.id,
                "name": p.name,
                "page_order": p.page_order,
                "layout_config": p.layout_config_json or {},
                "widgets": [_widget_dto(w) for w in p.widgets],
            }
            for p in d.pages
        ]
    return out


def _get_auth_dashboard(db: Session, user: User, dashboard_id: str, require_edit: bool = False) -> Dashboard:
    d = db.query(Dashboard).filter(Dashboard.id == dashboard_id).first()
    if not d:
        raise HTTPException(status_code=404, detail="Dashboard not found")
    if d.owner_id == user.id or user.role == "admin":
        return d
    share = db.query(DashboardShare).filter(
        DashboardShare.dashboard_id == d.id,
        DashboardShare.user_id == user.id,
    ).first()
    if share and (not require_edit or share.access_level == "edit"):
        return d
    if d.is_public and not require_edit:
        return d
    raise HTTPException(status_code=403, detail="Access denied to dashboard")


@router.get("")
def list_dashboards(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(Dashboard).filter(Dashboard.owner_id == user.id).order_by(Dashboard.updated_at.desc()).all()
    return {"dashboards": [_dashboard_dto(d, include_pages=False) for d in rows]}


@router.post("", status_code=201)
def create_dashboard(payload: DashboardCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = Dashboard(owner_id=user.id, name=payload.name.strip(), description=payload.description, theme=payload.theme)
    db.add(d)
    db.flush()
    db.add(DashboardPage(dashboard_id=d.id, name="Overview", page_order=0))
    db.commit()
    db.refresh(d)
    return _dashboard_dto(d)


@router.get("/{dashboard_id}")
def get_dashboard(dashboard_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _dashboard_dto(_get_auth_dashboard(db, user, dashboard_id))


@router.patch("/{dashboard_id}")
def update_dashboard(
    dashboard_id: str,
    payload: DashboardCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    d = _get_auth_dashboard(db, user, dashboard_id, require_edit=True)
    d.name = payload.name.strip()
    d.description = payload.description
    d.theme = payload.theme
    db.commit()
    db.refresh(d)
    return _dashboard_dto(d)


@router.delete("/{dashboard_id}")
def delete_dashboard(dashboard_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = _get_auth_dashboard(db, user, dashboard_id, require_edit=True)
    db.delete(d)
    db.commit()
    return {"status": "deleted"}


@router.post("/{dashboard_id}/pages", status_code=201)
def add_page(dashboard_id: str, payload: PageCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    d = _get_auth_dashboard(db, user, dashboard_id, require_edit=True)
    order = len(d.pages)
    p = DashboardPage(dashboard_id=d.id, name=payload.name.strip() or f"Page {order + 1}", page_order=order)
    db.add(p)
    db.commit()
    db.refresh(p)
    return {"id": p.id, "name": p.name, "page_order": p.page_order, "widgets": []}


@router.post("/pages/{page_id}/duplicate", status_code=201)
def duplicate_page(page_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    p = db.query(DashboardPage).filter(DashboardPage.id == page_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Page not found")
    d = _get_auth_dashboard(db, user, p.dashboard_id, require_edit=True)
    new_p = DashboardPage(dashboard_id=d.id, name=f"{p.name} (Copy)", page_order=len(d.pages), layout_config_json=p.layout_config_json)
    db.add(new_p)
    db.flush()
    for w in p.widgets:
        db.add(
            DashboardWidget(
                page_id=new_p.id,
                dataset_id=w.dataset_id,
                widget_type=w.widget_type,
                title=w.title,
                chart_type=w.chart_type,
                config_json=w.config_json,
                layout_json=w.layout_json,
                filters_json=w.filters_json,
            )
        )
    db.commit()
    db.refresh(new_p)
    return {"id": new_p.id, "name": new_p.name, "page_order": new_p.page_order, "widgets": [_widget_dto(w) for w in new_p.widgets]}


@router.delete("/pages/{page_id}")
def delete_page(page_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    p = db.query(DashboardPage).filter(DashboardPage.id == page_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Page not found")
    d = _get_auth_dashboard(db, user, p.dashboard_id, require_edit=True)
    if len(d.pages) <= 1:
        raise HTTPException(status_code=400, detail="Dashboard must have at least one page")
    db.delete(p)
    db.commit()
    return {"status": "deleted"}


@router.post("/pages/{page_id}/widgets", status_code=201)
def add_widget(page_id: str, payload: WidgetPayload, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    p = db.query(DashboardPage).filter(DashboardPage.id == page_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Page not found")
    _get_auth_dashboard(db, user, p.dashboard_id, require_edit=True)
    if payload.dataset_id:
        get_authorized_dataset(db, user, payload.dataset_id)
    w = DashboardWidget(page_id=p.id, **payload.model_dump())
    db.add(w)
    db.commit()
    db.refresh(w)
    return _widget_dto(w)


@router.patch("/widgets/{widget_id}")
def update_widget(widget_id: str, payload: dict[str, Any], db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    w = db.query(DashboardWidget).filter(DashboardWidget.id == widget_id).first()
    if not w:
        raise HTTPException(status_code=404, detail="Widget not found")
    _get_auth_dashboard(db, user, w.page.dashboard_id, require_edit=True)
    for k in ("title", "chart_type", "dataset_id", "widget_type", "config_json", "layout_json", "filters_json"):
        if k in payload:
            setattr(w, k, payload[k])
    db.commit()
    db.refresh(w)
    return _widget_dto(w)


@router.delete("/widgets/{widget_id}")
def delete_widget(widget_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    w = db.query(DashboardWidget).filter(DashboardWidget.id == widget_id).first()
    if not w:
        raise HTTPException(status_code=404, detail="Widget not found")
    _get_auth_dashboard(db, user, w.page.dashboard_id, require_edit=True)
    db.delete(w)
    db.commit()
    return {"status": "deleted"}


@router.post("/{dashboard_id}/auto-generate")
def auto_generate_dashboard(
    dashboard_id: str,
    payload: AutoGenerateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    d = _get_auth_dashboard(db, user, dashboard_id, require_edit=True)
    ds = get_authorized_dataset(db, user, payload.dataset_id)
    path, _ = get_current_parquet_path(db, ds)
    df = read_parquet(path)
    if df.empty or len(df.columns) == 0:
        raise HTTPException(status_code=400, detail="Dataset is empty; cannot auto-generate widgets.")

    if payload.mode == "new_page":
        target_page = DashboardPage(
            dashboard_id=d.id,
            name=f"Auto: {ds.name[:24]}",
            page_order=len(d.pages),
        )
        db.add(target_page)
        db.flush()
    else:
        target_page = next(
            (p for p in d.pages if p.id == payload.page_id),
            d.pages[0] if d.pages else None,
        )
        if not target_page:
            target_page = DashboardPage(dashboard_id=d.id, name="Overview", page_order=0)
            db.add(target_page)
            db.flush()
        else:
            for existing in list(target_page.widgets):
                db.delete(existing)
            db.flush()

    # Inspect widgets on OTHER pages so newly generated pages pick fresh columns & chart types
    other_pages = [p for p in d.pages if p.id != target_page.id and len(p.widgets) > 0]
    used_numeric: set[str] = set()
    used_cats: set[str] = set()
    for op in other_pages:
        for ow in op.widgets:
            if ow.dataset_id != ds.id:
                continue
            cfg = ow.config_json or {}
            if cfg.get("y_column"):
                used_numeric.add(str(cfg["y_column"]))
            if cfg.get("x_column") and ow.widget_type == "chart":
                used_cats.add(str(cfg["x_column"]))

    variant = len(other_pages)
    widgets, summary = _build_auto_widgets(
        df,
        ds.id,
        target_page.id,
        variant=variant,
        used_numeric=used_numeric,
        used_cats=used_cats,
    )
    db.add_all(widgets)
    db.commit()
    db.refresh(d)
    return {
        "dashboard": _dashboard_dto(d),
        "page_id": target_page.id,
        "summary": summary,
    }


@router.post("/{dashboard_id}/query-data")
def query_dashboard_data(
    dashboard_id: str,
    payload: DashboardQueryRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Evaluate every widget on the active dashboard page against real data + global filters."""
    d = _get_auth_dashboard(db, user, dashboard_id)
    target_page = next(
        (p for p in d.pages if p.id == payload.page_id),
        d.pages[0] if d.pages else None,
    )
    if not target_page:
        return {"widgets": {}}

    df_cache: dict[str, Any] = {}
    results: dict[str, Any] = {}
    for w in target_page.widgets:
        if w.widget_type == "text" or not w.dataset_id:
            results[w.id] = {"widget_type": w.widget_type, "content": (w.config_json or {}).get("text", "")}
            continue
        try:
            if w.dataset_id not in df_cache:
                ds = get_authorized_dataset(db, user, w.dataset_id)
                path, _ = get_current_parquet_path(db, ds)
                df_cache[w.dataset_id] = read_parquet(path)
            df = df_cache[w.dataset_id]
            combined_filters = list(payload.global_filters or []) + list(w.filters_json or [])
            cfg = w.config_json or {}
            if w.widget_type == "table":
                filtered = apply_filters(df, combined_filters)
                cols = cfg.get("columns") or [str(c) for c in filtered.columns[:8]]
                cols = [c for c in cols if c in filtered.columns]
                results[w.id] = {
                    "widget_type": "table",
                    "columns": cols,
                    "rows": df_to_records(filtered[cols].head(50)),
                    "total_rows": int(len(filtered)),
                }
            else:
                results[w.id] = query_chart_data(
                    df,
                    chart_type=w.chart_type or ("kpi" if w.widget_type == "kpi" else "bar"),
                    x_column=cfg.get("x_column"),
                    y_column=cfg.get("y_column"),
                    series_column=cfg.get("series_column"),
                    aggregation=cfg.get("aggregation", "sum"),
                    sort_order=cfg.get("sort_order", "desc"),
                    limit=int(cfg.get("limit", 25)),
                    filters=combined_filters,
                )
        except Exception as exc:
            results[w.id] = {"error": str(exc)}
    return {"page_id": target_page.id, "widgets": results}
