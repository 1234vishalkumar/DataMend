"""Predictive analytics & ML module using scikit-learn with leakage-safe train/test splits."""
from __future__ import annotations

import pickle
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    r2_score,
    recall_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.tree import DecisionTreeClassifier, DecisionTreeRegressor

from app.engine.utils import safe_scalar


def _build_preprocessor(X: pd.DataFrame) -> ColumnTransformer:
    num_cols = [c for c in X.columns if pd.api.types.is_numeric_dtype(X[c])]
    cat_cols = [c for c in X.columns if c not in num_cols]
    transformers = []
    if num_cols:
        transformers.append(
            ("num", Pipeline([("imp", SimpleImputer(strategy="median")), ("sc", StandardScaler())]), num_cols)
        )
    if cat_cols:
        transformers.append(
            ("cat", Pipeline([("imp", SimpleImputer(strategy="most_frequent")), ("oh", OneHotEncoder(handle_unknown="ignore", sparse_output=False))]), cat_cols)
        )
    return ColumnTransformer(transformers=transformers, remainder="drop")


def _extract_feature_importance(pipeline: Pipeline, X: pd.DataFrame) -> list[dict[str, Any]]:
    try:
        model = pipeline.named_steps["model"]
        pre = pipeline.named_steps["pre"]
        names = list(pre.get_feature_names_out())
        if hasattr(model, "feature_importances_"):
            scores = model.feature_importances_
        elif hasattr(model, "coef_"):
            coef = np.asarray(model.coef_)
            scores = np.mean(np.abs(coef), axis=0) if coef.ndim > 1 else np.abs(coef)
        else:
            return []
        total = float(np.sum(scores)) or 1.0
        items = [
            {"feature": n.replace("num__", "").replace("cat__", ""), "importance": round(float(s) / total, 4)}
            for n, s in zip(names, scores)
        ]
        items.sort(key=lambda x: -x["importance"])
        return items[:15]
    except Exception:
        return []


def train_model(
    df: pd.DataFrame,
    task_type: str,
    algorithm: str,
    feature_columns: list[str],
    target_column: Optional[str],
    model_output_path: Path,
    test_size: float = 0.2,
    n_clusters: int = 3,
    forecast_periods: int = 6,
) -> dict[str, Any]:
    """Train a leakage-safe ML model and persist artifact with pickle."""
    if not feature_columns:
        raise ValueError("Select at least one feature column")
    for c in feature_columns:
        if c not in df.columns:
            raise ValueError(f"Feature column '{c}' not found")

    if task_type == "clustering":
        X = df[feature_columns].copy()
        num_X = X.apply(pd.to_numeric, errors="coerce")
        valid_mask = num_X.notna().any(axis=1)
        num_X = num_X.loc[valid_mask]
        if len(num_X) < n_clusters:
            raise ValueError("Not enough rows for requested number of clusters")
        pipe = Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("sc", StandardScaler()),
            ("model", KMeans(n_clusters=max(2, min(n_clusters, 10)), random_state=42, n_init=10)),
        ])
        labels = pipe.fit_predict(num_X)
        counts = pd.Series(labels).value_counts().sort_index()
        cluster_summary = []
        for cid in counts.index:
            mask = labels == cid
            means = {col: safe_scalar(num_X.loc[mask, col].mean()) for col in feature_columns[:5]}
            cluster_summary.append({"cluster": int(cid), "count": int(counts[cid]), "feature_means": means})
        model_output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(model_output_path, "wb") as f:
            pickle.dump(pipe, f)
        return {
            "metrics": {"inertia": safe_scalar(pipe.named_steps["model"].inertia_), "n_clusters": int(n_clusters), "rows_clustered": int(len(num_X))},
            "details": {"clusters": cluster_summary, "limitations": "K-Means assumes roughly spherical clusters and requires numeric scaling."},
        }

    if task_type == "forecast":
        date_col = feature_columns[0]
        if not target_column or target_column not in df.columns:
            raise ValueError("Select a numeric target column to forecast")
        sub = df[[date_col, target_column]].copy()
        sub["_dt"] = pd.to_datetime(sub[date_col], errors="coerce")
        sub["_y"] = pd.to_numeric(sub[target_column], errors="coerce")
        sub = sub.dropna().set_index("_dt").sort_index()
        monthly = sub["_y"].resample("ME").sum()
        if len(monthly) < 4:
            raise ValueError("At least 4 monthly periods are required for time-series forecasting")
        x_idx = np.arange(len(monthly)).reshape(-1, 1)
        y_vals = monthly.values.astype(float)
        model = LinearRegression()
        model.fit(x_idx, y_vals)
        preds_hist = model.predict(x_idx)
        rmse = float(np.sqrt(mean_squared_error(y_vals, preds_hist)))
        r2 = float(r2_score(y_vals, preds_hist))
        future_idx = np.arange(len(monthly), len(monthly) + max(1, min(forecast_periods, 24))).reshape(-1, 1)
        future_preds = model.predict(future_idx)
        future_dates = pd.date_range(start=monthly.index[-1] + pd.offsets.MonthEnd(1), periods=len(future_idx), freq="ME")

        history = [{"period": d.strftime("%Y-%m"), "actual": safe_scalar(a), "fitted": safe_scalar(p)} for d, a, p in zip(monthly.index, y_vals, preds_hist)]
        forecast = [{"period": d.strftime("%Y-%m"), "predicted": safe_scalar(p), "lower": safe_scalar(p - 1.96 * rmse), "upper": safe_scalar(p + 1.96 * rmse)} for d, p in zip(future_dates, future_preds)]
        model_output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(model_output_path, "wb") as f:
            pickle.dump({"model": model, "last_idx": len(monthly) - 1}, f)
        return {
            "metrics": {"rmse": safe_scalar(rmse), "r2": safe_scalar(r2), "periods_observed": int(len(monthly))},
            "details": {
                "history": history,
                "forecast": forecast,
                "limitations": "Linear trend projection does not capture sudden seasonality shifts or external shocks.",
            },
        }

    # Supervised regression or classification
    if not target_column or target_column not in df.columns:
        raise ValueError("Target column is required for supervised learning")
    if target_column in feature_columns:
        raise ValueError("Data leakage prevented: target column cannot also be in features")

    work = df[feature_columns + [target_column]].dropna(subset=[target_column]).copy()
    if len(work) < 12:
        raise ValueError("At least 12 labeled rows are required to train and evaluate a model")

    X = work[feature_columns]
    y = work[target_column]

    if task_type == "regression":
        y = pd.to_numeric(y, errors="coerce")
        valid = y.notna()
        X, y = X.loc[valid], y.loc[valid]
        est = {
            "linear_regression": LinearRegression(),
            "decision_tree": DecisionTreeRegressor(max_depth=8, random_state=42),
            "random_forest": RandomForestRegressor(n_estimators=80, max_depth=10, random_state=42),
        }.get(algorithm)
        if est is None:
            raise ValueError(f"Unsupported regression algorithm: {algorithm}")
    elif task_type == "classification":
        y = y.astype(str)
        if y.nunique() < 2:
            raise ValueError("Target column must contain at least 2 distinct classes")
        est = {
            "logistic_regression": LogisticRegression(max_iter=1000),
            "decision_tree": DecisionTreeClassifier(max_depth=8, random_state=42),
            "random_forest": RandomForestClassifier(n_estimators=80, max_depth=10, random_state=42),
        }.get(algorithm)
        if est is None:
            raise ValueError(f"Unsupported classification algorithm: {algorithm}")
    else:
        raise ValueError(f"Unsupported task_type: {task_type}")

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=max(0.1, min(test_size, 0.4)), random_state=42
    )
    pipe = Pipeline([("pre", _build_preprocessor(X_train)), ("model", est)])
    pipe.fit(X_train, y_train)
    preds = pipe.predict(X_test)
    importance = _extract_feature_importance(pipe, X_train)

    if task_type == "regression":
        mse = mean_squared_error(y_test, preds)
        metrics = {
            "mae": safe_scalar(mean_absolute_error(y_test, preds)),
            "mse": safe_scalar(mse),
            "rmse": safe_scalar(np.sqrt(mse)),
            "r2": safe_scalar(r2_score(y_test, preds)),
            "train_rows": int(len(X_train)),
            "test_rows": int(len(X_test)),
        }
        preview = [{"actual": safe_scalar(a), "predicted": safe_scalar(p)} for a, p in zip(y_test.head(40), preds[:40])]
        details = {"feature_importance": importance, "predictions_sample": preview, "limitations": "Evaluate residual distribution and check for distribution drift before deploying predictions."}
    else:
        labels = sorted(y.unique().tolist())
        cm = confusion_matrix(y_test, preds, labels=labels)
        metrics = {
            "accuracy": safe_scalar(accuracy_score(y_test, preds)),
            "precision": safe_scalar(precision_score(y_test, preds, average="weighted", zero_division=0)),
            "recall": safe_scalar(recall_score(y_test, preds, average="weighted", zero_division=0)),
            "f1": safe_scalar(f1_score(y_test, preds, average="weighted", zero_division=0)),
            "train_rows": int(len(X_train)),
            "test_rows": int(len(X_test)),
        }
        details = {
            "feature_importance": importance,
            "confusion_matrix": {"labels": labels, "matrix": cm.tolist()},
            "limitations": "Weighted metrics account for class counts; inspect the confusion matrix for minority-class errors.",
        }

    model_output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(model_output_path, "wb") as f:
        pickle.dump(pipe, f)

    return {"metrics": metrics, "details": details}
