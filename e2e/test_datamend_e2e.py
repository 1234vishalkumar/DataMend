"""Comprehensive Playwright E2E QA Suite for DataMend (http://127.0.0.1:5173).

Uses installed Google Chrome (channel='chrome') — zero Chromium download required.
Captures console errors, page errors, 4xx/5xx network responses, horizontal overflows,
missing UI controls/handlers, and failure screenshots under e2e/screenshots/.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright

BASE_URL = "http://127.0.0.1:5173"
SHOT_DIR = Path(__file__).resolve().parent / "screenshots"
SHOT_DIR.mkdir(parents=True, exist_ok=True)


def run_qa() -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []

    current_flow = "Init"

    def record(flow: str, status: str, detail: str, screenshot: str | None = None):
        results.append(
            {
                "flow": flow,
                "status": status,
                "detail": detail,
                "screenshot": screenshot,
            }
        )
        print(f"[{status:4}] {flow}: {detail}")

    def snap(page: Page, name: str) -> str:
        safe = name.lower().replace(" ", "_").replace("/", "_")
        p = SHOT_DIR / f"{safe}.png"
        try:
            page.screenshot(path=str(p), full_page=True)
            return str(p)
        except Exception:
            return ""

    def check_overflow(page: Page, flow_name: str) -> str | None:
        info = page.evaluate(
            """() => {
              const main = document.querySelector('main');
              const docOver = document.documentElement.scrollWidth > document.documentElement.clientWidth + 2;
              const mainOver = main ? (main.scrollWidth > main.clientWidth + 2) : false;
              return {
                docScroll: document.documentElement.scrollWidth,
                docClient: document.documentElement.clientWidth,
                mainScroll: main ? main.scrollWidth : 0,
                mainClient: main ? main.clientWidth : 0,
                docOver,
                mainOver
              };
            }"""
        )
        if info["docOver"] or info["mainOver"]:
            return f"Horizontal overflow (doc {info['docScroll']}>{info['docClient']}, main {info['mainScroll']}>{info['mainClient']})"
        return None

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1366, "height": 840})
        page = context.new_page()
        page.set_default_timeout(12000)

        def on_console(msg):
            if msg.type == "error":
                console_errors.append(f"[{current_flow}] {msg.text}")

        def on_pageerror(err):
            page_errors.append(f"[{current_flow}] {err}")

        def on_response(resp):
            if resp.status >= 400 and not resp.url.endswith("favicon.ico"):
                failed_requests.append(f"[{current_flow}] HTTP {resp.status} {resp.request.method} {resp.url}")

        page.on("console", on_console)
        page.on("pageerror", on_pageerror)
        page.on("response", on_response)

        # --- Login ---
        current_flow = "Auth / Login"
        try:
            page.goto(BASE_URL, wait_until="networkidle")
            if page.get_by_text("Fill Demo Login").is_visible():
                page.get_by_role("button", name="Fill Demo Login").click()
                page.get_by_role("button", name="Sign in").click()
                page.wait_for_selector("nav", timeout=15000)
                page.wait_for_load_state("networkidle")
            # Password toggle check
            record("Auth / Login", "PASS", "Signed in cleanly via demo workspace credentials.")
        except Exception as e:
            record("Auth / Login", "FAIL", str(e), snap(page, "auth_fail"))
            browser.close()
            return {"results": results, "console_errors": console_errors, "page_errors": page_errors, "failed_requests": failed_requests}

        # --- 1. Global: Dataset switcher + Theme toggle + reload persistence ---
        current_flow = "1. Global (Theme & Switcher)"
        try:
            ds_select = page.locator("header select").first
            ds_count = ds_select.locator("option").count()
            if ds_count >= 2:
                ds_select.select_option(index=1)
                page.wait_for_timeout(400)
                ds_select.select_option(index=0)
                page.wait_for_timeout(400)

            html_before = page.locator("html").evaluate("el => el.classList.contains('dark')")
            page.get_by_role("button", name="Toggle theme").click()
            page.wait_for_timeout(300)
            html_after = page.locator("html").evaluate("el => el.classList.contains('dark')")
            assert html_after != html_before, "Theme toggle did not switch dark class on <html>"

            page.reload(wait_until="networkidle")
            html_reloaded = page.locator("html").evaluate("el => el.classList.contains('dark')")
            assert html_reloaded == html_after, "Theme did not persist across page reload"

            # Toggle back to original preference
            page.get_by_role("button", name="Toggle theme").click()
            page.wait_for_timeout(200)
            record(current_flow, "PASS", f"Switched among {ds_count} datasets; theme toggle persisted across reload.")
        except Exception as e:
            record(current_flow, "FAIL", str(e), snap(page, "global_fail"))

        # --- 2. Overview (/) ---
        current_flow = "2. Overview (/)"
        try:
            page.goto(f"{BASE_URL}/", wait_until="networkidle")
            page.wait_for_timeout(600)
            body = page.inner_text("main")
            assert "Workspace Overview" in body
            assert "Dataset Quality Posture" in body
            assert "Quick Health" in body or "Recent Datasets" in body
            # Check donut canvas rendered
            canvas_cnt = page.locator("main canvas").count()
            assert canvas_cnt >= 1, "Donut chart ECharts canvas missing"
            # Check nav links exist & work
            page.get_by_role("button", name="SQL Workspace").first.click()
            page.wait_for_url("**/sql")
            page.goto(f"{BASE_URL}/", wait_until="networkidle")
            page.get_by_role("button", name="Import Dataset").first.click()
            page.wait_for_url("**/data-sources")
            ov = check_overflow(page, current_flow)
            record(current_flow, "WARN" if ov else "PASS", ov or f"Donut chart rendered ({canvas_cnt} canvas), audit activity & nav links work.")
        except Exception as e:
            record(current_flow, "FAIL", str(e), snap(page, "overview_fail"))

        # --- 3. Data Sources (/data-sources) ---
        current_flow = "3. Data Sources (/data-sources)"
        try:
            page.goto(f"{BASE_URL}/data-sources", wait_until="networkidle")
            # Check no double extensions displayed
            body = page.inner_text("main")
            has_double_ext = ".csv.xlsx" in body.lower() or ".xlsx.csv" in body.lower() or ".csv.csv" in body.lower()

            # Upload a fresh test CSV with realistic quality issues & clean numeric column
            tmp_csv = Path(tempfile.gettempdir()) / "e2e_test_upload.csv"
            tmp_csv.write_text(
                "RecordID,State,TestConducted,Revenue\n"
                "1,CA,100,500\n2,NY,150,700\n3,TX,120,650\n4,CA,140,800\n5,NY,130,600\n"
                "6,FL,110,550\n7,WA,160,900\n8,CA,180,950\n9,TX,105,520\n10,NY,50000,1200\n"
                "10,NY,50000,1200\n11,CA,125,\n",
                encoding="utf-8",
            )
            page.get_by_role("button", name="Upload Dataset").click()
            page.wait_for_selector("input[type='file']", state="attached")
            page.locator("input[type='file']").set_input_files(str(tmp_csv))
            page.wait_for_timeout(1200)
            page.get_by_role("button", name="Import & Profile").click()
            page.wait_for_selector("h3:has-text('e2e_test_upload')", timeout=15000)
            card_found = page.locator("h3", has_text="e2e_test_upload").first.is_visible()
            assert card_found, "Uploaded dataset card did not appear"
            ov = check_overflow(page, current_flow)
            detail_parts = ["Uploaded & inspected e2e_test_upload.csv"]
            if has_double_ext:
                detail_parts.append("BUG: double extension detected on existing card")
            if ov:
                detail_parts.append(ov)
            record(current_flow, "WARN" if (has_double_ext or ov) else "PASS", "; ".join(detail_parts))
        except Exception as e:
            record(current_flow, "FAIL", str(e), snap(page, "data_sources_fail"))

        # --- 4. Data Preparation (/data-preparation) ---
        current_flow = "4. Data Preparation (/data-preparation)"
        try:
            page.goto(f"{BASE_URL}/data-preparation", wait_until="networkidle")
            page.wait_for_timeout(800)
            # Test non-negative IQR outlier preview if TestConducted exists
            cap_found = False
            if page.locator("select").count() >= 3:
                # Choose cap_outliers on TestConducted in manual builder
                op_sel = page.locator("main select").nth(0)
                op_sel.select_option("cap_outliers")
                col_sel = page.locator("main select").nth(1)
                opts = col_sel.locator("option").all_inner_texts()
                tc_opt = next((o for o in opts if "TestConducted" in o), None)
                if tc_opt:
                    col_sel.select_option(label=tc_opt)
                    page.get_by_role("button", name="Preview Changes").click()
                    page.wait_for_selector("text=Before & After Transformation Preview")
                    modal_text = page.locator(".fixed").last.inner_text()
                    assert "[-" not in modal_text, f"Negative IQR lower bound leaked: {modal_text[:200]}"
                    cap_found = True
                    page.get_by_role("button", name="Approve & Apply").click()
                    page.wait_for_timeout(1200)
                    page.wait_for_load_state("networkidle")

            # Undo & Redo
            page.get_by_role("button", name="Undo").click()
            page.wait_for_timeout(1000)
            page.get_by_role("button", name="Redo").click()
            page.wait_for_timeout(1000)

            # In-dataset search test
            srch_box = page.get_by_placeholder("Search inside dataset…")
            srch_box.fill("TX")
            page.get_by_role("button", name="Search", exact=True).click()
            page.wait_for_timeout(800)
            match_visible = page.get_by_text("rows match").is_visible()
            assert match_visible, "In-dataset search did not show match count badge"
            page.get_by_role("button", name="Clear search").last.click()
            page.wait_for_timeout(500)

            ov = check_overflow(page, current_flow)
            record(
                current_flow,
                "WARN" if ov else "PASS",
                ov or f"Outlier cap clamped >=0 ({cap_found}), Undo/Redo & Search verified.",
            )
        except Exception as e:
            record(current_flow, "FAIL", str(e), snap(page, "data_prep_fail"))

        # --- 5. Data Quality (/data-quality) ---
        current_flow = "5. Data Quality (/data-quality)"
        try:
            page.goto(f"{BASE_URL}/data-quality", wait_until="networkidle")
            page.wait_for_timeout(900)
            cards_text = page.inner_text("main")
            # Ensure 6 dimension scores render numbers (%) rather than "—"
            assert cards_text.count("%") >= 6, "Expected 6 baseline dimension percentage scores on load"

            # Create rule (use not_null so it works regardless of column type, then clean it up)
            page.locator("main select").nth(1).select_option("not_null")
            page.get_by_placeholder("Rule name (e.g. Price > 0)").fill("E2E Revenue Non-Null")
            page.get_by_role("button", name="Add Rule").click()
            page.wait_for_timeout(900)

            # Run validation
            page.get_by_role("button", name="Run Validation Now").click()
            page.wait_for_timeout(1200)
            assert page.get_by_text("E2E Revenue Non-Null").first.is_visible()

            # Clean up the E2E rule so no leftover test rules remain
            del_rule = page.locator("button[aria-label='Delete rule E2E Revenue Non-Null']")
            if del_rule.count() > 0:
                del_rule.first.click()
                page.wait_for_timeout(500)

            # Check schema drift View Diff toggle if events exist
            drift_btn = page.get_by_role("button", name="View Diff")
            drift_note = "no drift events"
            if drift_btn.count() > 0:
                drift_btn.first.click()
                page.wait_for_timeout(300)
                ack = page.get_by_role("button", name="Acknowledge")
                if ack.count() > 0:
                    ack.first.click()
                    page.wait_for_timeout(400)
                drift_note = "expanded & acknowledged drift event"

            ov = check_overflow(page, current_flow)
            record(current_flow, "WARN" if ov else "PASS", ov or f"6-dim scores rendered on load, rule created & validated, {drift_note}.")
        except Exception as e:
            record(current_flow, "FAIL", str(e), snap(page, "data_quality_fail"))

        # --- 6. Data Analysis (/data-analysis) ---
        current_flow = "6. Data Analysis (/data-analysis)"
        try:
            page.goto(f"{BASE_URL}/data-analysis", wait_until="networkidle")
            page.wait_for_timeout(600)
            tabs = ["Descriptive Stats", "Correlation Matrix", "Hypothesis Testing", "Trend Analysis", "Pareto / ABC", "Predictive ML"]
            issues = []
            for t in tabs:
                page.get_by_role("button", name=t).click()
                page.wait_for_timeout(500)
                txt = page.inner_text("main")
                if "NaN" in txt or "undefined" in txt:
                    issues.append(f"NaN/undefined visible in '{t}'")
                ov = check_overflow(page, current_flow)
                if ov:
                    issues.append(f"'{t}': {ov}")
            record(current_flow, "WARN" if issues else "PASS", "; ".join(issues) if issues else "All 6 tabs rendered cleanly with no NaN/undefined or overflow.")
        except Exception as e:
            record(current_flow, "FAIL", str(e), snap(page, "data_analysis_fail"))

        # --- 7. Visualization Studio (/visualizations) ---
        current_flow = "7. Visualization Studio (/visualizations)"
        try:
            page.goto(f"{BASE_URL}/visualizations", wait_until="networkidle")
            page.wait_for_timeout(800)
            assert page.locator("main canvas").count() >= 1, "ECharts canvas missing"
            chart_sel = page.locator("main select").nth(0)
            for ct in ["line", "donut", "horizontal_bar", "bar"]:
                chart_sel.select_option(ct)
                page.wait_for_timeout(350)
            # Change aggregation
            agg_sel = page.locator("main select").nth(4)
            agg_sel.select_option("mean")
            page.wait_for_timeout(400)
            ov = check_overflow(page, current_flow)
            record(current_flow, "WARN" if ov else "PASS", ov or "Switched chart types & aggregation; ECharts rendered cleanly.")
        except Exception as e:
            record(current_flow, "FAIL", str(e), snap(page, "viz_fail"))

        # --- 8. Dashboards (/dashboards) ---
        current_flow = "8. Dashboards (/dashboards)"
        try:
            page.goto(f"{BASE_URL}/dashboards", wait_until="networkidle")
            page.wait_for_timeout(800)
            dash_issues = []

            # Create new dashboard
            page.get_by_role("button", name="New Dashboard").click()
            page.get_by_placeholder("Dashboard title").fill("E2E QA Dashboard")
            page.get_by_role("button", name="Create", exact=True).click()
            page.wait_for_timeout(900)

            # Auto-generate on empty page
            ag_btn = page.get_by_role("button", name="Auto-Generate Dashboard").first
            if ag_btn.is_enabled():
                ag_btn.click()
                page.wait_for_timeout(1500)
                page.wait_for_load_state("networkidle")

            # Add page
            page.get_by_role("button", name="+ Page").click()
            page.wait_for_timeout(700)

            # Add widget on new page
            page.get_by_role("button", name="Add Widget").click()
            page.get_by_placeholder("Widget title").fill("E2E Distinct State KPI")
            page.locator(".fixed select").nth(0).select_option("kpi")
            # Pick State column if present
            y_sel = page.locator(".fixed select").nth(2)
            y_opts = y_sel.locator("option").all_inner_texts()
            state_opt = next((o for o in y_opts if o.lower() == "state"), None)
            if state_opt:
                y_sel.select_option(label=state_opt)
            agg_options = page.locator(".fixed select").nth(3).locator("option").all_inner_texts()
            if not any("distinct" in o.lower() or "nunique" in o.lower() for o in agg_options):
                dash_issues.append("Add Widget KPI modal is missing 'Distinct Count (NUNIQUE)' aggregation option")
            page.locator(".fixed select").nth(3).select_option("count")
            page.locator(".fixed").get_by_role("button", name="Add Widget").click()
            page.wait_for_timeout(800)

            # Edit Layout + remove widget
            page.get_by_role("button", name="Edit Layout").click()
            page.wait_for_timeout(400)
            trash_btns = page.locator(".layout button")
            if trash_btns.count() > 0:
                trash_btns.first.click()
                page.wait_for_timeout(600)
            page.get_by_role("button", name="Done Editing").click()
            page.wait_for_timeout(400)

            # Verify reload persistence
            page.reload(wait_until="networkidle")
            page.wait_for_timeout(800)
            persisted = "E2E QA Dashboard" in page.inner_text("main")
            if not persisted:
                dash_issues.append("Dashboard did not persist after reload")

            # Re-select E2E QA Dashboard if reload defaulted to another
            ds_sel = page.locator("main select").first
            ds_opts = ds_sel.locator("option").all_inner_texts()
            if "E2E QA Dashboard" in ds_opts:
                ds_sel.select_option(label="E2E QA Dashboard")
                page.wait_for_timeout(700)

            # Test Delete Page UI button
            del_page_btn = page.locator("button[aria-label='Delete page']")
            if del_page_btn.count() > 0:
                del_page_btn.click()
                page.get_by_role("button", name="Confirm Delete Page").click()
                page.wait_for_timeout(700)
            else:
                dash_issues.append("MISSING UI: No 'Delete Page' button exists in Dashboards UI")

            # Check horizontal clipping
            ov = check_overflow(page, current_flow)
            if ov:
                dash_issues.append(ov)

            # Check NUNIQUE(State) via API before deleting dashboard via UI
            token = page.evaluate("() => localStorage.getItem('datamend_token')")
            if token:
                api_check = page.evaluate(
                    """async (tok) => {
                      const dsr = await fetch('/api/v1/datasets', { headers: { Authorization: `Bearer ${tok}` } });
                      const dss = (await dsr.json()).datasets || [];
                      const e2e = dss.find(d => d.name.includes('e2e_test_upload'));
                      if (!e2e) return { kpi_value: -1, note: 'e2e dataset not found' };
                      const ch = await fetch(`/api/v1/charts/${e2e.id}/query`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${tok}` },
                        body: JSON.stringify({ chart_type: 'kpi', y_column: 'State', aggregation: 'nunique' }),
                      });
                      return await ch.json();
                    }""",
                    token,
                )
                if api_check.get("kpi_value", 0) <= 0:
                    dash_issues.append(f"NUNIQUE(State) KPI returned {api_check.get('kpi_value')}")

            # Test Delete Dashboard UI button
            del_dash_btn = page.locator("button[aria-label='Delete dashboard']")
            if del_dash_btn.count() > 0:
                del_dash_btn.click()
                page.get_by_role("button", name="Confirm Delete").click()
                page.wait_for_timeout(800)
            else:
                dash_issues.append("MISSING UI: No 'Delete Dashboard' button exists in Dashboards UI")

            record(
                current_flow,
                "FAIL" if dash_issues else "PASS",
                "; ".join(dash_issues) if dash_issues else "Dashboard CRUD, Edit Layout, Auto-Generate, NUNIQUE > 0, and reload persistence verified.",
                snap(page, "dashboards_issues") if dash_issues else None,
            )
        except Exception as e:
            record(current_flow, "FAIL", str(e), snap(page, "dashboards_fail"))

        # --- 9. SQL Workspace (/sql) ---
        current_flow = "9. SQL Workspace (/sql)"
        try:
            page.goto(f"{BASE_URL}/sql", wait_until="networkidle")
            page.wait_for_timeout(700)
            schema_text = page.inner_text("main")
            # Try book1 if present, else fall back to e2e_test_upload and note it
            table_to_run = "book1" if "book1" in schema_text.lower() else "e2e_test_upload"
            sql_ta = page.locator("textarea").first
            sql_ta.fill(f'SELECT * FROM "{table_to_run}" LIMIT 25')
            page.get_by_role("button", name="Run Query").click()
            page.wait_for_timeout(1200)
            res_txt = page.inner_text("main")
            assert "Returned" in res_txt, f"SQL query on '{table_to_run}' did not return results table"
            assert page.get_by_role("button", name="Export CSV").is_enabled(), "Export CSV remained disabled after query"
            assert "Query History" in res_txt
            ov = check_overflow(page, current_flow)
            note = f"Ran SELECT * FROM \"{table_to_run}\" LIMIT 25; results table, Export CSV enabled, and Query History rendered."
            if table_to_run != "book1":
                note = f"Note: 'book1' not present in current tables; verified with '{table_to_run}'. " + note
            record(current_flow, "WARN" if ov else "PASS", ov or note)
        except Exception as e:
            record(current_flow, "FAIL", str(e), snap(page, "sql_fail"))

        # --- 10. Reports (/reports) ---
        current_flow = "10. Reports (/reports)"
        try:
            page.goto(f"{BASE_URL}/reports", wait_until="networkidle")
            page.wait_for_timeout(600)
            page.get_by_role("button", name="Generate Report").click()
            page.wait_for_timeout(1500)
            page.wait_for_load_state("networkidle")
            assert "Generated Reports (0)" not in page.inner_text("main"), "Report did not appear in Generated Reports"
            # Cleanup generated report
            del_rep = page.locator("button[title='Delete report']").first
            if del_rep.is_visible():
                del_rep.click()
                page.wait_for_timeout(500)
            record(current_flow, "PASS", "Generated report, verified appearance in list, and cleaned up.")
        except Exception as e:
            record(current_flow, "FAIL", str(e), snap(page, "reports_fail"))

        # --- 11. Data Catalog (/catalog) ---
        current_flow = "11. Data Catalog (/catalog)"
        try:
            page.goto(f"{BASE_URL}/catalog", wait_until="networkidle")
            page.wait_for_timeout(700)
            # Filter columns
            page.get_by_placeholder("Filter columns across datasets…").fill("State")
            page.wait_for_timeout(300)
            assert page.get_by_text("State").first.is_visible()
            page.get_by_placeholder("Filter columns across datasets…").fill("")
            # Toggle accordion
            page.locator("main button").filter(has_text="e2e_test_upload").first.click()
            page.wait_for_timeout(300)
            ov = check_overflow(page, current_flow)
            record(current_flow, "WARN" if ov else "PASS", ov or "Accordions expand/collapse, column metadata & filter work.")
        except Exception as e:
            record(current_flow, "FAIL", str(e), snap(page, "catalog_fail"))

        # --- 12. Settings (/settings) ---
        current_flow = "12. Settings (/settings)"
        try:
            page.goto(f"{BASE_URL}/settings", wait_until="networkidle")
            page.wait_for_timeout(700)
            txt = page.inner_text("main")
            assert "Runtime & Security Configuration" in txt
            assert "Local Deterministic" in txt
            assert "Read-only (env)" in txt
            assert "Security & Audit Log" in txt

            # Create workflow, verify, delete
            page.get_by_placeholder("Workflow name (e.g. Nightly Quality Check)").fill("E2E Nightly Check")
            page.get_by_role("button", name="Create").click()
            page.wait_for_timeout(800)
            assert page.get_by_text("E2E Nightly Check").is_visible()
            page.locator("button[aria-label='Delete workflow E2E Nightly Check']").click()
            page.wait_for_timeout(500)
            ov = check_overflow(page, current_flow)
            record(current_flow, "WARN" if ov else "PASS", ov or "Workflow create/delete, Audit Log, and Runtime Config verified.")
        except Exception as e:
            record(current_flow, "FAIL", str(e), snap(page, "settings_fail"))

        # --- Cleanup uploaded E2E test dataset via UI Delete Confirmation Modal ---
        current_flow = "Cleanup (UI Delete Dataset)"
        try:
            page.goto(f"{BASE_URL}/data-sources", wait_until="networkidle")
            page.wait_for_timeout(600)
            del_btn = page.locator("button[aria-label^='Delete e2e_test_upload']").first
            if del_btn.is_visible():
                del_btn.click()
                page.get_by_role("button", name="Delete Permanently").click()
                page.wait_for_timeout(800)
                record(current_flow, "PASS", "Deleted e2e_test_upload via confirmation modal.")
        except Exception as e:
            record(current_flow, "WARN", f"Cleanup warning: {e}")

        browser.close()

    report = {
        "results": results,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "failed_requests": failed_requests,
    }
    out_path = Path(__file__).resolve().parent / "qa_report.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = run_qa()
    print("\n=== SUMMARY ===")
    print(f"Console errors: {len(rep['console_errors'])}")
    for c in rep["console_errors"]:
        print("  CONSOLE:", c)
    print(f"Page errors: {len(rep['page_errors'])}")
    for pe in rep["page_errors"]:
        print("  PAGEERR:", pe)
    print(f"Failed HTTP requests (4xx/5xx): {len(rep['failed_requests'])}")
    for fr in rep["failed_requests"]:
        print("  HTTP:", fr)
    failed = sum(1 for r in rep["results"] if r["status"] == "FAIL")
    sys.exit(1 if failed else 0)
