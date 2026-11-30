"""Configuration for Academic Service (:8001).

Strictly scoped to ``academic_db`` to enforce True Silo Isolation
(Constitution Principle I). This module MUST NEVER read or reference
``LMS_DATABASE_URL`` or ``SYNC_DATABASE_URL``.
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

DEFAULT_ACADEMIC_DATABASE_URL = (
    "mysql+pymysql://academic_user:Academic_Pass2026"
    "@127.0.0.1:3306/academic_db?charset=utf8mb4"
)


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class AcademicSettings:
    """Runtime settings for the Academic Service."""

    service_name: str = "academic-service"
    database_url: str = DEFAULT_ACADEMIC_DATABASE_URL
    host: str = "127.0.0.1"
    port: int = 8001
    db_echo: bool = False

    @property
    def database_name(self) -> str:
        """Extract database identifier for health reporting."""
        if self.database_url.startswith("sqlite"):
            raw_path = self.database_url.split("///", 1)[-1].split("?", 1)[0]
            return raw_path or "sqlite"
        parsed = urlparse(self.database_url)
        db_name = parsed.path.lstrip("/")
        return db_name or "academic_db"


def get_settings() -> AcademicSettings:
    """Build AcademicSettings from current environment variables."""
    return AcademicSettings(
        service_name="academic-service",
        database_url=os.getenv("ACADEMIC_DATABASE_URL", DEFAULT_ACADEMIC_DATABASE_URL),
        host=os.getenv("ACADEMIC_SERVICE_HOST", "127.0.0.1"),
        port=int(os.getenv("ACADEMIC_SERVICE_PORT", "8001")),
        db_echo=_parse_bool(os.getenv("ACADEMIC_DB_ECHO"), default=False),
    )


settings = get_settings()
