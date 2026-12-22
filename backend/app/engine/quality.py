"""Data quality scoring across 6 dimensions, rule validation, and schema drift detection."""
from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

from app.engine.profiler import profile_dataset
from app.engine.sandbox import evaluate_expression
from app.engine.utils import safe_scalar

DIMENSIONS = ["completeness", "uniqueness", "validity", "consistency", "accuracy", "timeliness"]


def evaluate_rule(df: pd.DataFrame, rule: dict[str, Any]) -> dict[str, Any]:
    """Evaluate a single data quality rule against df and return real pass/fail metrics."""
    rtype = rule["rule_type"]
    col = rule.get("column_name")
    cfg = rule.get("config_json") or {}
    total = len(df)
    failed_count = 0
    sample_failures: list[Any] = []
    message = ""

    if total == 0:
        return {
            "rule_id": rule.get("id"),
            "name": rule["name"],
            "dimension": rule["dimension"],
            "severity": rule.get("severity", "warning"),
            "column_name": col,
            "passed": True,
            "pass_rate": 100.0,
            "total_checked": 0,
            "failed_count": 0,
            "sample_failures": [],
            "message": "Dataset is empty; no rows violated the rule.",
        }

    if rtype in ("not_null", "unique", "range", "regex", "dtype", "allowed_values", "date_valid"):
        if not col or col not in df.columns:
            return {
                "rule_id": rule.get("id"),
                "name": rule["name"],
                "dimension": rule["dimension"],
                "severity": rule.get("severity", "warning"),
                "column_name": col,
                "passed": False,
                "pass_rate": 0.0,
                "total_checked": total,
                "failed_count": total,
                "sample_failures": [],
                "message": f"Required column '{col}' is missing from dataset.",
            }
        s = df[col]

        if rtype == "not_null":
            mask = s.isna()
            if pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s):
                mask = mask | (s.astype(str).str.strip() == "")
            failed_count = int(mask.sum())
            sample_failures = [safe_scalar(v) for v in s[mask].head(5).tolist()]
            message = f"{failed_count} null/blank values found in '{col}'." if failed_count else f"'{col}' has no missing values."

        elif rtype == "unique":
            dup_mask = s.duplicated(keep=False) & s.notna()
            failed_count = int(dup_mask.sum())
            sample_failures = [safe_scalar(v) for v in s[dup_mask].unique()[:5].tolist()]
            message = f"{failed_count} rows contain duplicate values in '{col}'." if failed_count else f"All values in '{col}' are unique."

        elif rtype == "range":
            min_raw = cfg.get("min")
            max_raw = cfg.get("max")
            has_min = min_raw is not None and str(min_raw).strip() != ""
            has_max = max_raw is not None and str(max_raw).strip() != ""
            if not has_min and not has_max:
                return {
                    "rule_id": rule.get("id"),
                    "name": rule["name"],
                    "dimension": rule["dimension"],
                    "severity": "info",
                    "column_name": col,
                    "passed": True,
                    "pass_rate": 100.0,
                    "total_checked": 0,
                    "failed_count": 0,
                    "sample_failures": [],
                    "skipped": True,
                    "message": f"No min or max bounds configured for '{col}'; range check skipped.",
                }

            is_num_dtype = pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
            num = pd.to_numeric(s, errors="coerce")
            if not is_num_dtype and num.notna().sum() == 0:
                return {
                    "rule_id": rule.get("id"),
                    "name": rule["name"],
                    "dimension": rule["dimension"],
                    "severity": "info",
                    "column_name": col,
                    "passed": True,
                    "pass_rate": 100.0,
                    "total_checked": 0,
                    "failed_count": 0,
                    "sample_failures": [],
                    "skipped": True,
                    "message": f"Column '{col}' is non-numeric; range check skipped.",
                }

            fail = pd.Series(False, index=df.index)
            if has_min:
                fail = fail | (num < float(min_raw))
            if has_max:
                fail = fail | (num > float(max_raw))
            fail = fail | (s.notna() & num.isna())
            failed_count = int(fail.sum())
            sample_failures = [safe_scalar(v) for v in s[fail].head(5).tolist()]
            lo_disp = min_raw if has_min else "-∞"
            hi_disp = max_raw if has_max else "+∞"
            message = f"{failed_count} values outside [{lo_disp}, {hi_disp}] in '{col}'." if failed_count else f"All values in '{col}' are within [{lo_disp}, {hi_disp}]."

        elif rtype == "regex":
            pattern = str(cfg.get("pattern", ".*"))
            compiled = re.compile(pattern)
            non_null = s.dropna()
            fail_mask = ~non_null.astype(str).map(lambda v: bool(compiled.match(v)))
            failed_count = int(fail_mask.sum())
            sample_failures = [safe_scalar(v) for v in non_null[fail_mask].head(5).tolist()]
            message = f"{failed_count} values failed regex '{pattern}'." if failed_count else f"All non-null values matched pattern."

        elif rtype == "allowed_values":
            allowed = {str(x) for x in cfg.get("values", [])}
            non_null = s.dropna()
            fail_mask = ~non_null.astype(str).isin(allowed)
            failed_count = int(fail_mask.sum())
            sample_failures = [safe_scalar(v) for v in non_null[fail_mask].head(5).tolist()]
            message = f"{failed_count} values not in allowed set." if failed_count else "All values belong to the allowed set."

        elif rtype == "dtype":
            expected = cfg.get("expected_type", "numeric")
            if expected in ("numeric", "float", "integer"):
                num = pd.to_numeric(s, errors="coerce")
                fail_mask = s.notna() & num.isna()
                failed_count = int(fail_mask.sum())
                sample_failures = [safe_scalar(v) for v in s[fail_mask].head(5).tolist()]
            elif expected == "datetime":
                dt = pd.to_datetime(s, errors="coerce")
                fail_mask = s.notna() & dt.isna()
                failed_count = int(fail_mask.sum())
                sample_failures = [safe_scalar(v) for v in s[fail_mask].head(5).tolist()]
            message = f"{failed_count} values failed {expected} type check." if failed_count else f"Column matches {expected} type."

        elif rtype == "date_valid":
            dt = pd.to_datetime(s, errors="coerce")
            fail_mask = s.notna() & dt.isna()
            failed_count = int(fail_mask.sum())
            sample_failures = [safe_scalar(v) for v in s[fail_mask].head(5).tolist()]
            message = f"{failed_count} invalid dates in '{col}'." if failed_count else f"All dates in '{col}' are valid."

    elif rtype == "expression":
        expr = str(cfg.get("expression", ""))
        try:
            mask = evaluate_expression(df, expr).fillna(False).astype(bool)
            fail_mask = ~mask
            failed_count = int(fail_mask.sum())
            message = f"{failed_count} rows violated expression '{expr}'." if failed_count else f"All rows satisfy '{expr}'."
        except Exception as exc:
            return {
                "rule_id": rule.get("id"),
                "name": rule["name"],
                "dimension": rule["dimension"],
                "severity": rule.get("severity", "warning"),
                "column_name": col,
                "passed": False,
                "pass_rate": 0.0,
                "total_checked": total,
                "failed_count": total,
                "sample_failures": [],
                "message": f"Expression error: {exc}",
            }
    else:
        message = f"Unsupported rule type: {rtype}"

    pass_rate = round(((total - failed_count) / total) * 100, 2)
    threshold = float(cfg.get("min_pass_rate", 100.0))
    passed = pass_rate >= threshold

    return {
        "rule_id": rule.get("id"),
        "name": rule["name"],
        "dimension": rule["dimension"],
        "severity": rule.get("severity", "warning"),
        "column_name": col,
        "passed": passed,
        "pass_rate": pass_rate,
        "total_checked": total,
        "failed_count": failed_count,
        "sample_failures": sample_failures,
        "message": message,
    }


def run_quality_assessment(
    df: pd.DataFrame,
    rules: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute all 6 quality dimensions from real data profile + configured rules."""
    profile = profile_dataset(df)
    details = [evaluate_rule(df, r) for r in rules if r.get("enabled", True)]

    dim_buckets: dict[str, list[float]] = {d: [] for d in DIMENSIONS}
    for res in details:
        d = res["dimension"]
        if d in dim_buckets:
            dim_buckets[d].append(res["pass_rate"])

    # Baseline heuristic scores grounded in real dataset profiling
    base_comp = profile["dimension_preview"]["completeness"]
    base_uniq = profile["dimension_preview"]["uniqueness"]
    base_val = profile["dimension_preview"]["validity"]
    base_cons = profile["dimension_preview"]["consistency"]

    # Accuracy proxy: outlier ratio across numeric columns
    num_cols = [c for c in profile["columns"] if c["logical_type"] in ("integer", "float")]
    if num_cols and profile["total_rows"] > 0:
        outlier_rate = profile["outlier_count"] / max(profile["total_rows"] * len(num_cols), 1)
        base_acc = round(max(0.0, 100.0 - outlier_rate * 100 * 2.5), 2)
    else:
        base_acc = 100.0 if profile["total_rows"] > 0 else 0.0

    # Timeliness proxy: valid datetime coverage and recency when date columns exist
    dt_cols = [c for c in profile["columns"] if c["logical_type"] == "datetime"]
    if dt_cols:
        base_time = round(np.mean([100.0 - c["missing_pct"] for c in dt_cols]), 2)
    else:
        base_time = 100.0 if profile["total_rows"] > 0 else 0.0

    baselines = {
        "completeness": base_comp,
        "uniqueness": base_uniq,
        "validity": base_val,
        "consistency": base_cons,
        "accuracy": base_acc,
        "timeliness": base_time,
    }

    dimension_scores: dict[str, float] = {}
    for d in DIMENSIONS:
        if dim_buckets[d]:
            # Blend baseline + rule pass rates equally when rules exist for that dimension
            rule_avg = float(np.mean(dim_buckets[d]))
            dimension_scores[d] = round(0.4 * baselines[d] + 0.6 * rule_avg, 1)
        else:
            dimension_scores[d] = round(baselines[d], 1)

    overall = round(float(np.mean(list(dimension_scores.values()))), 1)
    rules_passed = sum(1 for r in details if r["passed"])
    rules_failed = len(details) - rules_passed

    return {
        "overall_score": overall,
        "dimension_scores": dimension_scores,
        "rules_total": len(details),
        "rules_passed": rules_passed,
        "rules_failed": rules_failed,
        "details": details,
        "quality_status": (
            "healthy" if overall >= 85
            else "warning" if overall >= 65
            else "critical"
        ),
    }


def detect_schema_drift(
    old_schema: list[dict[str, Any]],
    new_schema: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compare two schema snapshots and classify drift."""
    old_map = {c["name"]: c for c in old_schema}
    new_map = {c["name"]: c for c in new_schema}
    added = [name for name in new_map if name not in old_map]
    removed = [name for name in old_map if name not in new_map]
    type_changes = []
    for name in old_map:
        if name in new_map and old_map[name].get("logical_type") != new_map[name].get("logical_type"):
            type_changes.append(
                {
                    "column": name,
                    "from_type": old_map[name].get("logical_type"),
                    "to_type": new_map[name].get("logical_type"),
                }
            )
    has_drift = bool(added or removed or type_changes)
    severity = "critical" if (removed or type_changes) else ("warning" if added else "none")
    return {
        "has_drift": has_drift,
        "severity": severity,
        "added_columns": added,
        "removed_columns": removed,
        "type_changes": type_changes,
    }
