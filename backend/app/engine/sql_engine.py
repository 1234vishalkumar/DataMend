"""Sandboxed read-only DuckDB analytical SQL engine over authorized Parquet files."""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

import duckdb

from app.core.config import get_settings
from app.engine.utils import safe_scalar

FORBIDDEN_SQL_PATTERNS = re.compile(
    r"\b(DROP|DELETE|INSERT|UPDATE|ALTER|CREATE|TRUNCATE|ATTACH|DETACH|COPY|EXPORT|IMPORT|PRAGMA|INSTALL|LOAD|CALL|SET)\b",
    re.IGNORECASE,
)

# Prevent DuckDB from reading arbitrary host files via read_csv/read_parquet/httpfs
FORBIDDEN_FILE_FUNCS = re.compile(
    r"\b(read_csv|read_csv_auto|read_parquet|read_json|read_json_auto|parquet_scan|csv_scan|sqlite_scan|postgres_scan|glob)\s*\(",
    re.IGNORECASE,
)


def validate_readonly_sql(query: str) -> str:
    """Validate that a SQL query is strictly read-only SELECT / WITH / EXPLAIN / DESCRIBE."""
    cleaned = query.strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("SQL query cannot be empty.")
    if len(cleaned) > 20_000:
        raise ValueError("SQL query exceeds maximum allowed length.")
    # Strip SQL comments before keyword check
    no_comments = re.sub(r"--[^\n]*", " ", cleaned)
    no_comments = re.sub(r"/\*.*?\*/", " ", no_comments, flags=re.DOTALL)
    # Strip single-quoted string literals so keywords inside strings don't false-positive
    no_strings = re.sub(r"'(?:''|[^'])*'", "''", no_comments)
    if ";" in no_strings:
        raise ValueError("Multiple SQL statements are not allowed in a single query.")
    first_token = no_strings.strip().split()[0].upper() if no_strings.strip() else ""
    if first_token not in ("SELECT", "WITH", "DESCRIBE", "SHOW", "SUMMARIZE", "EXPLAIN"):
        raise ValueError("Only read-only SELECT, WITH (CTE), DESCRIBE, SHOW, or SUMMARIZE queries are allowed.")
    if FORBIDDEN_SQL_PATTERNS.search(no_strings):
        raise ValueError("Query contains disallowed write/admin SQL keyword. SQL workspace is read-only.")
    if FORBIDDEN_FILE_FUNCS.search(no_strings):
        raise ValueError("Direct filesystem/network scan functions are disabled for security.")
    return cleaned


def execute_duckdb_query(
    query: str,
    datasets: list[tuple[str, Path]],
    saved_views: Optional[list[tuple[str, str]]] = None,
    max_rows: Optional[int] = None,
) -> dict[str, Any]:
    """Execute a read-only SQL query against an ephemeral in-memory DuckDB instance.

    datasets: list of (table_alias, parquet_path) authorized for the current user.
    """
    settings = get_settings()
    row_cap = min(max_rows or settings.SQL_MAX_ROWS, settings.SQL_MAX_ROWS)
    safe_sql = validate_readonly_sql(query)

    conn = duckdb.connect(database=":memory:")
    start = time.perf_counter()
    try:
        conn.execute("SET enable_external_access = false")
        conn.execute("SET threads = 4")
        # Register each authorized Parquet dataset as a view (temporarily enabling read via python Arrow table)
        import pyarrow.parquet as pq

        for alias, parquet_path in datasets:
            if parquet_path.exists():
                tbl = pq.read_table(parquet_path)
                conn.register(alias, tbl)

        if saved_views:
            for vname, vquery in saved_views:
                try:
                    safe_vq = validate_readonly_sql(vquery)
                    conn.execute(f'CREATE OR REPLACE VIEW "{vname}" AS {safe_vq}')
                except Exception:
                    pass

        # Execute with row limit wrapper if it's a SELECT/WITH query
        first_tok = safe_sql.split()[0].upper()
        exec_sql = f"SELECT * FROM ({safe_sql}) AS _dm_q LIMIT {row_cap + 1}" if first_tok in ("SELECT", "WITH") else safe_sql
        cursor = conn.execute(exec_sql)
        cols = [d[0] for d in cursor.description] if cursor.description else []
        rows_raw = cursor.fetchall()
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        truncated = len(rows_raw) > row_cap
        if truncated:
            rows_raw = rows_raw[:row_cap]
        rows = [
            {col: safe_scalar(val) for col, val in zip(cols, row)}
            for row in rows_raw
        ]
        return {
            "columns": cols,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
            "duration_ms": duration_ms,
            "executed_sql": safe_sql,
        }
    finally:
        conn.close()


from typing import Optional  # noqa: E402
