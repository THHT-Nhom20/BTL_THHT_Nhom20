"""Configuration for Sync Middleware Service (:8003).

Strictly scoped to ``sync_db`` to enforce True Silo Isolation
(Constitution Principle I). This module MUST NEVER read or reference
``ACADEMIC_DATABASE_URL`` or ``LMS_DATABASE_URL``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlparse

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - fallback before requirements install
    def load_dotenv(*_args, **_kwargs) -> bool:
        return False


load_dotenv()

DEFAULT_SYNC_DATABASE_URL = (
    "mysql+pymysql://sync_user:Sync_Pass2026"
    "@127.0.0.1:3306/sync_db?charset=utf8mb4"
)


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_positive_float(value: str | None, default: float) -> float:
    if value is None:
        return default
    try:
        parsed = float(value.strip())
    except ValueError:
        return default
    return parsed if parsed > 0 else default


@dataclass(frozen=True)
class SyncSettings:
    """Runtime settings for the Sync Middleware Service."""

    service_name: str = "sync-service"
    database_url: str = DEFAULT_SYNC_DATABASE_URL
    host: str = "127.0.0.1"
    port: int = 8003
    db_echo: bool = False
    academic_base_url: str = "http://127.0.0.1:8001"
    lms_base_url: str = "http://127.0.0.1:8002"
    http_connect_timeout: float = 2.0
    http_read_timeout: float = 4.0
    health_timeout: float = 1.5

    @property
    def database_name(self) -> str:
        """Extract database identifier for health reporting."""
        if self.database_url.startswith("sqlite"):
            raw_path = self.database_url.split("///", 1)[-1].split("?", 1)[0]
            return raw_path or "sqlite"
        parsed = urlparse(self.database_url)
        db_name = parsed.path.lstrip("/")
        return db_name or "sync_db"


def get_settings() -> SyncSettings:
    """Build SyncSettings from current environment variables."""
    academic_url = os.getenv("ACADEMIC_BASE_URL", "http://127.0.0.1:8001").strip().rstrip("/")
    lms_url = os.getenv("LMS_BASE_URL", "http://127.0.0.1:8002").strip().rstrip("/")
    return SyncSettings(
        service_name="sync-service",
        database_url=os.getenv("SYNC_DATABASE_URL", DEFAULT_SYNC_DATABASE_URL),
        host=os.getenv("SYNC_SERVICE_HOST", "127.0.0.1"),
        port=int(os.getenv("SYNC_SERVICE_PORT", "8003")),
        db_echo=_parse_bool(os.getenv("SYNC_DB_ECHO"), default=False),
        academic_base_url=academic_url or "http://127.0.0.1:8001",
        lms_base_url=lms_url or "http://127.0.0.1:8002",
        http_connect_timeout=_parse_positive_float(os.getenv("SYNC_HTTP_CONNECT_TIMEOUT"), 2.0),
        http_read_timeout=_parse_positive_float(os.getenv("SYNC_HTTP_READ_TIMEOUT"), 4.0),
        health_timeout=_parse_positive_float(os.getenv("SYNC_HEALTH_TIMEOUT"), 1.5),
    )


get_sync_settings = get_settings
settings = get_settings()
