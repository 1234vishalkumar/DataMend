"""Statistical, exploratory, and business analytics engine built on Pandas/NumPy/SciPy."""
from __future__ import annotations

from typing import Any, Optional

import numpy as np
import pandas as pd
from scipy import stats as sp_stats

from app.engine.utils import safe_scalar


def descriptive_statistics(df: pd.DataFrame, columns: Optional[list[str]] = None) -> dict[str, Any]:
    target_cols = columns or [
        c for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])
    ]
    results = []
    for col in target_cols:
        if col not in df.columns:
            continue
        num = pd.to_numeric(df[col], errors="coerce").dropna()
        if len(num) == 0:
            continue
        modes = num.mode()
        q1 = float(num.quantile(0.25))
        q3 = float(num.quantile(0.75))
        std = float(num.std()) if len(num) > 1 else 0.0
        mean = float(num.mean())
        se = std / np.sqrt(len(num)) if len(num) > 1 else 0.0
        ci_low, ci_high = (mean - 1.96 * se, mean + 1.96 * se) if len(num) > 1 else (mean, mean)
        results.append(
            {
                "column": col,
                "count": int(len(num)),
                "missing": int(df[col].isna().sum()),
                "mean": safe_scalar(mean),
                "median": safe_scalar(num.median()),
                "mode": safe_scalar(modes.iloc[0]) if len(modes) > 0 else None,
                "min": safe_scalar(num.min()),
                "max": safe_scalar(num.max()),
                "range": safe_scalar(num.max() - num.min()),
                "variance": safe_scalar(num.var()) if len(num) > 1 else 0.0,
                "std": safe_scalar(std),
                "skewness": safe_scalar(num.skew()) if len(num) > 2 else 0.0,
                "kurtosis": safe_scalar(num.kurt()) if len(num) > 3 else 0.0,
                "p10": safe_scalar(num.quantile(0.10)),
                "q1": safe_scalar(q1),
                "q3": safe_scalar(q3),
                "p90": safe_scalar(num.quantile(0.90)),
                "iqr": safe_scalar(q3 - q1),
                "ci_95_low": safe_scalar(ci_low),
                "ci_95_high": safe_scalar(ci_high),
                "sum": safe_scalar(num.sum()),
                "formula_note": "95% CI = mean ± 1.96 × (std / √n); IQR = Q3 − Q1.",
            }
        )
    return {"columns": results}


def correlation_analysis(
    df: pd.DataFrame,
    columns: Optional[list[str]] = None,
    method: str = "pearson",
) -> dict[str, Any]:
    if method not in ("pearson", "spearman"):
        raise ValueError("Method must be 'pearson' or 'spearman'")
    num_df = df[columns] if columns else df.select_dtypes(include=[np.number])
    num_df = num_df.apply(pd.to_numeric, errors="coerce")
    num_df = num_df.loc[:, num_df.nunique() > 1]
    if num_df.shape[1] < 2:
        return {"columns": list(num_df.columns), "matrix": [], "covariance": [], "top_pairs": [], "method": method}

    corr = num_df.corr(method=method)
    cov = num_df.cov()
    cols = list(corr.columns)
    matrix = []
    pairs = []
    for i, c1 in enumerate(cols):
        for j, c2 in enumerate(cols):
            val = safe_scalar(corr.iloc[i, j])
            matrix.append([i, j, val if val is not None else 0])
            if i < j and val is not None:
                pairs.append(
                    {
                        "column_a": c1,
                        "column_b": c2,
                        "correlation": val,
                        "strength": (
                            "strong" if abs(val) >= 0.7
                            else "moderate" if abs(val) >= 0.4
                            else "weak"
                        ),
                    }
                )
    cov_matrix = [[safe_scalar(cov.iloc[i, j]) for j in range(len(cols))] for i in range(len(cols))]
    pairs.sort(key=lambda x: -abs(x["correlation"]))
    return {
        "method": method,
        "columns": cols,
        "matrix": matrix,
        "covariance": cov_matrix,
        "top_pairs": pairs[:12],
        "formula_note": (
            "Pearson r measures linear correlation [-1, 1]."
            if method == "pearson"
            else "Spearman ρ measures monotonic rank correlation [-1, 1]."
        ),
    }


def hypothesis_test(
    df: pd.DataFrame,
    test_type: str,
    column_a: str,
    column_b: Optional[str] = None,
    mu: float = 0.0,
) -> dict[str, Any]:
    if column_a not in df.columns:
        raise ValueError(f"Column '{column_a}' not found")
    if test_type == "one_sample_t":
        vals = pd.to_numeric(df[column_a], errors="coerce").dropna()
        stat, p = sp_stats.ttest_1samp(vals, popmean=mu)
        return {
            "test_type": "One-Sample t-test",
            "statistic": safe_scalar(stat),
            "p_value": safe_scalar(p),
            "significant_005": bool(p < 0.05),
            "sample_size": int(len(vals)),
            "sample_mean": safe_scalar(vals.mean()),
            "null_hypothesis": f"Mean of {column_a} equals {mu}",
            "interpretation": (
                f"Reject H₀ at α=0.05 (p={round(float(p), 5)})."
                if p < 0.05
                else f"Fail to reject H₀ at α=0.05 (p={round(float(p), 5)})."
            ),
        }
    if not column_b or column_b not in df.columns:
        raise ValueError("Second column is required for this test")

    if test_type == "two_sample_t":
        groups = df[[column_a, column_b]].dropna()
        uniq = groups[column_b].unique()
        if len(uniq) < 2:
            raise ValueError(f"Grouping column '{column_b}' must have at least 2 distinct values")
        g1 = pd.to_numeric(groups[groups[column_b] == uniq[0]][column_a], errors="coerce").dropna()
        g2 = pd.to_numeric(groups[groups[column_b] == uniq[1]][column_a], errors="coerce").dropna()
        stat, p = sp_stats.ttest_ind(g1, g2, equal_var=False)
        return {
            "test_type": "Welch's Two-Sample t-test",
            "groups_compared": [str(uniq[0]), str(uniq[1])],
            "group_means": {str(uniq[0]): safe_scalar(g1.mean()), str(uniq[1]): safe_scalar(g2.mean())},
            "statistic": safe_scalar(stat),
            "p_value": safe_scalar(p),
            "significant_005": bool(p < 0.05),
            "null_hypothesis": f"Mean of {column_a} is equal across {uniq[0]} and {uniq[1]}",
            "interpretation": (
                f"Statistically significant difference between groups (p={round(float(p), 5)})."
                if p < 0.05
                else f"No statistically significant difference at α=0.05 (p={round(float(p), 5)})."
            ),
        }

    if test_type == "chi_square":
        ct = pd.crosstab(df[column_a].fillna("Missing"), df[column_b].fillna("Missing"))
        stat, p, dof, _ = sp_stats.chi2_contingency(ct)
        return {
            "test_type": "Chi-Square Test of Independence",
            "statistic": safe_scalar(stat),
            "p_value": safe_scalar(p),
            "degrees_of_freedom": int(dof),
            "significant_005": bool(p < 0.05),
            "null_hypothesis": f"{column_a} and {column_b} are independent",
            "interpretation": (
                f"Significant association detected (p={round(float(p), 5)})."
                if p < 0.05
                else f"No significant association at α=0.05 (p={round(float(p), 5)})."
            ),
        }

    if test_type == "anova":
        sub = df[[column_a, column_b]].dropna()
        groups = [
            pd.to_numeric(g[column_a], errors="coerce").dropna().values
            for _, g in sub.groupby(column_b)
        ]
        groups = [g for g in groups if len(g) > 1]
        if len(groups) < 2:
            raise ValueError("ANOVA requires at least 2 groups with >1 observation each")
        stat, p = sp_stats.f_oneway(*groups)
        return {
            "test_type": "One-Way ANOVA",
            "groups_count": len(groups),
            "statistic": safe_scalar(stat),
            "p_value": safe_scalar(p),
            "significant_005": bool(p < 0.05),
            "null_hypothesis": f"All group means of {column_a} across {column_b} are equal",
            "interpretation": (
                f"At least one group mean differs significantly (p={round(float(p), 5)})."
                if p < 0.05
                else f"No significant group mean differences at α=0.05 (p={round(float(p), 5)})."
            ),
        }
    raise ValueError(f"Unsupported test_type: {test_type}")


def linear_regression_analysis(df: pd.DataFrame, x_col: str, y_col: str) -> dict[str, Any]:
    sub = df[[x_col, y_col]].apply(pd.to_numeric, errors="coerce").dropna()
    if len(sub) < 3:
        raise ValueError("At least 3 valid numeric pairs are required for regression")
    res = sp_stats.linregress(sub[x_col], sub[y_col])
    sample = sub.head(300)
    points = [[safe_scalar(a), safe_scalar(b)] for a, b in zip(sample[x_col], sample[y_col])]
    x_min, x_max = float(sub[x_col].min()), float(sub[x_col].max())
    line = [
        [safe_scalar(x_min), safe_scalar(res.intercept + res.slope * x_min)],
        [safe_scalar(x_max), safe_scalar(res.intercept + res.slope * x_max)],
    ]
    return {
        "x_column": x_col,
        "y_column": y_col,
        "slope": safe_scalar(res.slope),
        "intercept": safe_scalar(res.intercept),
        "r_value": safe_scalar(res.rvalue),
        "r_squared": safe_scalar(res.rvalue ** 2),
        "p_value": safe_scalar(res.pvalue),
        "std_err": safe_scalar(res.stderr),
        "equation": f"{y_col} = {round(float(res.slope), 4)} × {x_col} + {round(float(res.intercept), 4)}",
        "points": points,
        "line": line,
        "sample_size": int(len(sub)),
    }


def trend_analysis(
    df: pd.DataFrame,
    date_col: str,
    value_col: str,
    freq: str = "ME",
    agg: str = "sum",
) -> dict[str, Any]:
    if date_col not in df.columns or value_col not in df.columns:
        raise ValueError("Specified date or value column not found")
    sub = df[[date_col, value_col]].copy()
    sub["_dt"] = pd.to_datetime(sub[date_col], errors="coerce")
    sub["_val"] = pd.to_numeric(sub[value_col], errors="coerce")
    sub = sub.dropna(subset=["_dt", "_val"]).set_index("_dt").sort_index()
    if sub.empty:
        raise ValueError("No valid date/numeric pairs found for trend analysis")

    freq_map = {"day": "D", "week": "W", "month": "ME", "quarter": "QE", "year": "YE", "ME": "ME", "YE": "YE", "QE": "QE", "D": "D", "W": "W"}
    pd_freq = freq_map.get(freq, "ME")
    grouped = getattr(sub["_val"].resample(pd_freq), agg if agg in ("sum", "mean", "count", "median") else "sum")()
    pct_change = grouped.pct_change() * 100
    series = []
    for idx, val in grouped.items():
        chg = pct_change.loc[idx]
        series.append(
            {
                "period": idx.strftime("%Y-%m-%d"),
                "value": safe_scalar(val),
                "pop_change_pct": safe_scalar(chg),
            }
        )
    overall_growth = (
        safe_scalar(((grouped.iloc[-1] - grouped.iloc[0]) / abs(grouped.iloc[0])) * 100)
        if len(grouped) >= 2 and grouped.iloc[0] != 0
        else None
    )
    return {
        "date_column": date_col,
        "value_column": value_col,
        "frequency": pd_freq,
        "aggregation": agg,
        "overall_growth_pct": overall_growth,
        "series": series,
        "formula_note": "Period-over-Period % = ((Current − Previous) / |Previous|) × 100.",
    }


def pareto_abc_analysis(df: pd.DataFrame, category_col: str, value_col: str) -> dict[str, Any]:
    if category_col not in df.columns or value_col not in df.columns:
        raise ValueError("Category or value column not found")
    sub = df[[category_col, value_col]].copy()
    sub[value_col] = pd.to_numeric(sub[value_col], errors="coerce").fillna(0)
    grouped = sub.groupby(category_col, dropna=False)[value_col].sum().sort_values(ascending=False)
    total = float(grouped.sum()) or 1.0
    cum = 0.0
    items = []
    for idx_i, (cat, val) in enumerate(grouped.head(40).items()):
        v = float(val)
        share = (v / total) * 100
        prev_cum = cum
        cum += share
        abc_class = "A" if idx_i == 0 or prev_cum < 80 else ("B" if prev_cum < 95 else "C")
        items.append(
            {
                "category": str(cat),
                "value": safe_scalar(v),
                "share_pct": safe_scalar(share),
                "cumulative_pct": safe_scalar(min(cum, 100.0)),
                "abc_class": abc_class,
            }
        )
    return {
        "category_column": category_col,
        "value_column": value_col,
        "total": safe_scalar(total),
        "items": items,
        "formula_note": "ABC classes: A = top 80% cumulative value, B = next 15% (80–95%), C = remaining 5%.",
    }


def distribution_analysis(df: pd.DataFrame, column: str, bins: int = 20) -> dict[str, Any]:
    if column not in df.columns:
        raise ValueError("Column not found")
    num = pd.to_numeric(df[column], errors="coerce").dropna()
    if len(num) == 0:
        raise ValueError("No numeric values in selected column")
    counts, edges = np.histogram(num, bins=max(3, min(bins, 60)))
    normality_p = None
    if 8 <= len(num) <= 5000:
        try:
            _, p = sp_stats.shapiro(num.sample(min(len(num), 500), random_state=42))
            normality_p = safe_scalar(p)
        except Exception:
            pass
    return {
        "column": column,
        "bins": [
            {
                "label": f"{round(float(edges[i]), 2)}–{round(float(edges[i + 1]), 2)}",
                "start": safe_scalar(edges[i]),
                "end": safe_scalar(edges[i + 1]),
                "count": int(counts[i]),
            }
            for i in range(len(counts))
        ],
        "mean": safe_scalar(num.mean()),
        "std": safe_scalar(num.std()) if len(num) > 1 else 0.0,
        "shapiro_p_value": normality_p,
        "is_normal_approx": bool(normality_p > 0.05) if normality_p is not None else None,
    }


def cohort_analysis(df: pd.DataFrame, entity_col: str, date_col: str) -> dict[str, Any]:
    sub = df[[entity_col, date_col]].copy()
    sub["_dt"] = pd.to_datetime(sub[date_col], errors="coerce")
    sub = sub.dropna()
    if sub.empty:
        raise ValueError("No valid entity/date rows for cohort analysis")
    sub["_order_month"] = sub["_dt"].dt.to_period("M")
    sub["_cohort"] = sub.groupby(entity_col)["_order_month"].transform("min")
    sub["_period_idx"] = (sub["_order_month"] - sub["_cohort"]).apply(lambda p: p.n)
    cohort_data = sub.groupby(["_cohort", "_period_idx"])[entity_col].nunique().reset_index()
    pivot = cohort_data.pivot(index="_cohort", columns="_period_idx", values=entity_col).fillna(0)
    # Limit to recent 10 cohorts and 10 periods for readability
    pivot = pivot.iloc[-10:, :10]
    cohorts = [str(idx) for idx in pivot.index]
    periods = [int(c) for c in pivot.columns]
    matrix = []
    for r_i, c_key in enumerate(pivot.index):
        base = float(pivot.loc[c_key].iloc[0]) or 1.0
        for p_i, p_key in enumerate(pivot.columns):
            val = float(pivot.loc[c_key, p_key])
            matrix.append([p_i, r_i, round((val / base) * 100, 1)])
    return {
        "cohorts": cohorts,
        "periods": [f"M+{p}" for p in periods],
        "matrix": matrix,
        "formula_note": "Retention % = active entities in period M+k divided by initial cohort size M+0.",
    }
