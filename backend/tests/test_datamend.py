"""End-to-end pytest suite covering DataMend engines, security, SQL, quality, cleaning, and REST APIs."""
from __future__ import annotations

import io
import os
import sys
from pathlib import Path

import pandas as pd
import pytest

os.environ["APP_ENV"] = "test"
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from app.engine.cleaner import apply_operation, detect_issues, preview_operation  # noqa: E402
from app.engine.ingestion import validate_file_signature  # noqa: E402
from app.engine.profiler import profile_dataset  # noqa: E402
from app.engine.quality import detect_schema_drift, run_quality_assessment  # noqa: E402
from app.engine.sandbox import evaluate_expression  # noqa: E402
from app.engine.sql_engine import execute_duckdb_query, validate_readonly_sql  # noqa: E402
from app.engine.stats import correlation_analysis, descriptive_statistics, pareto_abc_analysis  # noqa: E402
from app.main import app  # noqa: E402


def _sample_df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "order_id": ["A1", "A2", "A3", "A4", "A4", "A5", "A6", "A7", "A8", "A9"],
            "city": ["  new york ", "New York", "Chicago", "Austin", "Austin", "Chicago", "Boston", "Seattle", "Austin", "Boston"],
            "revenue": [100.0, 200.0, None, 150.0, 150.0, 300.0, 220.0, 180.0, 5000.0, 190.0],
            "cost": [60.0, 110.0, 80.0, 90.0, 90.0, 160.0, 120.0, 100.0, 300.0, 110.0],
            "rating": [5, 4, 3, 2, 2, 6, 4, 5, 3, 4],
            "email": ["a@b.com", "c@d.com", "e@f.com", "g@h.com", "g@h.com", "i@j.com", "k@l.com", "m@n.com", "o@p.com", "q@r.com"],
        }
    )


def test_file_signature_validation():
    assert validate_file_signature("data.csv", b"a,b,c\n1,2,3") == "csv"
    assert validate_file_signature("data.json", b'[{"a": 1}]') == "json"
    with pytest.raises(ValueError):
        validate_file_signature("fake.xlsx", b"not a zip file")
    with pytest.raises(ValueError):
        validate_file_signature("bad.csv", b"\x89PNG\r\n\x1a\n")
    with pytest.raises(ValueError):
        validate_file_signature("malware.exe", b"MZ...")


def test_profiling_and_pii_detection():
    prof = profile_dataset(_sample_df())
    assert prof["total_rows"] == 10
    assert prof["duplicate_rows"] == 1
    assert prof["missing_cells"] == 1
    assert "email" in prof["pii_columns"]
    assert 0 < prof["overall_quality_score"] < 100


def test_automated_issue_detection_and_cleaning():
    df = _sample_df()
    issues = detect_issues(df)
    categories = {i["category"] for i in issues}
    assert "duplicates" in categories
    assert "missing_values" in categories
    assert "text" in categories

    dedup, stats = apply_operation(df, "remove_duplicates", {"keep": "first"})
    assert len(dedup) == 9
    assert stats["rows_affected"] == 1
    # Original df remains immutable
    assert len(df) == 10

    filled, _ = apply_operation(dedup, "fill_missing", {"column": "revenue", "strategy": "median"})
    assert filled["revenue"].isna().sum() == 0

    trimmed, _ = apply_operation(filled, "trim_text", {"column": "city", "collapse_spaces": True})
    assert trimmed["city"].iloc[0] == "new york"


def test_numeric_imputation_safeguards():
    df = pd.DataFrame(
        {
            "customerID": ["7590-VHVEG", "5575-GNVDE", "3668-QPYBK", "7795-CFOCW"],
            "charges": [29.85, 56.95, None, 42.30],
            "tenure": [1, 34, 2, 45],
        }
    )

    # Non-numeric columns must reject mean/median without corrupting values
    with pytest.raises(ValueError, match="non-numeric"):
        apply_operation(df, "fill_missing", {"column": "customerID", "strategy": "median"})
    with pytest.raises(ValueError, match="non-numeric"):
        apply_operation(df, "fill_missing", {"column": "customerID", "strategy": "mean"})
    assert df["customerID"].isna().sum() == 0
    assert df["customerID"].iloc[0] == "7590-VHVEG"

    # Numeric column with 0 missing values is a safe no-op
    same_df, noop_stats = apply_operation(df, "fill_missing", {"column": "tenure", "strategy": "median"})
    assert noop_stats["no_op"] is True
    assert noop_stats["rows_affected"] == 0
    assert "No missing values" in noop_stats["message"]
    assert list(same_df["tenure"]) == [1, 34, 2, 45]

    # Numeric column with missing values fills ONLY missing cells
    imputed, imp_stats = apply_operation(df, "fill_missing", {"column": "charges", "strategy": "median"})
    assert imp_stats["no_op"] is False
    assert imp_stats["rows_affected"] == 1
    assert imputed["charges"].iloc[0] == 29.85
    assert imputed["charges"].iloc[1] == 56.95
    assert imputed["charges"].iloc[2] == 42.30
    assert imputed["charges"].iloc[3] == 42.30


def test_outlier_capping_bounds_integer_and_preview():
    # Non-negative integer column far to the right with an extreme outlier at row index 10
    df = pd.DataFrame(
        {
            "id": [f"R-{i}" for i in range(12)],
            "col_a": ["x"] * 12,
            "col_b": ["y"] * 12,
            "TestConducted": [100, 120, 150, 200, 250, 300, 500, 900, 1500, 5000, 500000, 2000],
        }
    )
    prev = preview_operation(df, "cap_outliers", {"column": "TestConducted", "method": "iqr"})
    stats = prev["stats"]
    # Lower bound clamped to 0 (non-negative), upper bound rounded to int
    assert "[-" not in stats["summary"]
    assert "[0," in stats["summary"]
    assert "." not in stats["summary"]
    # Only the affected row(s) are returned in preview
    assert prev["showing_affected_only"] is True
    assert stats["rows_affected"] >= 1
    assert any(r["id"] == "R-10" for r in prev["before_rows"])
    # Target column pinned right after ID column
    assert prev["before_columns"][:2] == ["id", "TestConducted"]
    assert prev["after_columns"][:2] == ["id", "TestConducted"]
    # Changed cell tracked
    assert "TestConducted" in prev["changed_cells"][0]

    # Integer dtype preserved on actual apply
    capped, _ = apply_operation(df, "cap_outliers", {"column": "TestConducted", "method": "iqr"})
    assert pd.api.types.is_integer_dtype(capped["TestConducted"])
    assert int(capped["TestConducted"].min()) >= 0


def test_sandbox_expression_security():
    df = _sample_df().fillna(0)
    res = evaluate_expression(df, "revenue - cost")
    assert res.iloc[0] == 40.0
    with pytest.raises(ValueError):
        evaluate_expression(df, "__import__('os').system('echo hacked')")


def test_quality_rules_and_schema_drift():
    df = _sample_df()
    rules = [
        {"id": "r1", "name": "Unique ID", "dimension": "uniqueness", "rule_type": "unique", "column_name": "order_id", "config_json": {}, "enabled": True},
        {"id": "r2", "name": "Rating 1..5", "dimension": "validity", "rule_type": "range", "column_name": "rating", "config_json": {"min": 1, "max": 5}, "enabled": True},
    ]
    res = run_quality_assessment(df, rules)
    assert res["rules_total"] == 2
    assert res["rules_failed"] == 2
    drift = detect_schema_drift(
        [{"name": "a", "logical_type": "integer"}, {"name": "b", "logical_type": "string"}],
        [{"name": "a", "logical_type": "float"}, {"name": "c", "logical_type": "string"}],
    )
    assert drift["has_drift"] is True
    assert drift["added_columns"] == ["c"]
    assert drift["removed_columns"] == ["b"]
    assert len(drift["type_changes"]) == 1

    # Numeric Range with empty bounds skips cleanly (no false "outside [-inf, +inf]")
    empty_bounds_res = run_quality_assessment(
        df,
        [{"id": "r3", "name": "Empty Range", "dimension": "validity", "rule_type": "range", "column_name": "order_id", "config_json": {}, "enabled": True}],
    )
    assert empty_bounds_res["details"][0]["passed"] is True
    assert empty_bounds_res["details"][0]["skipped"] is True
    assert "skipped" in empty_bounds_res["details"][0]["message"].lower()

    # Numeric Range targeting a non-numeric string column skips cleanly instead of failing all rows
    non_num_res = run_quality_assessment(
        df,
        [{"id": "r4", "name": "Bad String Range", "dimension": "validity", "rule_type": "range", "column_name": "order_id", "config_json": {"min": 1, "max": 10}, "enabled": True}],
    )
    assert non_num_res["details"][0]["passed"] is True
    assert non_num_res["details"][0]["skipped"] is True
    assert "non-numeric" in non_num_res["details"][0]["message"].lower()


def test_statistical_and_pareto_engines():
    df = _sample_df().dropna(subset=["revenue"])
    desc = descriptive_statistics(df, ["revenue", "cost"])
    assert len(desc["columns"]) == 2
    corr = correlation_analysis(df, ["revenue", "cost"])
    assert len(corr["matrix"]) == 4
    pareto = pareto_abc_analysis(df, "city", "revenue")
    assert pareto["items"][0]["abc_class"] == "A"


def test_sql_readonly_security_and_execution(tmp_path: Path):
    pq_path = tmp_path / "sales.parquet"
    _sample_df().to_parquet(pq_path, index=False)
    res = execute_duckdb_query('SELECT city, COUNT(*) AS cnt FROM sales GROUP BY city ORDER BY cnt DESC', [("sales", pq_path)])
    assert res["row_count"] > 0
    assert "duration_ms" in res
    with pytest.raises(ValueError):
        validate_readonly_sql("DROP TABLE sales")
    with pytest.raises(ValueError):
        validate_readonly_sql("SELECT * FROM read_csv('/etc/passwd')")
    with pytest.raises(ValueError):
        validate_readonly_sql("SELECT 1; DROP TABLE sales")


def test_kpi_nunique_on_strings_and_slug_cleanup():
    from app.engine.recommender import query_chart_data
    from app.engine.utils import logical_dtype, sanitize_identifier, strip_known_extensions

    # Double extension & SQL slug cleanup
    assert strip_known_extensions("Inventory Management - InventoryData.csv.xlsx") == "Inventory Management - InventoryData"
    assert sanitize_identifier("Inventory__Data.csv.xlsx") == "inventory_data"

    # Currency / pct / ISO date type inference
    assert logical_dtype(pd.Series(["$1,200.50", "$45.00", "$98.25", "$500.00"])) == "float"
    assert logical_dtype(pd.Series(["95.5%", "88.0%", "91.2%", "100%"])) == "float"
    assert logical_dtype(pd.Series(["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-04"])) == "datetime"

    # NUNIQUE KPI on categorical/string column MUST return real count (never 0)
    df = pd.DataFrame({"STATE": ["CA", "NY", "TX", "CA", "NY", None]})
    res = query_chart_data(df, chart_type="kpi", y_column="STATE", aggregation="nunique")
    assert res["kpi_value"] == 3


def test_end_to_end_api_workflow():
    with TestClient(app) as client:
        # Health
        h = client.get("/health")
        assert h.status_code == 200

        # Login with seeded demo user
        login = client.post("/api/v1/auth/login", json={"email": "demo@datamend.io", "password": "DataMend2026!"})
        assert login.status_code == 200
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Unauthorized access blocked
        assert client.get("/api/v1/datasets").status_code == 401

        # Upload real CSV
        csv_bytes = b"id,region,sales,cost\n1,North,500,300\n2,South,700,400\n2,South,700,400\n3,North,,200\n4,East,900,500\n"
        up = client.post(
            "/api/v1/datasets/upload",
            headers=headers,
            files={"file": ("test_sales.csv", io.BytesIO(csv_bytes), "text/csv")},
            data={"name": "Pytest Sales"},
        )
        assert up.status_code == 201
        ds_id = up.json()["id"]
        assert up.json()["row_count"] == 5

        # Profile
        prof = client.get(f"/api/v1/profiling/{ds_id}/profile", headers=headers)
        assert prof.status_code == 200
        assert prof.json()["profile"]["duplicate_rows"] == 1

        # Apply dedup -> version 2, then undo -> version 1, then redo -> version 2
        cleaned = client.post(f"/api/v1/cleaning/{ds_id}/apply", headers=headers, json={"op_type": "remove_duplicates", "params": {"keep": "first"}})
        assert cleaned.status_code == 200
        assert cleaned.json()["row_count"] == 4
        assert cleaned.json()["version"] == 2

        undone = client.post(f"/api/v1/cleaning/{ds_id}/undo", headers=headers)
        assert undone.status_code == 200
        assert undone.json()["current_version"] == 1
        assert undone.json()["row_count"] == 5

        redone = client.post(f"/api/v1/cleaning/{ds_id}/redo", headers=headers)
        assert redone.status_code == 200
        assert redone.json()["current_version"] == 2

        # Reject median imputation on non-numeric column via API
        bad_imp = client.post(
            f"/api/v1/cleaning/{ds_id}/preview",
            headers=headers,
            json={"op_type": "fill_missing", "params": {"column": "region", "strategy": "median"}},
        )
        assert bad_imp.status_code == 400
        assert "non-numeric" in bad_imp.json()["detail"].lower()

        # Safe no-op when numeric column has 0 missing values (does NOT bump version)
        noop_imp = client.post(
            f"/api/v1/cleaning/{ds_id}/apply",
            headers=headers,
            json={"op_type": "fill_missing", "params": {"column": "cost", "strategy": "median"}},
        )
        assert noop_imp.status_code == 200
        assert noop_imp.json()["no_op"] is True
        assert noop_imp.json()["version"] == 2

        # In-dataset search (all columns & column-specific)
        srch_all = client.get(f"/api/v1/datasets/{ds_id}/rows?search=north", headers=headers)
        assert srch_all.status_code == 200
        assert srch_all.json()["total_rows"] == 2
        assert srch_all.json()["unfiltered_total"] == 4

        srch_col = client.get(f"/api/v1/datasets/{ds_id}/rows?search=east&search_column=region", headers=headers)
        assert srch_col.status_code == 200
        assert srch_col.json()["total_rows"] == 1
        assert srch_col.json()["rows"][0]["region"] == "East"

        # Regex metacharacters handled safely
        srch_lit = client.get(f"/api/v1/datasets/{ds_id}/rows?search=a(b", headers=headers)
        assert srch_lit.status_code == 200
        assert srch_lit.json()["total_rows"] == 0

        # SQL query on uploaded dataset
        sql_res = client.post("/api/v1/sql/execute", headers=headers, json={"query": 'SELECT region, COUNT(*) AS n FROM pytest_sales GROUP BY region'})
        assert sql_res.status_code == 200
        assert sql_res.json()["row_count"] == 3

        # Chart query
        chart = client.post(f"/api/v1/charts/{ds_id}/query", headers=headers, json={"chart_type": "bar", "x_column": "region", "y_column": "sales", "aggregation": "sum"})
        assert chart.status_code == 200
        assert len(chart.json()["categories"]) == 3

        # AI assistant (real SQL execution)
        ai = client.post("/api/v1/ai/ask", headers=headers, json={"dataset_id": ds_id, "question": "Top 2 region by sales"})
        assert ai.status_code == 200
        assert ai.json()["sql"] is not None

        # Auto-Generate Dashboard (ignores ID column, persists KPIs + charts + table, evaluates live)
        dash = client.post("/api/v1/dashboards", headers=headers, json={"name": "Auto Test Dash"})
        assert dash.status_code == 201
        dash_id = dash.json()["id"]
        ag = client.post(
            f"/api/v1/dashboards/{dash_id}/auto-generate",
            headers=headers,
            json={"dataset_id": ds_id, "mode": "replace"},
        )
        assert ag.status_code == 200
        summary = ag.json()["summary"]
        assert summary["widgets_created"] >= 5
        assert summary["primary_numeric"] != "id"
        assert summary["bar_category"] == "region"
        qd = client.post(
            f"/api/v1/dashboards/{dash_id}/query-data",
            headers=headers,
            json={"page_id": ag.json()["page_id"], "global_filters": []},
        )
        assert qd.status_code == 200
        widgets_res = qd.json()["widgets"]
        assert all("error" not in v for v in widgets_res.values())
        assert any(v.get("unit") == "%" for v in widgets_res.values())

        # Generating a second page must produce DIFFERENT insights & chart types (not duplicate page 1)
        ag2 = client.post(
            f"/api/v1/dashboards/{dash_id}/auto-generate",
            headers=headers,
            json={"dataset_id": ds_id, "mode": "new_page"},
        )
        assert ag2.status_code == 200
        assert ag2.json()["summary"]["theme"] != ag.json()["summary"]["theme"]
        p1_charts = {w["chart_type"] for w in ag2.json()["dashboard"]["pages"][0]["widgets"]}
        p2_charts = {w["chart_type"] for w in ag2.json()["dashboard"]["pages"][1]["widgets"]}
        assert p1_charts != p2_charts
        client.delete(f"/api/v1/dashboards/{dash_id}", headers=headers)

        # Cleanup uploaded test dataset
        dele = client.delete(f"/api/v1/datasets/{ds_id}", headers=headers)
        assert dele.status_code == 200
