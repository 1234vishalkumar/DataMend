"""Shared utilities for safe JSON serialization, column typing, and Parquet I/O."""
from __future__ import annotations

import math
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq


def safe_scalar(value: Any) -> Any:
    """Convert numpy/pandas scalars and NaN/Inf to JSON-safe Python values."""
    if value is None:
        return None
    if isinstance(value, (pd.Timestamp, datetime)):
        if pd.isna(value):
            return None
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer, int)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        f = float(value)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, 6) if abs(f) < 1e12 else f
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (list, tuple)):
        return [safe_scalar(v) for v in value]
    if isinstance(value, dict):
        return {str(k): safe_scalar(v) for k, v in value.items()}
    return str(value) if not isinstance(value, str) else value


def df_to_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Serialize a DataFrame safely to list of dicts."""
    if df.empty:
        return []
    records = df.to_dict(orient="records")
    return [{str(k): safe_scalar(v) for k, v in row.items()} for row in records]


_KNOWN_EXT_RE = re.compile(r"(\.(csv|tsv|txt|xlsx|xls|json|parquet))+$", re.IGNORECASE)
_CURRENCY_PCT_NUM_RE = re.compile(r"^[+-]?[\$€£₹]?\s*\d{1,3}(?:,\d{3})*(?:\.\d+)?\s*%?$|^[+-]?[\$€£₹]?\s*\d+(?:\.\d+)?\s*%?$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T\s]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?$")


def strip_known_extensions(name: str) -> str:
    """Strip single or stacked data file extensions (e.g. 'file.csv.xlsx' -> 'file')."""
    base = Path(str(name).strip()).name
    return _KNOWN_EXT_RE.sub("", base).strip() or "dataset"


def looks_numeric_series(series: pd.Series, min_ratio: float = 0.85) -> bool:
    sample = series.dropna().astype(str).str.strip()
    sample = sample[sample != ""].head(250)
    if len(sample) < 3:
        return False
    # Exclude leading-zero IDs like zip codes "00123"
    if sample.map(lambda v: len(v) > 1 and v.startswith("0") and v.isdigit()).mean() > 0.3:
        return False
    matched = sample.map(lambda v: bool(_CURRENCY_PCT_NUM_RE.match(v))).mean()
    if matched < min_ratio:
        return False
    cleaned = sample.str.replace(r"[\$€£₹,%\s]", "", regex=True)
    return float(pd.to_numeric(cleaned, errors="coerce").notna().mean()) >= min_ratio


def looks_date_series(series: pd.Series, col_name: str = "", min_ratio: float = 0.85) -> bool:
    sample = series.dropna().astype(str).str.strip()
    sample = sample[sample != ""].head(250)
    if len(sample) < 3:
        return False
    iso_ratio = float(sample.map(lambda v: bool(_ISO_DATE_RE.match(v))).mean())
    if iso_ratio >= min_ratio:
        return True
    if any(k in col_name.lower() for k in ("date", "time", "created", "updated", "timestamp", "dob")):
        parsed = pd.to_datetime(sample, errors="coerce", format="mixed")
        return float(parsed.notna().mean()) >= min_ratio
    return False


def logical_dtype(series: pd.Series) -> str:
    """Map pandas dtype to canonical DataMend logical type."""
    dtype = series.dtype
    if pd.api.types.is_bool_dtype(dtype):
        return "boolean"
    if pd.api.types.is_integer_dtype(dtype):
        return "integer"
    if pd.api.types.is_float_dtype(dtype):
        return "float"
    if pd.api.types.is_datetime64_any_dtype(dtype):
        return "datetime"
    if isinstance(dtype, pd.CategoricalDtype):
        return "category"
    if pd.api.types.is_object_dtype(dtype) or pd.api.types.is_string_dtype(dtype):
        non_null = series.dropna()
        if len(non_null) == 0:
            return "string"
        sample = non_null.head(200)
        str_sample = sample.astype(str).str.strip()
        non_empty = str_sample[str_sample != ""]
        if len(non_empty) == 0:
            return "string"
        if looks_date_series(non_empty, str(series.name or "")):
            return "datetime"
        if looks_numeric_series(non_empty):
            cleaned = non_empty.str.replace(r"[\$€£₹,%\s]", "", regex=True)
            nums = pd.to_numeric(cleaned, errors="coerce").dropna()
            if len(nums) > 0 and bool((nums % 1 == 0).all()):
                return "integer"
            return "float"
        unique_ratio = non_empty.nunique() / max(len(non_empty), 1)
        if unique_ratio <= 0.25 and non_empty.nunique() <= 50 and len(non_empty) >= 10:
            return "category"
        return "string"
    return str(dtype)


def schema_snapshot(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Return compact schema descriptor for versioning and drift detection."""
    out = []
    for idx, col in enumerate(df.columns):
        s = df[col]
        out.append(
            {
                "name": str(col),
                "position": idx,
                "dtype": str(s.dtype),
                "logical_type": logical_dtype(s),
                "nullable": bool(s.isna().any()),
            }
        )
    return out


def read_parquet(path: Path) -> pd.DataFrame:
    return pd.read_parquet(path)


def write_parquet(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Normalize object columns containing mixed Python types so Arrow serializes cleanly
    cleaned = df.copy()
    cleaned.columns = [str(c) for c in cleaned.columns]
    for col in cleaned.columns:
        if cleaned[col].dtype == object:
            # Keep nulls as None, stringify non-null non-str values only if mixed
            types = {type(v) for v in cleaned[col].dropna().head(500)}
            if len(types) > 1 or (types and not types.issubset({str, bool})):
                cleaned[col] = cleaned[col].map(
                    lambda v: None if v is None or (isinstance(v, float) and math.isnan(v)) else str(v)
                )
    table = pa.Table.from_pandas(cleaned, preserve_index=False)
    pq.write_table(table, path, compression="snappy")


def sanitize_identifier(name: str, fallback: str = "col") -> str:
    stripped = strip_known_extensions(str(name))
    clean = re.sub(r"[^0-9a-zA-Z_]+", "_", stripped)
    clean = re.sub(r"_+", "_", clean).strip("_").lower()
    if not clean or clean[0].isdigit():
        clean = f"{fallback}_{clean}" if clean else fallback
    return clean
