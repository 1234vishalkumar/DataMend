"""Secure file validation, format detection, previewing, and Parquet ingestion."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any, Optional

import charset_normalizer
import openpyxl
import pandas as pd
import pyarrow.parquet as pq

from app.engine.utils import (
    df_to_records,
    logical_dtype,
    looks_date_series,
    looks_numeric_series,
    write_parquet,
)

ALLOWED_EXTENSIONS = {"csv", "tsv", "txt", "xlsx", "xls", "json", "parquet"}

# Known magic signatures
ZIP_MAGIC = b"PK\x03\x04"
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
PARQUET_MAGIC = b"PAR1"


def detect_extension(filename: str) -> str:
    ext = Path(filename or "").suffix.lower().lstrip(".")
    if ext == "tsv" or ext == "txt":
        return "csv"
    return ext


def validate_file_signature(filename: str, head_bytes: bytes) -> str:
    """Validate file extension against content magic bytes. Raises ValueError if suspicious."""
    raw_ext = Path(filename or "").suffix.lower().lstrip(".")
    if raw_ext not in ALLOWED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file format '.{raw_ext}'. Supported: CSV, TSV, XLSX, XLS, JSON, Parquet."
        )
    if not head_bytes:
        raise ValueError("Uploaded file is empty.")

    if raw_ext == "xlsx":
        if not head_bytes.startswith(ZIP_MAGIC):
            raise ValueError("File signature does not match a valid XLSX workbook.")
        return "xlsx"
    if raw_ext == "xls":
        if not head_bytes.startswith(OLE_MAGIC):
            raise ValueError("File signature does not match a valid XLS workbook.")
        return "xls"
    if raw_ext == "parquet":
        if not head_bytes.startswith(PARQUET_MAGIC):
            raise ValueError("File signature does not match a valid Parquet file.")
        return "parquet"
    if raw_ext == "json":
        stripped = head_bytes.lstrip()
        if not (stripped.startswith(b"{") or stripped.startswith(b"[")):
            raise ValueError("File content does not look like valid JSON or JSON Lines.")
        return "json"
    # Text-based CSV/TSV: reject obvious binary executables / images
    if head_bytes.startswith((b"\x89PNG", b"\xff\xd8\xff", b"%PDF", b"MZ", b"\x7fELF", ZIP_MAGIC, OLE_MAGIC)):
        raise ValueError("Binary file detected where delimited text (CSV) was expected.")
    if b"\x00" in head_bytes[:1024]:
        raise ValueError("Null bytes detected in CSV file. File may be corrupted or binary.")
    return "csv"


def detect_encoding(sample: bytes) -> str:
    try:
        best = charset_normalizer.from_bytes(sample).best()
        if best and best.encoding:
            return best.encoding
    except Exception:
        pass
    return "utf-8"


def detect_delimiter(text_sample: str) -> str:
    try:
        dialect = csv.Sniffer().sniff(text_sample, delimiters=",;\t|")
        return dialect.delimiter
    except Exception:
        counts = {d: text_sample.count(d) for d in [",", ";", "\t", "|"]}
        best = max(counts, key=counts.get)
        return best if counts[best] > 0 else ","


def list_excel_sheets(path: Path, file_format: str) -> list[str]:
    if file_format == "xlsx":
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            return list(wb.sheetnames)
        finally:
            wb.close()
    elif file_format == "xls":
        xl = pd.ExcelFile(path, engine="xlrd")
        return [str(s) for s in xl.sheet_names]
    return []


def inspect_file(
    path: Path,
    file_format: str,
    sheet_name: Optional[str] = None,
    delimiter: Optional[str] = None,
    encoding: Optional[str] = None,
    has_header: bool = True,
    preview_rows: int = 25,
) -> dict[str, Any]:
    """Preview an uploaded file prior to import, detecting sheets, delimiter, encoding, and column types."""
    sheets: list[str] = []
    detected_encoding = encoding or "utf-8"
    detected_delimiter = delimiter or ","

    if file_format == "csv":
        raw = path.read_bytes()[:65536]
        if not encoding:
            detected_encoding = detect_encoding(raw)
        text_sample = raw.decode(detected_encoding, errors="replace")
        if not delimiter:
            detected_delimiter = detect_delimiter(text_sample)
        df = pd.read_csv(
            path,
            sep=detected_delimiter,
            encoding=detected_encoding,
            encoding_errors="replace",
            header=0 if has_header else None,
            nrows=preview_rows,
            low_memory=False,
        )
    elif file_format in ("xlsx", "xls"):
        sheets = list_excel_sheets(path, file_format)
        chosen = sheet_name if sheet_name in sheets else (sheets[0] if sheets else 0)
        df = pd.read_excel(
            path,
            sheet_name=chosen,
            header=0 if has_header else None,
            nrows=preview_rows,
            engine="openpyxl" if file_format == "xlsx" else "xlrd",
        )
    elif file_format == "json":
        df = _read_json_df(path, max_rows=preview_rows)
    elif file_format == "parquet":
        pf = pq.ParquetFile(path)
        batch = next(pf.iter_batches(batch_size=preview_rows), None)
        df = batch.to_pandas() if batch is not None else pd.DataFrame()
    else:
        raise ValueError(f"Unsupported format: {file_format}")

    if not has_header:
        df.columns = [f"column_{i + 1}" for i in range(len(df.columns))]
    else:
        df.columns = [str(c).strip() or f"column_{i + 1}" for i, c in enumerate(df.columns)]

    columns = [
        {
            "name": col,
            "inferred_type": logical_dtype(df[col]),
            "dtype": str(df[col].dtype),
            "nulls_in_preview": int(df[col].isna().sum()),
        }
        for col in df.columns
    ]
    return {
        "file_format": file_format,
        "detected_encoding": detected_encoding,
        "detected_delimiter": detected_delimiter,
        "sheets": sheets,
        "selected_sheet": sheet_name or (sheets[0] if sheets else None),
        "has_header": has_header,
        "columns": columns,
        "preview_rows": df_to_records(df.head(preview_rows)),
        "preview_count": int(len(df)),
    }


def _read_json_df(path: Path, max_rows: Optional[int] = None) -> pd.DataFrame:
    text = path.read_text(encoding="utf-8", errors="replace").strip()
    if not text:
        raise ValueError("JSON file is empty.")
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            df = pd.json_normalize(parsed)
        elif isinstance(parsed, dict):
            # Support wrapper objects like {"data": [...]} or single record
            list_key = next((k for k, v in parsed.items() if isinstance(v, list)), None)
            if list_key:
                df = pd.json_normalize(parsed[list_key])
            else:
                df = pd.json_normalize([parsed])
        else:
            raise ValueError("JSON root must be an array or object.")
    except json.JSONDecodeError:
        # Try JSON Lines
        df = pd.read_json(io.StringIO(text), lines=True)
    if max_rows is not None:
        df = df.head(max_rows)
    return df


def load_dataframe_from_file(
    path: Path,
    file_format: str,
    sheet_name: Optional[str] = None,
    delimiter: Optional[str] = None,
    encoding: Optional[str] = None,
    has_header: bool = True,
    type_overrides: Optional[dict[str, str]] = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Load full file into a DataFrame using chunked reads for large CSVs."""
    meta: dict[str, Any] = {"file_format": file_format}
    if file_format == "csv":
        raw = path.read_bytes()[:65536]
        enc = encoding or detect_encoding(raw)
        delim = delimiter or detect_delimiter(raw.decode(enc, errors="replace"))
        meta.update({"encoding": enc, "delimiter": delim})
        chunks = []
        for chunk in pd.read_csv(
            path,
            sep=delim,
            encoding=enc,
            encoding_errors="replace",
            header=0 if has_header else None,
            chunksize=100_000,
            low_memory=False,
        ):
            chunks.append(chunk)
        df = pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame()
    elif file_format in ("xlsx", "xls"):
        sheets = list_excel_sheets(path, file_format)
        chosen = sheet_name if sheet_name in sheets else (sheets[0] if sheets else 0)
        meta.update({"sheets": sheets, "selected_sheet": chosen})
        df = pd.read_excel(
            path,
            sheet_name=chosen,
            header=0 if has_header else None,
            engine="openpyxl" if file_format == "xlsx" else "xlrd",
        )
    elif file_format == "json":
        df = _read_json_df(path)
    elif file_format == "parquet":
        df = pd.read_parquet(path)
    else:
        raise ValueError(f"Unsupported file format: {file_format}")

    if not has_header:
        df.columns = [f"column_{i + 1}" for i in range(len(df.columns))]
    else:
        # Ensure unique column names
        seen: dict[str, int] = {}
        new_cols = []
        for i, col in enumerate(df.columns):
            base = str(col).strip() or f"column_{i + 1}"
            if base in seen:
                seen[base] += 1
                new_cols.append(f"{base}_{seen[base]}")
            else:
                seen[base] = 0
                new_cols.append(base)
        df.columns = new_cols

    # Automatic safe coercion of clean currency/pct/numeric strings and ISO dates
    auto_coerced: dict[str, str] = {}
    override_keys = set(type_overrides.keys()) if type_overrides else set()
    for col in df.columns:
        if col in override_keys:
            continue
        s = df[col]
        if not (pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s)):
            continue
        if looks_date_series(s, str(col), min_ratio=0.85):
            parsed = pd.to_datetime(s, errors="coerce", format="mixed")
            if parsed.notna().sum() >= 3:
                df[col] = parsed
                auto_coerced[col] = "datetime"
        elif looks_numeric_series(s, min_ratio=0.85):
            cleaned = s.astype(str).str.strip().str.replace(r"[\$€£₹,%\s]", "", regex=True)
            cleaned = cleaned.replace({"": None, "nan": None, "None": None, "NA": None, "N/A": None})
            nums = pd.to_numeric(cleaned, errors="coerce")
            non_null = nums.dropna()
            if len(non_null) >= 3:
                if bool((non_null % 1 == 0).all()) and not s.astype(str).str.contains(r"[\$€£₹%]", regex=True).any():
                    df[col] = nums.astype("Int64" if nums.isna().any() else "int64")
                    auto_coerced[col] = "integer"
                else:
                    df[col] = nums.astype("float64")
                    auto_coerced[col] = "float"
    if auto_coerced:
        meta["auto_coerced_columns"] = auto_coerced

    if type_overrides:
        for col, target_type in type_overrides.items():
            if col not in df.columns:
                continue
            try:
                if target_type == "integer":
                    df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")
                elif target_type == "float":
                    df[col] = pd.to_numeric(df[col], errors="coerce")
                elif target_type == "datetime":
                    df[col] = pd.to_datetime(df[col], errors="coerce")
                elif target_type == "boolean":
                    df[col] = df[col].map(
                        lambda v: True if str(v).strip().lower() in ("true", "1", "yes", "y", "t")
                        else (False if str(v).strip().lower() in ("false", "0", "no", "n", "f") else None)
                    )
                elif target_type == "string":
                    df[col] = df[col].astype("string")
            except Exception:
                pass

    return df, meta


def ingest_to_parquet(
    df: pd.DataFrame,
    output_parquet_path: Path,
) -> dict[str, Any]:
    write_parquet(df, output_parquet_path)
    return {
        "row_count": int(len(df)),
        "column_count": int(len(df.columns)),
    }


def merge_dataframes_flexible(dfs: list[pd.DataFrame], source_names: list[str]) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Combine multiple CSV/table files, handling inconsistent column structures safely."""
    all_cols = []
    for d in dfs:
        for c in d.columns:
            if c not in all_cols:
                all_cols.append(c)
    schema_mismatch = any(list(d.columns) != all_cols for d in dfs)
    aligned = []
    for d, sname in zip(dfs, source_names):
        copy = d.copy()
        for c in all_cols:
            if c not in copy.columns:
                copy[c] = None
        copy = copy[all_cols]
        copy["_source_file"] = sname
        aligned.append(copy)
    combined = pd.concat(aligned, ignore_index=True) if aligned else pd.DataFrame()
    return combined, {
        "files_merged": len(dfs),
        "schema_mismatch": schema_mismatch,
        "total_columns": len(combined.columns),
    }
