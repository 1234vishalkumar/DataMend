# DataMend Architecture Reference

See the repository layout:
- `backend/app/core/`: Settings, SQLAlchemy 2.0 database setup, bcrypt/JWT security, RBAC, rate limiting, storage abstraction (`LocalStorageBackend` / S3 hook).
- `backend/app/models/entities.py`: Full relational metadata schema (29 tables covering users, workspaces, datasets, versions, columns, permissions, cleaning operations, pipelines, quality rules, validations, drift events, relationships, semantic metrics, SQL queries/views, dashboards/pages/widgets/filters/shares, reports, ML models, connectors, workflows/runs, background jobs, notifications, audit logs).
- `backend/app/engine/`: Pure Python analytical engines (ingestion, profiling, cleaning, AST sandbox, quality/drift, statistics, chart recommender & filter engine, read-only DuckDB SQL, relationships/semantics, scikit-learn ML, SQL-grounded AI assistant, exporters).
- `backend/app/api/`: Modular FastAPI routers under `/api/v1`.
- `frontend/src/`: React 18 + TypeScript + Vite + Tailwind CSS + Apache ECharts + TanStack Table + React Grid Layout SPA.

## Security Model
1. **Immutable raw data**: Original uploads are stored under UUID keys and never modified; every cleaning action creates a new Parquet snapshot (`v{n}.parquet`).
2. **File signature validation**: Magic bytes are verified against declared extensions before parsing.
3. **Read-only DuckDB SQL**: Every SQL query runs in an ephemeral in-memory DuckDB instance registering only authorized Parquet views with `enable_external_access = false`, rejecting DDL/DML and file-scan functions.
4. **AST-sandboxed formulas**: Calculated columns and custom expression rules are parsed via Python `ast` with a strict allowlist—no unrestricted `eval()`/`exec()`.
5. **Tenant isolation**: All dataset, quality, SQL, dashboard, ML, and report endpoints enforce ownership or explicit share permissions.
