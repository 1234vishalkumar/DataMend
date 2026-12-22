# DataMend

An intelligent full-stack **Data Preparation, Data Quality Management, Exploratory Data Analysis, and Business Intelligence** platform.

Built with **FastAPI, SQLAlchemy 2.0, DuckDB, Polars, Pandas, NumPy, SciPy, PyArrow, scikit-learn, React 18, TypeScript, Vite, Tailwind CSS, Apache ECharts, TanStack Table, and React Grid Layout**.

---

## Quick Start (Local Development)

### 1. Backend
```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
- API Docs (Swagger): http://localhost:8000/docs
- Health Check: http://localhost:8000/health
- On first startup, DataMend initializes the SQLite database (`backend/data/datamend.db`), seeds clearly labelled demo datasets (`sample_data/demo_retail_orders.csv` and `sample_data/demo_customers.csv`), starter validation rules, semantic metrics, and a live executive dashboard.
- **Demo Login:** `demo@datamend.io` / `DataMend2026!` (or register a new account directly from the login screen).

### 2. Frontend
```bash
cd frontend
npm install
npm run dev
```
Open http://localhost:5173. Vite proxies `/api` and `/health` automatically to `http://127.0.0.1:8000`.

### 3. Production (Docker Compose)
```bash
cp .env.example .env
# Edit SECRET_KEY and POSTGRES_PASSWORD in .env
docker compose up --build
```

---

## Testing

### Backend (Pytest)
```bash
python -m pytest backend/tests/test_datamend.py -v
```

### Frontend (Vitest + TypeScript Build)
```bash
cd frontend
npm test
npm run build
```

---

## Key Capabilities

- **Data Ingestion & Storage**: Magic-byte signature validation for CSV/TSV/XLSX/XLS/JSON/Parquet, preview before import, worksheet picker, encoding/delimiter detection, multi-file merge, immutable raw file preservation, versioned Parquet snapshots.
- **Automated Profiling**: Missing/blank counts, cardinality, duplicates, quartiles, IQR outliers, string length & whitespace checks, PII detection (`email`, `phone`, `ssn`, `credit_card`, `ip_address`).
- **Power Query-Style Preparation Studio**: Automated issue detection with recommendations, before/after preview modal, undo/redo, transformation history, AST-sandboxed calculated columns & row filters, reusable recipes.
- **6-Dimension Data Quality**: Completeness, Uniqueness, Validity, Consistency, Accuracy, Timeliness, configurable validation rules (`not_null`, `unique`, `range`, `regex`, `date_valid`, `expression`), schema drift detection.
- **Analytics & Predictive ML**: Descriptive statistics (with 95% CIs), Pearson/Spearman correlation heatmap, Welch t-test, ANOVA, Chi-Square, trend analysis, Pareto/ABC, scikit-learn regression/classification/clustering/time-series forecasting with leakage-safe train/test splits.
- **Visualization Studio & BI Dashboards**: Type-aware ECharts recommendations, PNG export, multi-page drag-and-drop React Grid Layout dashboards, global/cross-filtering, print-ready PDF export.
- **DuckDB SQL Workspace**: Read-only sandboxed analytical SQL across all uploaded Parquet datasets with query history, saved queries, and CSV/XLSX/Parquet exports.
- **SQL-Grounded AI Assistant**: Local deterministic NL-to-SQL engine executing real DuckDB queries (no fabricated numbers), extensible with `OPENAI_API_KEY` or `GEMINI_API_KEY`.
- **Catalog, Lineage & Security**: JWT + bcrypt auth, RBAC, per-user dataset isolation, audit logs, relationships & semantic layer metrics, report generation.

---

## Known Limitations & Roadmap

- External LLM integration (`OPENAI_API_KEY` / `GEMINI_API_KEY`) and S3 object storage adapters have configuration hooks ready for production credentials; default local dev runs fully offline with deterministic NL-to-SQL and local filesystem storage.
- External database connectors (`PostgreSQL`, `MySQL`, `REST API`) provide a persisted registry architecture; live remote ingestion drivers can be added in Phase 8 hardening.
- Dashboard PDF export uses print-optimized CSS (`window.print()`); server-side headless Chromium rendering can be added for scheduled headless PDF delivery.
- SQLite is the zero-daemon default for local dev; use `DATABASE_URL=postgresql://...` (included in `docker-compose.yml`) and Alembic migrations for multi-user production deployments.
