"""Automated issue detection, recommendations, and reproducible data cleaning operations."""
from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

from app.engine.profiler import profile_dataset
from app.engine.sandbox import evaluate_expression
from app.engine.utils import df_to_records, logical_dtype, sanitize_identifier


def detect_issues(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Inspect dataset and return actionable cleaning recommendations tied to real counts."""
    profile = profile_dataset(df)
    issues: list[dict[str, Any]] = []

    if profile["duplicate_rows"] > 0:
        issues.append(
            {
                "id": "exact_duplicates",
                "severity": "warning",
                "category": "duplicates",
                "column": None,
                "title": f"{profile['duplicate_rows']} exact duplicate rows detected",
                "description": f"{profile['duplicate_pct']}% of rows are exact duplicates across all columns.",
                "affected_rows": profile["duplicate_rows"],
                "recommended_op": "remove_duplicates",
                "recommended_params": {"keep": "first"},
                "recommendation_label": "Remove exact duplicates (keep first)",
            }
        )

    for col in profile["columns"]:
        name = col["name"]
        ltype = col["logical_type"]
        if col["missing_count"] > 0:
            if col["missing_pct"] >= 80:
                issues.append(
                    {
                        "id": f"high_null_{name}",
                        "severity": "critical",
                        "category": "missing_values",
                        "column": name,
                        "title": f"Column '{name}' is {col['missing_pct']}% empty",
                        "description": f"{col['missing_count']} missing/blank values out of {col['count']} rows.",
                        "affected_rows": col["missing_count"],
                        "recommended_op": "drop_columns",
                        "recommended_params": {"columns": [name]},
                        "recommendation_label": f"Drop mostly-empty column '{name}'",
                    }
                )
            else:
                strategy = "median" if ltype in ("integer", "float") else "mode"
                issues.append(
                    {
                        "id": f"missing_{name}",
                        "severity": "warning" if col["missing_pct"] >= 10 else "info",
                        "category": "missing_values",
                        "column": name,
                        "title": f"{col['missing_count']} missing values in '{name}'",
                        "description": f"{col['missing_pct']}% missing/blank values. Recommended imputation: {strategy}.",
                        "affected_rows": col["missing_count"],
                        "recommended_op": "fill_missing",
                        "recommended_params": {"column": name, "strategy": strategy},
                        "recommendation_label": f"Impute '{name}' with {strategy}",
                    }
                )

        if col.get("whitespace_issues", 0) > 0:
            issues.append(
                {
                    "id": f"ws_{name}",
                    "severity": "info",
                    "category": "text",
                    "column": name,
                    "title": f"Leading/trailing whitespace in '{name}'",
                    "description": f"{col['whitespace_issues']} cells contain extra outer spaces.",
                    "affected_rows": col["whitespace_issues"],
                    "recommended_op": "trim_text",
                    "recommended_params": {"column": name, "collapse_spaces": True},
                    "recommendation_label": f"Trim whitespace in '{name}'",
                }
            )

        if col.get("mixed_types"):
            issues.append(
                {
                    "id": f"mixed_{name}",
                    "severity": "warning",
                    "category": "data_type",
                    "column": name,
                    "title": f"Mixed numeric/text values in '{name}'",
                    "description": f"Approximately {col['invalid_count']} non-numeric entries prevent numeric analysis.",
                    "affected_rows": col["invalid_count"],
                    "recommended_op": "cast_type",
                    "recommended_params": {"column": name, "target_type": "float"},
                    "recommendation_label": f"Convert '{name}' to numeric (invalid -> null)",
                }
            )

        if col.get("outlier_count", 0) > 0:
            issues.append(
                {
                    "id": f"outlier_{name}",
                    "severity": "info",
                    "category": "outliers",
                    "column": name,
                    "title": f"{col['outlier_count']} potential outliers in '{name}'",
                    "description": f"Values outside IQR fences [{col.get('iqr_lower_fence')}, {col.get('iqr_upper_fence')}]. Review before capping — extremes may be genuine.",
                    "affected_rows": col["outlier_count"],
                    "recommended_op": "cap_outliers",
                    "recommended_params": {"column": name, "method": "iqr"},
                    "recommendation_label": f"Winsorize '{name}' via IQR fences",
                }
            )

        # Inconsistent capitalization on low-cardinality strings
        if ltype in ("string", "category") and col.get("distribution"):
            labels = [d["label"] for d in col["distribution"]]
            lower_map: dict[str, set[str]] = {}
            for lbl in labels:
                lower_map.setdefault(lbl.strip().lower(), set()).add(lbl)
            conflicts = [v for v in lower_map.values() if len(v) > 1]
            if conflicts:
                issues.append(
                    {
                        "id": f"case_{name}",
                        "severity": "info",
                        "category": "text",
                        "column": name,
                        "title": f"Inconsistent capitalization in '{name}'",
                        "description": f"Found variant casings such as {', '.join(sorted(conflicts[0])[:3])}.",
                        "affected_rows": col["count"],
                        "recommended_op": "standardize_case",
                        "recommended_params": {"column": name, "case": "title"},
                        "recommendation_label": f"Standardize '{name}' to Title Case",
                    }
                )

    return issues


def apply_operation(
    df: pd.DataFrame,
    op_type: str,
    params: dict[str, Any],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Execute a single cleaning/transformation operation on a copy of df.

    Returns (new_df, stats_dict).
    """
    out = df.copy()
    before_rows, before_cols = len(out), len(out.columns)
    rows_affected = 0
    cols_affected = 0
    no_op = False
    message: str | None = None
    summary = op_type

    if op_type == "fill_missing":
        col = params["column"]
        _require_col(out, col)
        strategy = params.get("strategy", "median")
        is_numeric_col = (
            pd.api.types.is_numeric_dtype(out[col])
            and not pd.api.types.is_bool_dtype(out[col])
        )

        # Validate numeric-only strategies BEFORE touching any values
        if strategy in ("mean", "median", "group_mean", "group_median") and not is_numeric_col:
            col_type = logical_dtype(out[col])
            raise ValueError(
                f"Cannot apply '{strategy}' imputation to non-numeric column '{col}' (type: {col_type}). "
                "Use 'mode', a constant replacement value, or drop missing rows for text/categorical columns."
            )

        # Detect actual missing values (NULL/NaN, and blank/whitespace-only for string columns)
        mask = out[col].isna()
        if pd.api.types.is_object_dtype(out[col]) or pd.api.types.is_string_dtype(out[col]):
            blank_mask = out[col].notna() & (out[col].astype(str).str.strip() == "")
            mask = mask | blank_mask
            if blank_mask.any():
                out.loc[blank_mask, col] = np.nan

        rows_affected = int(mask.sum())
        cols_affected = 1 if rows_affected > 0 else 0

        if rows_affected == 0:
            no_op = True
            message = f"No missing values found in '{col}' — no changes needed."
            summary = f"No missing values in '{col}' ({strategy} skipped)"
        elif strategy == "mean":
            val = out[col].dropna().mean()
            if pd.isna(val):
                no_op = True
                rows_affected = 0
                cols_affected = 0
                message = f"Column '{col}' has no non-null numeric values to compute a mean."
                summary = f"Skipped mean imputation on '{col}' (all values null)"
            else:
                out.loc[mask, col] = val
                summary = f"Filled {rows_affected} missing value(s) in '{col}' using mean ({round(float(val), 4)})"
        elif strategy == "median":
            val = out[col].dropna().median()
            if pd.isna(val):
                no_op = True
                rows_affected = 0
                cols_affected = 0
                message = f"Column '{col}' has no non-null numeric values to compute a median."
                summary = f"Skipped median imputation on '{col}' (all values null)"
            else:
                out.loc[mask, col] = val
                summary = f"Filled {rows_affected} missing value(s) in '{col}' using median ({round(float(val), 4)})"
        elif strategy == "mode":
            modes = out[col].dropna().mode()
            if len(modes) > 0:
                out.loc[mask, col] = modes.iloc[0]
                summary = f"Filled {rows_affected} missing value(s) in '{col}' using mode ({modes.iloc[0]})"
            else:
                no_op = True
                rows_affected = 0
                cols_affected = 0
                message = f"Column '{col}' has no non-null values to compute a mode."
                summary = f"Skipped mode imputation on '{col}' (all values null)"
        elif strategy == "ffill":
            out[col] = out[col].ffill()
            filled_count = int(rows_affected - out[col].isna().sum())
            summary = f"Forward-filled {max(filled_count, 0)} missing value(s) in '{col}'"
        elif strategy == "bfill":
            out[col] = out[col].bfill()
            filled_count = int(rows_affected - out[col].isna().sum())
            summary = f"Backward-filled {max(filled_count, 0)} missing value(s) in '{col}'"
        elif strategy == "constant":
            out.loc[mask, col] = params.get("value", "")
            summary = f"Filled {rows_affected} missing value(s) in '{col}' with constant value"
        elif strategy == "group_mean" and params.get("group_by"):
            gb = params["group_by"]
            _require_col(out, gb)
            group_vals = out[col].groupby(out[gb]).transform("mean")
            out.loc[mask, col] = group_vals.loc[mask]
            summary = f"Filled {rows_affected} missing value(s) in '{col}' using group mean by '{gb}'"
        elif strategy == "group_median" and params.get("group_by"):
            gb = params["group_by"]
            _require_col(out, gb)
            group_vals = out[col].groupby(out[gb]).transform("median")
            out.loc[mask, col] = group_vals.loc[mask]
            summary = f"Filled {rows_affected} missing value(s) in '{col}' using group median by '{gb}'"
        else:
            raise ValueError(f"Unsupported imputation strategy: {strategy}")

    elif op_type == "drop_missing_rows":
        cols = params.get("columns") or None
        if cols:
            for c in cols:
                _require_col(out, c)
        out = out.dropna(subset=cols).reset_index(drop=True)
        rows_affected = before_rows - len(out)
        cols_affected = len(cols) if cols else before_cols
        summary = f"Removed {rows_affected} rows with missing values"

    elif op_type == "drop_columns":
        cols = [c for c in params.get("columns", []) if c in out.columns]
        if not cols:
            raise ValueError("No matching columns to drop")
        out = out.drop(columns=cols)
        cols_affected = len(cols)
        summary = f"Dropped {len(cols)} column(s): {', '.join(cols)}"

    elif op_type == "remove_empty_columns":
        empty_cols = [c for c in out.columns if out[c].isna().all()]
        out = out.drop(columns=empty_cols)
        cols_affected = len(empty_cols)
        summary = f"Removed {len(empty_cols)} completely empty column(s)"

    elif op_type == "remove_duplicates":
        subset = params.get("subset") or None
        if subset:
            for c in subset:
                _require_col(out, c)
        keep = params.get("keep", "first")
        if keep == "none":
            keep = False
        out = out.drop_duplicates(subset=subset, keep=keep).reset_index(drop=True)
        rows_affected = before_rows - len(out)
        cols_affected = len(subset) if subset else before_cols
        summary = f"Removed {rows_affected} duplicate rows" + (f" by {subset}" if subset else "")

    elif op_type == "cast_type":
        col = params["column"]
        _require_col(out, col)
        target = params["target_type"]
        if target == "integer":
            converted = pd.to_numeric(out[col].astype(str).str.replace(r"[,$%\s]", "", regex=True), errors="coerce")
            rows_affected = int(converted.notna().sum())
            out[col] = converted.round().astype("Int64")
        elif target == "float":
            converted = pd.to_numeric(out[col].astype(str).str.replace(r"[,$%\s]", "", regex=True), errors="coerce")
            rows_affected = int(converted.notna().sum())
            out[col] = converted
        elif target == "datetime":
            fmt = params.get("format") or None
            converted = pd.to_datetime(out[col], format=fmt, errors="coerce")
            rows_affected = int(converted.notna().sum())
            out[col] = converted
        elif target == "boolean":
            def _to_bool(v):
                if pd.isna(v):
                    return None
                s = str(v).strip().lower()
                if s in ("true", "1", "yes", "y", "t"):
                    return True
                if s in ("false", "0", "no", "n", "f"):
                    return False
                return None
            out[col] = out[col].map(_to_bool)
            rows_affected = int(out[col].notna().sum())
        elif target == "category":
            out[col] = out[col].astype(str).replace("nan", np.nan)
            rows_affected = len(out)
        elif target == "string":
            out[col] = out[col].astype("string")
            rows_affected = len(out)
        else:
            raise ValueError(f"Unsupported target type: {target}")
        cols_affected = 1
        summary = f"Converted '{col}' to {target}"

    elif op_type == "trim_text":
        col = params["column"]
        _require_col(out, col)
        collapse = bool(params.get("collapse_spaces", True))
        before_s = out[col].copy()
        s = out[col].map(lambda v: v if pd.isna(v) else str(v).strip())
        if collapse:
            s = s.map(lambda v: v if pd.isna(v) else re.sub(r"\s+", " ", str(v)))
        rows_affected = int((before_s.astype(str) != s.astype(str)).sum())
        out[col] = s
        cols_affected = 1
        summary = f"Trimmed whitespace in '{col}'"

    elif op_type == "standardize_case":
        col = params["column"]
        _require_col(out, col)
        case = params.get("case", "title")
        before_s = out[col].copy()
        fn = {"upper": str.upper, "lower": str.lower, "title": str.title, "capitalize": str.capitalize}.get(case)
        if not fn:
            raise ValueError(f"Unknown case mode: {case}")
        out[col] = out[col].map(lambda v: v if pd.isna(v) else fn(str(v).strip()))
        rows_affected = int((before_s.astype(str) != out[col].astype(str)).sum())
        cols_affected = 1
        summary = f"Standardized '{col}' to {case} case"

    elif op_type == "find_replace":
        col = params["column"]
        _require_col(out, col)
        find_val = str(params.get("find", ""))
        replace_val = str(params.get("replace", ""))
        use_regex = bool(params.get("regex", False))
        before_s = out[col].copy()
        if use_regex:
            out[col] = out[col].astype(str).str.replace(find_val, replace_val, regex=True)
        else:
            out[col] = out[col].replace(find_val, replace_val)
        rows_affected = int((before_s.astype(str) != out[col].astype(str)).sum())
        cols_affected = 1
        summary = f"Replaced '{find_val}' with '{replace_val}' in '{col}'"

    elif op_type == "remove_chars":
        col = params["column"]
        _require_col(out, col)
        pattern = params.get("pattern", r"[^a-zA-Z0-9\s]")
        before_s = out[col].copy()
        out[col] = out[col].map(lambda v: v if pd.isna(v) else re.sub(pattern, "", str(v)))
        rows_affected = int((before_s.astype(str) != out[col].astype(str)).sum())
        cols_affected = 1
        summary = f"Removed matching characters from '{col}'"

    elif op_type == "cap_outliers":
        col = params["column"]
        _require_col(out, col)
        orig_dtype = out[col].dtype
        is_int = pd.api.types.is_integer_dtype(orig_dtype) and not pd.api.types.is_bool_dtype(orig_dtype)
        num = pd.to_numeric(out[col], errors="coerce")
        non_null_num = num.dropna()
        if non_null_num.empty:
            no_op = True
            message = f"Column '{col}' has no numeric values to cap."
            summary = f"Skipped outlier capping on '{col}' (no numeric values)"
        else:
            method = params.get("method", "iqr")
            if method == "iqr":
                q1, q3 = float(non_null_num.quantile(0.25)), float(non_null_num.quantile(0.75))
                iqr = q3 - q1
                low, high = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            elif method == "zscore":
                mean, std = float(non_null_num.mean()), float(non_null_num.std())
                thresh = float(params.get("threshold", 3.0))
                low, high = mean - thresh * std, mean + thresh * std
            elif method == "range":
                low = float(params.get("min", non_null_num.min()))
                high = float(params.get("max", non_null_num.max()))
            else:
                raise ValueError(f"Unknown outlier method: {method}")

            # Clamp lower bound to 0 for non-negative columns when using statistical fences
            if method in ("iqr", "zscore") and float(non_null_num.min()) >= 0:
                low = max(0.0, float(low))

            # Round bounds and preserve integer dtype for integer columns
            if is_int:
                low = int(round(float(low)))
                high = int(round(float(high)))
                low_disp, high_disp = str(low), str(high)
            else:
                low_disp, high_disp = str(round(float(low), 3)), str(round(float(high), 3))

            outlier_mask = num.notna() & ((num < low) | (num > high))
            rows_affected = int(outlier_mask.sum())
            cols_affected = 1 if rows_affected > 0 else 0
            if rows_affected == 0:
                no_op = True
                message = f"No outliers found in '{col}' outside [{low_disp}, {high_disp}] — no changes needed."
                summary = f"No outliers to cap in '{col}' ({method} [{low_disp}, {high_disp}])"
            else:
                clipped = num.clip(lower=low, upper=high)
                if is_int:
                    target_int_dtype = "Int64" if clipped.isna().any() else orig_dtype
                    out[col] = clipped.round().astype(target_int_dtype)
                else:
                    out[col] = clipped
                summary = f"Capped outliers in '{col}' using {method} [{low_disp}, {high_disp}]"

    elif op_type == "extract_date_part":
        col = params["column"]
        _require_col(out, col)
        part = params.get("part", "year")
        dt = pd.to_datetime(out[col], errors="coerce")
        new_col = params.get("new_column") or f"{col}_{part}"
        mapping = {
            "year": dt.dt.year,
            "month": dt.dt.month,
            "day": dt.dt.day,
            "weekday": dt.dt.day_name(),
            "quarter": dt.dt.quarter,
        }
        if part not in mapping:
            raise ValueError(f"Unsupported date part: {part}")
        out[new_col] = mapping[part]
        rows_affected = int(dt.notna().sum())
        cols_affected = 1
        summary = f"Extracted {part} from '{col}' into '{new_col}'"

    elif op_type == "rename_column":
        old = params["column"]
        new = str(params["new_name"]).strip()
        _require_col(out, old)
        if not new or new in out.columns:
            raise ValueError("New column name must be non-empty and unique")
        out = out.rename(columns={old: new})
        cols_affected = 1
        summary = f"Renamed column '{old}' to '{new}'"

    elif op_type == "standardize_column_names":
        out.columns = [sanitize_identifier(c) for c in out.columns]
        cols_affected = len(out.columns)
        summary = "Standardized all column names to snake_case"

    elif op_type == "split_column":
        col = params["column"]
        _require_col(out, col)
        delim = params.get("delimiter", " ")
        parts = out[col].astype(str).str.split(delim, n=1, expand=True)
        out[params.get("left_name") or f"{col}_1"] = parts[0]
        out[params.get("right_name") or f"{col}_2"] = parts[1] if parts.shape[1] > 1 else None
        rows_affected = len(out)
        cols_affected = 2
        summary = f"Split '{col}' on '{delim}'"

    elif op_type == "merge_columns":
        cols = params.get("columns", [])
        if len(cols) < 2:
            raise ValueError("Select at least 2 columns to merge")
        for c in cols:
            _require_col(out, c)
        sep = params.get("separator", " ")
        new_name = params.get("new_column") or "_".join(cols)
        out[new_name] = out[cols].fillna("").astype(str).agg(sep.join, axis=1)
        rows_affected = len(out)
        cols_affected = 1
        summary = f"Merged {cols} into '{new_name}'"

    elif op_type == "calculated_column":
        new_name = str(params.get("new_column", "")).strip()
        expr = str(params.get("expression", "")).strip()
        if not new_name:
            raise ValueError("New column name is required")
        out[new_name] = evaluate_expression(out, expr)
        rows_affected = len(out)
        cols_affected = 1
        summary = f"Created calculated column '{new_name}' = {expr}"

    elif op_type == "filter_rows":
        expr = str(params.get("expression", "")).strip()
        mask = evaluate_expression(out, expr).fillna(False).astype(bool)
        out = out.loc[mask].reset_index(drop=True)
        rows_affected = before_rows - len(out)
        cols_affected = before_cols
        summary = f"Filtered rows where ({expr}) — kept {len(out)} of {before_rows}"

    elif op_type == "sort_rows":
        col = params["column"]
        _require_col(out, col)
        asc = bool(params.get("ascending", True))
        out = out.sort_values(by=col, ascending=asc, na_position="last").reset_index(drop=True)
        rows_affected = len(out)
        cols_affected = 1
        summary = f"Sorted by '{col}' ({'ASC' if asc else 'DESC'})"

    elif op_type == "group_aggregate":
        group_cols = params["group_by"]
        if isinstance(group_cols, str):
            group_cols = [group_cols]
        agg_col = params["agg_column"]
        agg_func = params.get("agg_func", "sum")
        for c in group_cols + [agg_col]:
            _require_col(out, c)
        if agg_func not in ("sum", "mean", "median", "count", "min", "max", "nunique"):
            raise ValueError(f"Unsupported aggregation: {agg_func}")
        out = out.groupby(group_cols, dropna=False)[agg_col].agg(agg_func).reset_index()
        out = out.rename(columns={agg_col: f"{agg_col}_{agg_func}"})
        rows_affected = len(out)
        cols_affected = len(out.columns)
        summary = f"Grouped by {group_cols} calculating {agg_func}({agg_col})"

    elif op_type == "reorder_columns":
        order = [c for c in params.get("columns", []) if c in out.columns]
        remaining = [c for c in out.columns if c not in order]
        out = out[order + remaining]
        cols_affected = len(order)
        summary = "Reordered columns"

    else:
        raise ValueError(f"Unknown cleaning operation: '{op_type}'")

    return out, {
        "op_type": op_type,
        "summary": summary,
        "rows_before": before_rows,
        "rows_after": len(out),
        "cols_before": before_cols,
        "cols_after": len(out.columns),
        "rows_affected": rows_affected,
        "cols_affected": cols_affected,
        "no_op": no_op,
        "message": message,
    }


def _pin_target_column(columns: list[str], target_col: str | None) -> list[str]:
    """Keep the leading ID column first and pin target_col right beside it so changes are immediately visible."""
    if not target_col or target_col not in columns:
        return columns
    if len(columns) <= 1 or columns[0] == target_col:
        return [target_col] + [c for c in columns if c != target_col]
    first_col = columns[0]
    rest = [c for c in columns if c not in (first_col, target_col)]
    return [first_col, target_col] + rest


def preview_operation(
    df: pd.DataFrame,
    op_type: str,
    params: dict[str, Any],
    limit: int = 10,
) -> dict[str, Any]:
    """Run operation on a non-destructive copy and return affected rows with target column pinned."""
    new_df, stats = apply_operation(df, op_type, params)
    target_col = params.get("column")
    if not target_col and isinstance(params.get("columns"), list) and params["columns"]:
        target_col = params["columns"][0]
    if not target_col and params.get("new_column"):
        target_col = params["new_column"]

    before_cols = _pin_target_column([str(c) for c in df.columns], target_col)
    after_cols = _pin_target_column([str(c) for c in new_df.columns], target_col)

    changed_row_positions: list[int] = []
    changed_cells_map: dict[int, list[str]] = {}
    showing_affected_only = False

    if len(df) == len(new_df) and len(df) > 0:
        shared_cols = [c for c in df.columns if c in new_df.columns]
        # Compute cell-level diff safely across dtypes (treating NaN == NaN as equal)
        df_reset = df.reset_index(drop=True)
        new_reset = new_df.reset_index(drop=True)
        changed_col_masks: dict[str, pd.Series] = {}
        any_changed = pd.Series(False, index=df_reset.index)
        for c in shared_cols:
            s_old = df_reset[c]
            s_new = new_reset[c]
            both_na = s_old.isna() & s_new.isna()
            diff = (s_old.astype(str) != s_new.astype(str)) & (~both_na)
            if diff.any():
                changed_col_masks[str(c)] = diff
                any_changed = any_changed | diff

        if any_changed.any():
            showing_affected_only = True
            changed_row_positions = [int(i) for i in df_reset.index[any_changed][:limit].tolist()]
            for pos in changed_row_positions:
                changed_cells_map[pos] = [c for c, m in changed_col_masks.items() if bool(m.iloc[pos])]
            before_sample = df_reset.iloc[changed_row_positions][before_cols]
            after_sample = new_reset.iloc[changed_row_positions][after_cols]
            row_numbers = [p + 1 for p in changed_row_positions]
            changed_cells = [changed_cells_map.get(p, []) for p in changed_row_positions]
        else:
            before_sample = df_reset.head(limit)[before_cols]
            after_sample = new_reset.head(limit)[after_cols]
            row_numbers = list(range(1, len(before_sample) + 1))
            changed_cells = [[] for _ in range(len(before_sample))]
    else:
        before_sample = df.head(limit)[before_cols]
        after_sample = new_df.head(limit)[after_cols]
        row_numbers = list(range(1, len(before_sample) + 1))
        changed_cells = [[] for _ in range(len(before_sample))]

    return {
        "stats": stats,
        "target_column": target_col,
        "showing_affected_only": showing_affected_only,
        "row_numbers": row_numbers,
        "changed_cells": changed_cells,
        "before_columns": before_cols,
        "after_columns": after_cols,
        "before_rows": df_to_records(before_sample),
        "after_rows": df_to_records(after_sample),
    }


def find_fuzzy_duplicates(
    df: pd.DataFrame,
    column: str,
    threshold: float = 0.85,
    max_pairs: int = 40,
) -> list[dict[str, Any]]:
    """Identify potential fuzzy duplicate string pairs using SequenceMatcher."""
    from difflib import SequenceMatcher

    _require_col(df, column)
    vals = df[column].dropna().astype(str).str.strip().unique().tolist()[:200]
    pairs = []
    for i in range(len(vals)):
        for j in range(i + 1, len(vals)):
            a, b = vals[i], vals[j]
            if a.lower() == b.lower() or abs(len(a) - len(b)) > max(4, len(a) * 0.4):
                continue
            ratio = SequenceMatcher(None, a.lower(), b.lower()).ratio()
            if ratio >= threshold:
                pairs.append({"value_a": a, "value_b": b, "similarity": round(ratio, 3)})
                if len(pairs) >= max_pairs:
                    return sorted(pairs, key=lambda x: -x["similarity"])
    return sorted(pairs, key=lambda x: -x["similarity"])


def _require_col(df: pd.DataFrame, col: str) -> None:
    if col not in df.columns:
        raise ValueError(f"Column '{col}' not found in dataset")
