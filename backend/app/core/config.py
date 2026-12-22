"""Application settings loaded from environment variables."""
from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR.parent / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "DataMend"
    APP_ENV: str = "development"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"

    # Security
    SECRET_KEY: str = secrets.token_urlsafe(48)
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 12
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Database (SQLite local default; PostgreSQL in production via env)
    DATABASE_URL: str = f"sqlite:///{(DATA_DIR / 'datamend.db').as_posix()}"

    # Storage (local FS default; S3-compatible ready)
    STORAGE_BACKEND: str = "local"
    STORAGE_ROOT: str = str(DATA_DIR / "storage")
    S3_BUCKET: str = ""
    S3_ENDPOINT_URL: str = ""
    S3_REGION: str = "us-east-1"

    # Upload & processing limits
    MAX_UPLOAD_SIZE_MB: int = 100
    MAX_PREVIEW_ROWS: int = 200
    MAX_PAGE_SIZE: int = 500
    PROFILE_SAMPLE_THRESHOLD: int = 250_000
    SQL_QUERY_TIMEOUT_SECONDS: int = 15
    SQL_MAX_ROWS: int = 10_000
    RATE_LIMIT_PER_MINUTE: int = 180

    # Background processing (optional Celery/Redis)
    CELERY_BROKER_URL: str = ""
    REDIS_URL: str = ""

    # Optional AI provider configuration
    OPENAI_API_KEY: str = ""
    GEMINI_API_KEY: str = ""
    AI_MODEL: str = ""

    # CORS (supports JSON array or comma-separated origins env var)
    CORS_ORIGINS: List[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://localhost:3000",
    ]

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value):
        if isinstance(value, str):
            v = value.strip()
            if not v:
                return []
            if v.startswith("["):
                import json
                return json.loads(v)
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return value

    # Data retention (days, 0 = retain indefinitely)
    DEFAULT_RETENTION_DAYS: int = 0

    @property
    def storage_root_path(self) -> Path:
        path = Path(self.STORAGE_ROOT)
        path.mkdir(parents=True, exist_ok=True)
        (path / "raw").mkdir(parents=True, exist_ok=True)
        (path / "processed").mkdir(parents=True, exist_ok=True)
        (path / "exports").mkdir(parents=True, exist_ok=True)
        (path / "models").mkdir(parents=True, exist_ok=True)
        return path

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_SIZE_MB * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Persist a generated secret key in local dev so restarts keep tokens valid
    secret_file = DATA_DIR / ".jwt_secret"
    import os

    if "SECRET_KEY" not in os.environ:
        if secret_file.exists():
            os.environ["SECRET_KEY"] = secret_file.read_text(encoding="utf-8").strip()
        else:
            generated = secrets.token_urlsafe(48)
            secret_file.write_text(generated, encoding="utf-8")
            os.environ["SECRET_KEY"] = generated
    settings = Settings()
    _ = settings.storage_root_path
    return settings
