from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.config import settings

_SAFE_SEGMENT_RE = re.compile(r"[^a-zA-Z0-9._-]+")


@dataclass(frozen=True)
class StoredFile:
    storage_key: str
    url: str
    content_type: str
    size_bytes: int


class StorageAdapter(Protocol):
    def save(
        self,
        *,
        data: bytes,
        filename: str,
        content_type: str,
        folder: str = "media",
    ) -> StoredFile: ...

    def delete(self, storage_key: str) -> None: ...

    def get_url(self, storage_key: str) -> str: ...


class LocalStorageAdapter:
    """Stores uploaded assets under a configured local directory."""

    def __init__(self, base_dir: str | Path | None = None, base_url: str | None = None) -> None:
        self.base_dir = Path(base_dir or settings.STORAGE_LOCAL_DIR).resolve()
        self.base_url = (base_url or settings.STORAGE_BASE_URL).rstrip("/")

    def _safe_name(self, value: str) -> str:
        cleaned = _SAFE_SEGMENT_RE.sub("_", value).strip("._")
        return cleaned or "file"

    def save(
        self,
        *,
        data: bytes,
        filename: str,
        content_type: str,
        folder: str = "media",
    ) -> StoredFile:
        safe_folder = self._safe_name(folder)
        safe_filename = self._safe_name(Path(filename).name)
        key = f"{safe_folder}/{uuid.uuid4().hex}_{safe_filename}"
        dest = (self.base_dir / key).resolve()
        if self.base_dir not in dest.parents:
            raise ValueError("Invalid storage destination")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return StoredFile(
            storage_key=key,
            url=self.get_url(key),
            content_type=content_type,
            size_bytes=len(data),
        )

    def delete(self, storage_key: str) -> None:
        target = (self.base_dir / storage_key).resolve()
        if self.base_dir in target.parents and target.is_file():
            target.unlink()

    def get_url(self, storage_key: str) -> str:
        return f"{self.base_url}/{storage_key.lstrip('/')}"


class S3StorageAdapter:
    """Placeholder S3-compatible storage adapter (plug in boto3 when STORAGE_BACKEND=s3)."""

    def save(
        self,
        *,
        data: bytes,
        filename: str,
        content_type: str,
        folder: str = "media",
    ) -> StoredFile:
        raise NotImplementedError(
            "Install boto3 and configure S3_BUCKET/S3_REGION to use S3StorageAdapter"
        )

    def delete(self, storage_key: str) -> None:
        raise NotImplementedError("S3StorageAdapter is not configured")

    def get_url(self, storage_key: str) -> str:
        endpoint = settings.S3_ENDPOINT_URL.rstrip("/")
        if endpoint:
            return f"{endpoint}/{settings.S3_BUCKET}/{storage_key.lstrip('/')}"
        return f"https://{settings.S3_BUCKET}.s3.{settings.S3_REGION}.amazonaws.com/{storage_key.lstrip('/')}"


_custom_storage: StorageAdapter | None = None


def set_storage_adapter(adapter: StorageAdapter | None) -> None:
    global _custom_storage
    _custom_storage = adapter


def get_storage_adapter() -> StorageAdapter:
    if _custom_storage is not None:
        return _custom_storage
    if settings.STORAGE_BACKEND == "s3":
        return S3StorageAdapter()
    return LocalStorageAdapter()
