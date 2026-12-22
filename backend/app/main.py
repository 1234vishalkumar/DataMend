"""FastAPI application entrypoint for DataMend."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.advanced import (
    admin_router,
    ai_router,
    catalog_router,
    conn_router,
    ml_router,
    rel_router,
    reports_router,
    wf_router,
)
from app.api.analysis import router as analysis_router
from app.api.auth import router as auth_router
from app.api.charts import router as charts_router
from app.api.cleaning import router as cleaning_router
from app.api.dashboards import router as dashboards_router
from app.api.datasets import router as datasets_router
from app.api.profiling import router as profiling_router
from app.api.quality import router as quality_router
from app.api.sql import router as sql_router
from app.core.config import get_settings
from app.core.database import SessionLocal, init_db
from app.core.rate_limit import enforce_rate_limit
from app.db.seed import seed_demo_data


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    with SessionLocal() as db:
        seed_demo_data(db)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=f"{settings.APP_NAME} API",
        description="Intelligent Data Preparation, Data Quality Management, EDA & BI Platform",
        version="1.0.0",
        lifespan=lifespan,
    )

    cors_list = settings.cors_origins_list
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_list,
        allow_credentials=("*" not in cors_list),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["health"])
    def health():
        return {"status": "healthy", "service": settings.APP_NAME, "version": "1.0.0"}

    prefix = settings.API_V1_PREFIX
    deps = [Depends(enforce_rate_limit)]
    for r in (
        auth_router,
        datasets_router,
        profiling_router,
        cleaning_router,
        quality_router,
        analysis_router,
        charts_router,
        dashboards_router,
        sql_router,
        rel_router,
        ai_router,
        ml_router,
        reports_router,
        catalog_router,
        wf_router,
        conn_router,
        admin_router,
    ):
        app.include_router(r, prefix=prefix, dependencies=deps)

    @app.exception_handler(ValueError)
    async def value_error_handler(_request, exc: ValueError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    return app


app = create_app()
