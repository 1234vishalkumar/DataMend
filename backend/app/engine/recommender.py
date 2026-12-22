"""Data-type-aware chart recommendation engine and real server-side ECharts query aggregator."""
from __future__ import annotations

from typing import Any, Optional

import numpy as np
import pandas as pd

from app.engine.utils import logical_dtype, safe_scalar


def recommend_charts(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Analyze real column types & cardinalities and propose appropriate visualizations."""
    num_cols = []
    cat_cols = []
    date_cols = []

    for col in df.columns:
        lt = logical_dtype(df[col])
        nunique = int(df[col].nunique(dropna=True))
        if lt in ("integer", "float") and nunique > 1:
            num_cols.append((col, nunique))
        elif lt == "datetime":
            date_cols.append((col, nunique))
        elif lt in ("category", "string", "boolean") and 1 < nunique <= 50:
            cat_cols.append((col, nunique))

    recs: list[dict[str, Any]] = []

    if date_cols and num_cols:
        recs.append(
            {
                "chart_type": "line",
                "title": f"{num_cols[0][0]} over {date_cols[0][0]}",
                "reason": "Time-indexed numeric column is best shown as a line chart to highlight trends.",
                "x_column": date_cols[0][0],
                "y_column": num_cols[0][0],
                "aggregation": "sum",
            }
        )
        recs.append(
            {
                "chart_type": "area",
                "title": f"Cumulative volume: {num_cols[0][0]}",
                "reason": "Area chart emphasizes magnitude over time.",
                "x_column": date_cols[0][0],
                "y_column": num_cols[0][0],
                "aggregation": "sum",
            }
        )

    if cat_cols and num_cols:
        recs.append(
            {
                "chart_type": "bar",
                "title": f"{num_cols[0][0]} by {cat_cols[0][0]}",
                "reason": "Categorical comparison with a numeric measure is clearest with a bar chart.",
                "x_column": cat_cols[0][0],
                "y_column": num_cols[0][0],
                "aggregation": "sum",
            }
        )
        if cat_cols[0][1] <= 6:
            recs.append(
                {
                    "chart_type": "donut",
                    "title": f"Share of {num_cols[0][0]} by {cat_cols[0][0]}",
                    "reason": "Low-cardinality category (≤6 groups) works cleanly for part-to-whole comparison.",
                    "x_column": cat_cols[0][0],
                    "y_column": num_cols[0][0],
                    "aggregation": "sum",
                }
            )
        recs.append(
            {
                "chart_type": "boxplot",
                "title": f"Distribution of {num_cols[0][0]} by {cat_cols[0][0]}",
                "reason": "Box plot exposes median, spread, and outliers across categories.",
                "x_column": cat_cols[0][0],
                "y_column": num_cols[0][0],
                "aggregation": "none",
            }
        )
        recs.append(
            {
                "chart_type": "pareto",
                "title": f"Pareto: {num_cols[0][0]} by {cat_cols[0][0]}",
                "reason": "Identifies vital few categories driving the majority of total value.",
                "x_column": cat_cols[0][0],
                "y_column": num_cols[0][0],
                "aggregation": "sum",
            }
        )

    if len(num_cols) >= 2:
        recs.append(
            {
                "chart_type": "scatter",
                "title": f"{num_cols[0][0]} vs {num_cols[1][0]}",
                "reason": "Two numeric columns reveal correlation and clusters in a scatter plot.",
                "x_column": num_cols[0][0],
                "y_column": num_cols[1][0],
                "aggregation": "none",
            }
        )
        recs.append(
            {
                "chart_type": "heatmap",
                "title": "Numeric correlation heatmap",
                "reason": "Shows pairwise linear relationships across all numeric variables.",
                "x_column": num_cols[0][0],
                "y_column": num_cols[1][0],
                "aggregation": "corr",
            }
        )

    if num_cols:
        recs.append(
            {
                "chart_type": "histogram",
                "title": f"Frequency distribution of {num_cols[0][0]}",
                "reason": "Reveals skewness, modality, and spread of a single numeric column.",
                "x_column": num_cols[0][0],
                "y_column": num_cols[0][0],
                "aggregation": "count",
            }
        )
        recs.append(
            {
                "chart_type": "kpi",
                "title": f"Total {num_cols[0][0]}",
                "reason": "Single headline metric card for executive dashboards.",
                "x_column": "",
                "y_column": num_cols[0][0],
                "aggregation": "sum",
            }
        )

    if cat_cols and not num_cols:
        recs.append(
            {
                "chart_type": "bar",
                "title": f"Record count by {cat_cols[0][0]}",
                "reason": "Counts are recommended when no numeric measure is present.",
                "x_column": cat_cols[0][0],
                "y_column": "",
                "aggregation": "count",
            }
        )

    return recs


def apply_filters(df: pd.DataFrame, filters: Optional[list[dict[str, Any]]]) -> pd.DataFrame:
    """Apply structured dashboard/visual filters consistently."""
    if not filters:
        return df
    out = df
    for f in filters:
        col = f.get("column")
        if not col or col not in out.columns:
            continue
        op = f.get("operator", "eq")
        val = f.get("value")
        if val is None or val == "" or (isinstance(val, list) and len(val) == 0):
            continue
        if op == "eq":
            out = out[out[col].astype(str) == str(val)]
        elif op == "in" and isinstance(val, list):
            allowed = {str(v) for v in val}
            out = out[out[col].astype(str).isin(allowed)]
        elif op == "gte":
            out = out[pd.to_numeric(out[col], errors="coerce") >= float(val)]
        elif op == "lte":
            out = out[pd.to_numeric(out[col], errors="coerce") <= float(val)]
        elif op == "date_from":
            out = out[pd.to_datetime(out[col], errors="coerce") >= pd.to_datetime(val)]
        elif op == "date_to":
            out = out[pd.to_datetime(out[col], errors="coerce") <= pd.to_datetime(val)]
        elif op == "contains":
            out = out[out[col].astype(str).str.contains(str(val), case=False, na=False)]
    return out


def query_chart_data(
    df: pd.DataFrame,
    chart_type: str,
    x_column: Optional[str] = None,
    y_column: Optional[str] = None,
    series_column: Optional[str] = None,
    aggregation: str = "sum",
    sort_order: str = "desc",
    limit: int = 30,
    filters: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Compute real aggregated series data formatted for Apache ECharts rendering."""
    filtered = apply_filters(df, filters)
    if filtered.empty:
        return {"chart_type": chart_type, "categories": [], "series": [], "total_rows": 0, "kpi_value": 0}

    agg = aggregation if aggregation in ("sum", "mean", "median", "count", "min", "max", "nunique", "completeness", "none") else "sum"

    # KPI / Gauge single metric
    if chart_type in ("kpi", "gauge", "bullet"):
        if agg == "completeness":
            total_cells = max(len(filtered) * len(filtered.columns), 1)
            non_null = int(filtered.notna().sum().sum())
            val = round((non_null / total_cells) * 100, 1)
            return {
                "chart_type": chart_type,
                "kpi_value": val,
                "unit": "%",
                "total_rows": int(len(filtered)),
                "label": "Data Completeness (%)",
            }
        if y_column and y_column in filtered.columns and agg == "nunique":
            val = float(filtered[y_column].dropna().nunique())
            return {
                "chart_type": chart_type,
                "kpi_value": int(val),
                "total_rows": int(len(filtered)),
                "label": f"NUNIQUE({y_column})",
            }
        if y_column and y_column in filtered.columns and agg == "count":
            val = float(filtered[y_column].notna().sum())
            return {
                "chart_type": chart_type,
                "kpi_value": int(val),
                "total_rows": int(len(filtered)),
                "label": f"COUNT({y_column})",
            }
        if y_column and y_column in filtered.columns and agg != "count":
            num = pd.to_numeric(filtered[y_column], errors="coerce").dropna()
            val = float(getattr(num, agg)()) if len(num) > 0 and hasattr(num, agg) else 0.0
        else:
            val = float(len(filtered))
        return {
            "chart_type": chart_type,
            "kpi_value": safe_scalar(val),
            "total_rows": int(len(filtered)),
            "label": f"{agg.upper()}({y_column})" if y_column and agg != "count" else "Row Count",
        }

    # Correlation heatmap
    if chart_type == "heatmap" and agg == "corr":
        num_df = filtered.select_dtypes(include=[np.number]).iloc[:, :10]
        if num_df.shape[1] < 2:
            return {"chart_type": chart_type, "categories": [], "series": [], "total_rows": len(filtered)}
        corr = num_df.corr()
        cols = list(corr.columns)
        data = [[i, j, safe_scalar(corr.iloc[i, j]) or 0] for i in range(len(cols)) for j in range(len(cols))]
        return {"chart_type": chart_type, "categories": cols, "y_categories": cols, "matrix": data, "total_rows": len(filtered)}

    # Histogram
    if chart_type == "histogram":
        col = y_column or x_column
        if not col or col not in filtered.columns:
            return {"chart_type": chart_type, "categories": [], "series": [], "total_rows": len(filtered)}
        num = pd.to_numeric(filtered[col], errors="coerce").dropna()
        if len(num) == 0:
            return {"chart_type": chart_type, "categories": [], "series": [], "total_rows": 0}
        counts, edges = np.histogram(num, bins=min(20, max(5, int(np.sqrt(len(num))))))
        cats = [f"{round(float(edges[i]), 1)}–{round(float(edges[i+1]), 1)}" for i in range(len(counts))]
        return {
            "chart_type": chart_type,
            "categories": cats,
            "series": [{"name": col, "data": [int(c) for c in counts]}],
            "total_rows": len(filtered),
        }

    # Scatter / Bubble
    if chart_type in ("scatter", "bubble"):
        if not x_column or not y_column or x_column not in filtered.columns or y_column not in filtered.columns:
            return {"chart_type": chart_type, "points": [], "total_rows": len(filtered)}
        cols = [x_column, y_column] + ([series_column] if series_column and series_column in filtered.columns else [])
        sub = filtered[cols].dropna().head(600)
        xs = pd.to_numeric(sub[x_column], errors="coerce")
        ys = pd.to_numeric(sub[y_column], errors="coerce")
        valid = xs.notna() & ys.notna()
        points = []
        for idx in sub[valid].index:
            pt = [safe_scalar(xs.loc[idx]), safe_scalar(ys.loc[idx])]
            if series_column and series_column in sub.columns:
                pt.append(safe_scalar(sub.loc[idx, series_column]))
            points.append(pt)
        return {
            "chart_type": chart_type,
            "x_label": x_column,
            "y_label": y_column,
            "points": points,
            "total_rows": len(filtered),
        }

    # Boxplot
    if chart_type == "boxplot":
        if not x_column or not y_column or x_column not in filtered.columns or y_column not in filtered.columns:
            return {"chart_type": chart_type, "categories": [], "box_data": [], "total_rows": len(filtered)}
        cats = []
        box_data = []
        for name, grp in filtered.groupby(x_column, dropna=False):
            num = pd.to_numeric(grp[y_column], errors="coerce").dropna()
            if len(num) == 0:
                continue
            cats.append(str(name))
            box_data.append([
                safe_scalar(num.min()),
                safe_scalar(num.quantile(0.25)),
                safe_scalar(num.median()),
                safe_scalar(num.quantile(0.75)),
                safe_scalar(num.max()),
            ])
            if len(cats) >= limit:
                break
        return {"chart_type": chart_type, "categories": cats, "box_data": box_data, "total_rows": len(filtered)}

    # Grouped category / time series charts
    if not x_column or x_column not in filtered.columns:
        return {"chart_type": chart_type, "categories": [], "series": [], "total_rows": len(filtered)}

    work = filtered.copy()
    is_date = pd.api.types.is_datetime64_any_dtype(work[x_column])
    if not is_date and chart_type in ("line", "area", "stacked_area"):
        parsed_dt = pd.to_datetime(work[x_column], errors="coerce")
        if parsed_dt.notna().mean() >= 0.7:
            work[x_column] = parsed_dt
            is_date = True
    if is_date:
        dt_series = pd.to_datetime(work[x_column], errors="coerce")
        distinct_days = int(dt_series.dt.date.nunique(dropna=True))
        if distinct_days > 180:
            work["_x"] = dt_series.dt.to_period("Q").astype(str)
        elif distinct_days > 50:
            work["_x"] = dt_series.dt.strftime("%Y-%m")
        else:
            work["_x"] = dt_series.dt.strftime("%Y-%m-%d")
    else:
        work["_x"] = work[x_column].fillna("Missing").astype(str)

    if series_column and series_column in work.columns and chart_type in ("stacked_bar", "stacked_area", "bar", "line", "heatmap"):
        if y_column and y_column in work.columns and agg != "count":
            work["_y"] = pd.to_numeric(work[y_column], errors="coerce").fillna(0)
            piv = work.pivot_table(index="_x", columns=series_column, values="_y", aggfunc=agg if agg != "none" else "sum", fill_value=0)
        else:
            piv = work.pivot_table(index="_x", columns=series_column, values=x_column, aggfunc="count", fill_value=0)
        piv = piv.iloc[:limit, :8]
        if is_date:
            piv = piv.sort_index()
        cats = [str(i) for i in piv.index]
        series = [{"name": str(c), "data": [safe_scalar(v) for v in piv[c].tolist()]} for c in piv.columns]
        if chart_type == "heatmap":
            mat = [[ri, ci, safe_scalar(piv.iloc[ri, ci]) or 0] for ri in range(len(cats)) for ci in range(len(piv.columns))]
            return {"chart_type": chart_type, "categories": cats, "y_categories": [str(c) for c in piv.columns], "matrix": mat, "total_rows": len(filtered)}
        return {"chart_type": chart_type, "categories": cats, "series": series, "total_rows": len(filtered)}

    if y_column and y_column in work.columns and agg != "count":
        work["_y"] = pd.to_numeric(work[y_column], errors="coerce")
        grouped = getattr(work.groupby("_x")["_y"], agg if agg != "none" else "sum")()
    else:
        grouped = work.groupby("_x")["_x"].count()

    if is_date:
        grouped = grouped.sort_index()
    elif sort_order == "asc":
        grouped = grouped.sort_values(ascending=True)
    elif sort_order == "label":
        grouped = grouped.sort_index()
    else:
        grouped = grouped.sort_values(ascending=False)

    grouped = grouped.head(limit)
    cats = [str(k) for k in grouped.index]
    vals = [safe_scalar(v) or 0 for v in grouped.values]

    if chart_type == "pareto":
        total = sum(v for v in vals if isinstance(v, (int, float))) or 1.0
        cum = []
        acc = 0.0
        for v in vals:
            acc += (float(v) / total) * 100
            cum.append(round(min(acc, 100.0), 1))
        return {
            "chart_type": "pareto",
            "categories": cats,
            "series": [
                {"name": y_column or "Count", "data": vals},
                {"name": "Cumulative %", "data": cum},
            ],
            "total_rows": len(filtered),
        }

    return {
        "chart_type": chart_type,
        "categories": cats,
        "series": [{"name": y_column or "Count", "data": vals}],
        "pie_data": [{"name": c, "value": v} for c, v in zip(cats, vals)],
        "total_rows": len(filtered),
    }
