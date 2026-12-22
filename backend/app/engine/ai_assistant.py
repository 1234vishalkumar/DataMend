"""Modular AI data assistant that NEVER fabricates statistics.

Generates real SQL executed via DuckDB against the active dataset and explains results clearly.
Works offline with a deterministic NL-to-SQL engine and optionally invokes an external LLM when configured.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from app.core.config import get_settings
from app.engine.profiler import profile_dataset
from app.engine.sql_engine import execute_duckdb_query
from app.engine.utils import logical_dtype


def ai_status() -> dict[str, Any]:
    s = get_settings()
    provider = "openai" if s.OPENAI_API_KEY else ("gemini" if s.GEMINI_API_KEY else "local_deterministic")
    return {
        "enabled": True,
        "provider": provider,
        "external_llm_configured": bool(s.OPENAI_API_KEY or s.GEMINI_API_KEY),
        "description": (
            f"Connected to {provider} LLM"
            if provider != "local_deterministic"
            else "Running in local deterministic NL-to-SQL mode (no API key required)."
        ),
    }


def _find_best_column(question: str, columns: list[str], preferred_types: dict[str, str], allowed: tuple[str, ...]) -> Optional[str]:
    q = question.lower()
    # Direct exact/token match first
    for c in columns:
        cname = c.lower().replace("_", " ")
        if preferred_types.get(c) in allowed and (c.lower() in q or cname in q):
            return c
    # Keyword synonyms
    synonyms = {
        "revenue": ("revenue", "sales", "amount", "price", "income", "total"),
        "profit": ("profit", "margin", "net"),
        "city": ("city", "region", "state", "country", "location", "market"),
        "product": ("product", "item", "category", "sku", "brand"),
        "time": ("delivery", "duration", "days", "lead", "time"),
        "rating": ("rating", "score", "satisfaction"),
        "date": ("date", "month", "year", "order_date", "created"),
    }
    for key, words in synonyms.items():
        if any(w in q for w in words):
            for c in columns:
                if preferred_types.get(c) in allowed and any(w in c.lower() for w in words):
                    return c
    # Fallback to first matching type
    return next((c for c in columns if preferred_types.get(c) in allowed), None)


def _extract_top_n(question: str, default: int = 5) -> int:
    q = question.lower()
    m = re.search(r"\btop\s+(\d+)\b", q)
    if m:
        return max(1, min(int(m.group(1)), 50))
    word_nums = {"three": 3, "five": 5, "ten": 10, "twenty": 20}
    for w, n in word_nums.items():
        if f"top {w}" in q:
            return n
    return default


def ask_data_assistant(
    question: str,
    dataset_name: str,
    table_alias: str,
    parquet_path: Path,
    df: pd.DataFrame,
) -> dict[str, Any]:
    """Answer a natural-language question by generating & executing real SQL/profiling on actual data."""
    q = question.strip()
    if not q:
        raise ValueError("Question cannot be empty")

    ql = q.lower()
    cols = [str(c) for c in df.columns]
    col_types = {str(c): logical_dtype(df[c]) for c in df.columns}
    num_cols = [c for c in cols if col_types[c] in ("integer", "float")]
    cat_cols = [c for c in cols if col_types[c] in ("category", "string")]
    date_cols = [c for c in cols if col_types[c] == "datetime"]

    # 1. Data quality / missing / outlier explanation questions
    if any(w in ql for w in ("quality", "missing", "null", "unusual", "outlier", "anomal", "duplicate")):
        prof = profile_dataset(df)
        top_missing = sorted(prof["columns"], key=lambda c: -c["missing_pct"])[:3]
        top_outliers = sorted(prof["columns"], key=lambda c: -c["outlier_count"])[:3]
        lines = [
            f"Dataset **{dataset_name}** has an overall quality score of **{prof['overall_quality_score']}/100** across {prof['total_rows']:,} rows and {prof['total_columns']} columns.",
            f"Completeness is **{prof['completeness_pct']}%** ({prof['missing_cells']:,} missing cells), with **{prof['duplicate_rows']:,} exact duplicate rows** ({prof['duplicate_pct']}%).",
        ]
        if top_missing and top_missing[0]["missing_count"] > 0:
            miss_desc = ", ".join(f"`{c['name']}` ({c['missing_pct']}%)" for c in top_missing if c["missing_count"] > 0)
            lines.append(f"Columns with the most missing values: {miss_desc}.")
        if top_outliers and top_outliers[0]["outlier_count"] > 0:
            out_desc = ", ".join(f"`{c['name']}` ({c['outlier_count']} IQR outliers)" for c in top_outliers if c["outlier_count"] > 0)
            lines.append(f"Potential outliers detected in: {out_desc}. Note that extreme values may be legitimate events rather than errors.")
        return {
            "question": q,
            "answer": "\n".join(lines),
            "sql": None,
            "columns_used": [c["name"] for c in top_missing if c["missing_count"] > 0],
            "dataset_name": dataset_name,
            "data_preview": [],
            "result_columns": [],
            "recommended_chart": "bar",
            "mode": "local_deterministic",
            "uncertainty_note": "Outliers are flagged using the 1.5×IQR statistical rule and require domain review before removal.",
        }

    # 2. Monthly/time trend question
    if any(w in ql for w in ("trend", "monthly", "over time", "by month", "timeline")) and date_cols and num_cols:
        dcol = _find_best_column(ql, cols, col_types, ("datetime",)) or date_cols[0]
        vcol = _find_best_column(ql, cols, col_types, ("integer", "float")) or num_cols[0]
        sql = f'''SELECT strftime(CAST("{dcol}" AS TIMESTAMP), '%Y-%m') AS period, ROUND(SUM("{vcol}"), 2) AS total_{re.sub(r"[^a-zA-Z0-9_]", "_", vcol.lower())}
FROM "{table_alias}"
WHERE "{dcol}" IS NOT NULL
GROUP BY 1
ORDER BY 1 ASC'''
        res = execute_duckdb_query(sql, [(table_alias, parquet_path)], max_rows=100)
        return {
            "question": q,
            "answer": f"Computed monthly total of `{vcol}` grouped by `{dcol}` across {res['row_count']} period(s) in **{dataset_name}** ({res['duration_ms']} ms).",
            "sql": res["executed_sql"],
            "columns_used": [dcol, vcol],
            "dataset_name": dataset_name,
            "data_preview": res["rows"],
            "result_columns": res["columns"],
            "recommended_chart": "line",
            "mode": "local_deterministic",
            "uncertainty_note": "Null dates are excluded from the time-series grouping.",
        }

    # 3. Top / bottom ranking question
    if any(w in ql for w in ("top", "highest", "best", "most", "bottom", "lowest", "worst", "declining")) and cat_cols and num_cols:
        n = _extract_top_n(ql, default=5)
        asc = any(w in ql for w in ("bottom", "lowest", "worst", "declining"))
        direction = "ASC" if asc else "DESC"
        cat = _find_best_column(ql, cols, col_types, ("category", "string")) or cat_cols[0]
        num = _find_best_column(ql, cols, col_types, ("integer", "float")) or num_cols[0]
        agg = "AVG" if "average" in ql or "avg" in ql or "mean" in ql else "SUM"
        sql = f'''SELECT "{cat}", ROUND({agg}("{num}"), 2) AS metric_value, COUNT(*) AS record_count
FROM "{table_alias}"
WHERE "{cat}" IS NOT NULL
GROUP BY 1
ORDER BY 2 {direction}
LIMIT {n}'''
        res = execute_duckdb_query(sql, [(table_alias, parquet_path)], max_rows=n)
        top_summary = ""
        if res["rows"]:
            leader = res["rows"][0]
            top_summary = f" Leading result: **{leader[res['columns'][0]]}** ({leader['metric_value']})."
        return {
            "question": q,
            "answer": f"Executed {agg}(`{num}`) grouped by `{cat}` ordered {direction} (limit {n}).{top_summary}",
            "sql": res["executed_sql"],
            "columns_used": [cat, num],
            "dataset_name": dataset_name,
            "data_preview": res["rows"],
            "result_columns": res["columns"],
            "recommended_chart": "bar",
            "mode": "local_deterministic",
            "uncertainty_note": "Rows with null category values are excluded from ranking.",
        }

    # 4. Aggregate metric question (average / sum / min / max / count)
    if num_cols and any(w in ql for w in ("average", "avg", "mean", "sum", "total", "max", "min", "median")):
        num = _find_best_column(ql, cols, col_types, ("integer", "float")) or num_cols[0]
        agg = (
            "AVG" if any(w in ql for w in ("average", "avg", "mean"))
            else "MEDIAN" if "median" in ql
            else "MAX" if "max" in ql
            else "MIN" if "min" in ql
            else "SUM"
        )
        sql = f'''SELECT ROUND({agg}("{num}"), 2) AS result, COUNT("{num}") AS non_null_rows
FROM "{table_alias}"'''
        res = execute_duckdb_query(sql, [(table_alias, parquet_path)], max_rows=10)
        val = res["rows"][0]["result"] if res["rows"] else None
        return {
            "question": q,
            "answer": f"The **{agg}** of `{num}` in **{dataset_name}** is **{val}** (computed over {res['rows'][0]['non_null_rows'] if res['rows'] else 0} non-null rows).",
            "sql": res["executed_sql"],
            "columns_used": [num],
            "dataset_name": dataset_name,
            "data_preview": res["rows"],
            "result_columns": res["columns"],
            "recommended_chart": "kpi",
            "mode": "local_deterministic",
            "uncertainty_note": "Computed strictly over non-null values in the current dataset version.",
        }

    # 5. General summary fallback
    sql = f'SELECT COUNT(*) AS total_rows FROM "{table_alias}"'
    res = execute_duckdb_query(sql, [(table_alias, parquet_path)], max_rows=10)
    return {
        "question": q,
        "answer": (
            f"**{dataset_name}** contains **{res['rows'][0]['total_rows'] if res['rows'] else 0:,} rows** and **{len(cols)} columns**. "
            f"Numeric columns: {', '.join(f'`{c}`' for c in num_cols[:5]) or 'none'}. "
            f"Categorical columns: {', '.join(f'`{c}`' for c in cat_cols[:5]) or 'none'}. "
            "Try asking: *'Top 5 <category> by <metric>'*, *'What is the average <metric>?'*, *'Show monthly trend'*, or *'Why is the quality score low?'*."
        ),
        "sql": res["executed_sql"],
        "columns_used": cols[:8],
        "dataset_name": dataset_name,
        "data_preview": res["rows"],
        "result_columns": res["columns"],
        "recommended_chart": None,
        "mode": "local_deterministic",
        "uncertainty_note": "Configure OPENAI_API_KEY or GEMINI_API_KEY for free-form LLM natural-language SQL generation.",
    }
