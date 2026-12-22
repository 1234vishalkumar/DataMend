"""Scalable dataset & column profiling engine with PII and outlier detection."""
from __future__ import annotations

import re
from typing import Any, Optional

import numpy as np
import pandas as pd

from app.core.config import get_settings
from app.engine.utils import logical_dtype, safe_scalar

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^[\+]?[(]?[0-9]{1,4}[)]?[-\s\./0-9]{6,15}$")
CARD_RE = re.compile(r"^(?:\d[ -]*?){13,19}$")
SSN_RE = re.compile(r"^\d{3}-\d{2}-\d{4}$")
IP_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")


def detect_pii(col_name: str, series: pd.Series) -> tuple[bool, Optional[str]]:
    """Heuristic PII detector based on column naming + value regex matching."""
    lname = col_name.lower()
    if any(k in lname for k in ("password", "secret", "token", "ssn", "social_security")):
        return True, "sensitive_credential_or_id"
    sample = series.dropna().astype(str).str.strip()
    sample = sample[sample != ""].head(100)
    if len(sample) == 0:
        return False, None

    if len(sample) >= 3:
        if sample.map(lambda v: bool(EMAIL_RE.match(v))).mean() >= 0.7:
            return True, "email"
        if sample.map(lambda v: bool(SSN_RE.match(v))).mean() >= 0.7:
            return True, "ssn"
        if sample.map(lambda v: bool(CARD_RE.match(v))).mean() >= 0.7 and any(
            k in lname for k in ("card", "cc", "pan", "payment")
        ):
            return True, "credit_card"
        if sample.map(lambda v: bool(PHONE_RE.match(v))).mean() >= 0.7 and any(
            k in lname for k in ("phone", "mobile", "tel", "contact", "cell")
        ):
            return True, "phone"
        if sample.map(lambda v: bool(IP_RE.match(v))).mean() >= 0.7:
            return True, "ip_address"
    if any(k in lname for k in ("email", "e_mail")):
        return True, "email"
    return False, None


def _count_blank_strings(series: pd.Series) -> int:
    if pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series):
        s = series.dropna().astype(str)
        return int((s.str.strip() == "").sum())
    return 0


def _detect_mixed_types(series: pd.Series) -> bool:
    if not (pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)):
        return False
    sample = series.dropna().astype(str).str.strip()
    sample = sample[sample != ""].head(300)
    if len(sample) < 5:
        return False
    numeric_ratio = float(pd.to_numeric(sample, errors="coerce").notna().mean())
    return bool(0.15 < numeric_ratio < 0.85)


def _numeric_outliers_iqr(s: pd.Series) -> tuple[int, Optional[float], Optional[float]]:
    is_int = pd.api.types.is_integer_dtype(s) and not pd.api.types.is_bool_dtype(s)
    clean = pd.to_numeric(s, errors="coerce").dropna()
    if len(clean) < 8:
        return 0, None, None
    q1 = float(clean.quantile(0.25))
    q3 = float(clean.quantile(0.75))
    iqr = q3 - q1
    if iqr == 0:
        return 0, None, None
    low = q1 - 1.5 * iqr
    high = q3 + 1.5 * iqr
    if float(clean.min()) >= 0:
        low = max(0.0, low)
    if is_int:
        low = int(round(low))
        high = int(round(high))
    count = int(((clean < low) | (clean > high)).sum())
    return count, safe_scalar(low), safe_scalar(high)


def profile_column(df: pd.DataFrame, col: str) -> dict[str, Any]:
    s = df[col]
    total = len(s)
    null_count = int(s.isna().sum())
    blank_count = _count_blank_strings(s)
    missing_total = null_count + blank_count
    missing_pct = round((missing_total / total) * 100, 2) if total > 0 else 0.0
    non_null = s.dropna()
    distinct_count = int(non_null.nunique())
    unique_ratio = round((distinct_count / max(len(non_null), 1)) * 100, 2) if len(non_null) > 0 else 0.0
    ltype = logical_dtype(s)
    is_pii, pii_type = detect_pii(col, s)
    mixed_types = _detect_mixed_types(s)

    info: dict[str, Any] = {
        "name": col,
        "dtype": str(s.dtype),
        "logical_type": ltype,
        "count": total,
        "non_null_count": int(len(non_null)),
        "null_count": null_count,
        "blank_count": blank_count,
        "missing_count": missing_total,
        "missing_pct": missing_pct,
        "distinct_count": distinct_count,
        "unique_count": int((non_null.value_counts() == 1).sum()) if len(non_null) > 0 else 0,
        "unique_pct": unique_ratio,
        "cardinality": (
            "unique" if total > 0 and distinct_count == total
            else "high" if distinct_count > 50
            else "medium" if distinct_count > 10
            else "low"
        ),
        "mixed_types": mixed_types,
        "is_pii": is_pii,
        "pii_type": pii_type,
        "invalid_count": 0,
        "outlier_count": 0,
        "sample_values": [safe_scalar(v) for v in non_null.head(5).tolist()],
    }

    if ltype in ("integer", "float"):
        num = pd.to_numeric(non_null, errors="coerce").dropna()
        if len(num) > 0:
            modes = num.mode()
            outlier_count, low_fence, high_fence = _numeric_outliers_iqr(num)
            info.update(
                {
                    "min": safe_scalar(num.min()),
                    "max": safe_scalar(num.max()),
                    "mean": safe_scalar(num.mean()),
                    "median": safe_scalar(num.median()),
                    "mode": safe_scalar(modes.iloc[0]) if len(modes) > 0 else None,
                    "std": safe_scalar(num.std()) if len(num) > 1 else 0.0,
                    "q1": safe_scalar(num.quantile(0.25)),
                    "q3": safe_scalar(num.quantile(0.75)),
                    "p95": safe_scalar(num.quantile(0.95)),
                    "zero_count": int((num == 0).sum()),
                    "negative_count": int((num < 0).sum()),
                    "outlier_count": outlier_count,
                    "iqr_lower_fence": low_fence,
                    "iqr_upper_fence": high_fence,
                }
            )
            # Histogram distribution (up to 12 bins)
            try:
                counts, edges = np.histogram(num, bins=min(12, max(1, distinct_count)))
                info["distribution"] = [
                    {
                        "label": f"{round(float(edges[i]), 2)} – {round(float(edges[i + 1]), 2)}",
                        "count": int(counts[i]),
                    }
                    for i in range(len(counts))
                ]
            except Exception:
                info["distribution"] = []
    elif ltype == "datetime":
        dt = pd.to_datetime(non_null, errors="coerce").dropna()
        invalid = int(len(non_null) - len(dt))
        info["invalid_count"] = invalid
        if len(dt) > 0:
            info.update(
                {
                    "min": safe_scalar(dt.min()),
                    "max": safe_scalar(dt.max()),
                    "date_range_days": int((dt.max() - dt.min()).days),
                }
            )
    else:
        str_vals = non_null.astype(str)
        if len(str_vals) > 0:
            lengths = str_vals.str.len()
            leading_trailing = int((str_vals != str_vals.str.strip()).sum())
            vc = str_vals.value_counts().head(10)
            info.update(
                {
                    "min_length": int(lengths.min()),
                    "max_length": int(lengths.max()),
                    "avg_length": safe_scalar(lengths.mean()),
                    "whitespace_issues": leading_trailing,
                    "mode": safe_scalar(vc.index[0]) if len(vc) > 0 else None,
                    "distribution": [
                        {"label": str(k)[:40], "count": int(v)} for k, v in vc.items()
                    ],
                }
            )
            if mixed_types:
                num_mask = pd.to_numeric(str_vals.str.strip(), errors="coerce").isna() & (str_vals.str.strip() != "")
                info["invalid_count"] = int(num_mask.sum())

    return info


def profile_dataset(df: pd.DataFrame) -> dict[str, Any]:
    """Generate complete dataset profile with clear sampling indicator for large files."""
    settings = get_settings()
    total_rows = int(len(df))
    total_cols = int(len(df.columns))
    sampled = total_rows > settings.PROFILE_SAMPLE_THRESHOLD
    work_df = (
        df.sample(n=settings.PROFILE_SAMPLE_THRESHOLD, random_state=42)
        if sampled
        else df
    )

    columns_profile = [profile_column(work_df, col) for col in work_df.columns]
    dup_count = int(work_df.duplicated().sum()) if total_cols > 0 else 0
    dup_pct = round((dup_count / len(work_df)) * 100, 2) if len(work_df) > 0 else 0.0

    total_cells = max(len(work_df) * total_cols, 1)
    total_missing = sum(c["missing_count"] for c in columns_profile)
    completeness_pct = round(((total_cells - total_missing) / total_cells) * 100, 2) if total_cols > 0 else 0.0
    total_invalid = sum(c["invalid_count"] for c in columns_profile)
    total_outliers = sum(c["outlier_count"] for c in columns_profile)
    pii_columns = [c["name"] for c in columns_profile if c["is_pii"]]

    # Grounded baseline quality score combining completeness, uniqueness, validity, consistency
    validity_pct = round(max(0.0, 100.0 - (total_invalid / total_cells) * 100 * 5), 2)
    uniqueness_pct = round(max(0.0, 100.0 - dup_pct), 2)
    whitespace_pen = sum(1 for c in columns_profile if c.get("whitespace_issues", 0) > 0 or c.get("mixed_types"))
    consistency_pct = round(max(0.0, 100.0 - (whitespace_pen / max(total_cols, 1)) * 20), 2)
    overall_score = round(
        0.40 * completeness_pct + 0.25 * uniqueness_pct + 0.20 * validity_pct + 0.15 * consistency_pct,
        1,
    )
    if total_rows == 0 or total_cols == 0:
        overall_score = 0.0

    return {
        "total_rows": total_rows,
        "total_columns": total_cols,
        "sampled": sampled,
        "sample_size": int(len(work_df)),
        "duplicate_rows": dup_count,
        "duplicate_pct": dup_pct,
        "missing_cells": int(total_missing),
        "completeness_pct": completeness_pct,
        "invalid_value_count": int(total_invalid),
        "outlier_count": int(total_outliers),
        "pii_columns": pii_columns,
        "overall_quality_score": overall_score,
        "dimension_preview": {
            "completeness": completeness_pct,
            "uniqueness": uniqueness_pct,
            "validity": validity_pct,
            "consistency": consistency_pct,
        },
        "columns": columns_profile,
    }
