"""Dataset relationship discovery, join validation, and semantic metric evaluation."""
from __future__ import annotations

from typing import Any

import pandas as pd

from app.engine.sandbox import evaluate_expression
from app.engine.utils import df_to_records, safe_scalar


def suggest_relationships(datasets: list[tuple[str, str, pd.DataFrame]]) -> list[dict[str, Any]]:
    """Suggest candidate primary/foreign-key joins across datasets based on name & value overlap.

    datasets: list of (dataset_id, dataset_name, df)
    """
    suggestions = []
    for i in range(len(datasets)):
        id_a, name_a, df_a = datasets[i]
        for j in range(i + 1, len(datasets)):
            id_b, name_b, df_b = datasets[j]
            common_cols = [c for c in df_a.columns if c in df_b.columns]
            for col in common_cols:
                va = set(df_a[col].dropna().astype(str).unique()[:2000])
                vb = set(df_b[col].dropna().astype(str).unique()[:2000])
                if not va or not vb:
                    continue
                overlap = len(va & vb)
                ratio = overlap / max(min(len(va), len(vb)), 1)
                if ratio < 0.25:
                    continue
                uniq_a = df_a[col].nunique(dropna=True) == len(df_a[col].dropna())
                uniq_b = df_b[col].nunique(dropna=True) == len(df_b[col].dropna())
                cardinality = (
                    "one_to_one" if uniq_a and uniq_b
                    else "one_to_many" if uniq_a or uniq_b
                    else "many_to_many"
                )
                suggestions.append(
                    {
                        "left_dataset_id": id_a,
                        "left_dataset_name": name_a,
                        "left_column": col,
                        "right_dataset_id": id_b,
                        "right_dataset_name": name_b,
                        "right_column": col,
                        "overlap_ratio": round(ratio, 3),
                        "matched_keys": overlap,
                        "cardinality": cardinality,
                    }
                )
    suggestions.sort(key=lambda x: -x["overlap_ratio"])
    return suggestions[:25]


def validate_and_preview_join(
    df_left: pd.DataFrame,
    left_col: str,
    df_right: pd.DataFrame,
    right_col: str,
    join_type: str = "left",
    preview_rows: int = 25,
) -> dict[str, Any]:
    if left_col not in df_left.columns or right_col not in df_right.columns:
        raise ValueError("Join key column not found in dataset(s)")
    if join_type not in ("inner", "left", "right", "outer"):
        raise ValueError("join_type must be inner, left, right, or outer")

    left_keys = set(df_left[left_col].dropna().astype(str))
    right_keys = set(df_right[right_col].dropna().astype(str))
    matched = len(left_keys & right_keys)
    unmatched_left = len(left_keys - right_keys)
    unmatched_right = len(right_keys - left_keys)

    l_work = df_left.copy()
    r_work = df_right.copy()
    l_work["_dm_key"] = l_work[left_col].astype(str)
    r_work["_dm_key"] = r_work[right_col].astype(str)
    merged = l_work.merge(r_work, on="_dm_key", how=join_type, suffixes=("_left", "_right")).drop(columns=["_dm_key"])

    return {
        "join_type": join_type,
        "result_rows": int(len(merged)),
        "matched_distinct_keys": matched,
        "unmatched_left_keys": unmatched_left,
        "unmatched_right_keys": unmatched_right,
        "match_rate_pct": round((matched / max(len(left_keys), 1)) * 100, 1),
        "columns": [str(c) for c in merged.columns],
        "preview_rows": df_to_records(merged.head(preview_rows)),
    }


def evaluate_semantic_metric(
    df: pd.DataFrame,
    expression: str,
    aggregation: str = "sum",
) -> dict[str, Any]:
    """Safely evaluate a reusable semantic layer measure over a dataset."""
    series = evaluate_expression(df, expression)
    num = pd.to_numeric(series, errors="coerce").dropna()
    if len(num) == 0:
        return {"value": None, "row_count": 0, "aggregation": aggregation}
    agg_map = {
        "sum": num.sum,
        "mean": num.mean,
        "avg": num.mean,
        "median": num.median,
        "min": num.min,
        "max": num.max,
        "count": num.count,
    }
    fn = agg_map.get(aggregation.lower(), num.sum)
    return {
        "value": safe_scalar(fn()),
        "row_count": int(len(num)),
        "aggregation": aggregation,
        "expression": expression,
    }
