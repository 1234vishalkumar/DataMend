"""Storage abstraction supporting local filesystem now and S3-compatible stores later."""
from __future__ import annotations

import shutil
import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from typing import BinaryIO, Optional

from app.core.config import get_settings


class StorageBackend(ABC):
    @abstractmethod
    def save_bytes(self, category: str, extension: str, data: bytes, name: Optional[str] = None) -> str:
        """Save raw bytes and return the relative storage key."""

    @abstractmethod
    def save_stream(self, category: str, extension: str, stream: BinaryIO, name: Optional[str] = None) -> tuple[str, int]:
        """Stream bytes to storage and return (key, size_bytes)."""

    @abstractmethod
    def resolve_path(self, key: str) -> Path:
        """Resolve a local filesystem path for analytical engines."""

    @abstractmethod
    def read_bytes(self, key: str) -> bytes:
        """Read entire object bytes."""

    @abstractmethod
    def exists(self, key: str) -> bool:
        """Check whether key exists."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete an object if present."""


class LocalStorageBackend(StorageBackend):
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_key_path(self, key: str) -> Path:
        target = (self.root / key).resolve()
        if not str(target).startswith(str(self.root)):
            raise ValueError("Invalid storage key path traversal detected")
        return target

    def save_bytes(self, category: str, extension: str, data: bytes, name: Optional[str] = None) -> str:
        ext = extension.lstrip(".").lower() or "bin"
        filename = f"{name or uuid.uuid4().hex}.{ext}"
        key = f"{category}/{filename}"
        path = self._safe_key_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def save_stream(self, category: str, extension: str, stream: BinaryIO, name: Optional[str] = None) -> tuple[str, int]:
        ext = extension.lstrip(".").lower() or "bin"
        filename = f"{name or uuid.uuid4().hex}.{ext}"
        key = f"{category}/{filename}"
        path = self._safe_key_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        with open(path, "wb") as out:
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                size += len(chunk)
        return key, size

    def resolve_path(self, key: str) -> Path:
        return self._safe_key_path(key)

    def read_bytes(self, key: str) -> bytes:
        return self._safe_key_path(key).read_bytes()

    def exists(self, key: str) -> bool:
        try:
            return self._safe_key_path(key).is_file()
        except ValueError:
            return False

    def delete(self, key: str) -> None:
        if not key:
            return
        try:
            path = self._safe_key_path(key)
            if path.is_file():
                path.unlink(missing_ok=True)
            elif path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
        except ValueError:
            pass


_storage_instance: Optional[StorageBackend] = None


def get_storage() -> StorageBackend:
    global _storage_instance
    if _storage_instance is None:
        settings = get_settings()
        if settings.STORAGE_BACKEND.lower() == "local":
            _storage_instance = LocalStorageBackend(settings.storage_root_path)
        else:
            # S3 adapter hook: falls back safely with clear error if boto3/config absent
            raise NotImplementedError(
                f"Storage backend '{settings.STORAGE_BACKEND}' requires S3 credentials and boto3."
            )
    return _storage_instance
