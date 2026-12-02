"""Pydantic v2 request and response schemas for LMS Service (:8002)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from shared.validators import (
    validate_class_code,
    validate_email,
    validate_full_name,
    validate_status,
    validate_student_id,
)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    """Attach UTC timezone to naive datetimes read from MySQL/SQLite."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_utc_iso(dt: datetime | None) -> str | None:
    """Serialize datetimes consistently as ISO-8601 UTC strings with 'Z'."""
    utc_dt = _ensure_utc(dt)
    if utc_dt is None:
        return None
    return utc_dt.isoformat().replace("+00:00", "Z")


class LmsStudentOut(BaseModel):
    """Student record representation returned by LMS read/sync endpoints."""

    model_config = ConfigDict(from_attributes=True)

    student_id: str
    full_name: str
    email: str
    class_code: str
    status: str
    source_updated_at: datetime | None = None
    synced_at: datetime | None = None

    @field_serializer("source_updated_at", "synced_at")
    def serialize_dt(self, value: datetime | None) -> str | None:
        return _format_utc_iso(value)


class LmsStudentListResponse(BaseModel):
    """Paginated/full list wrapper for LMS students."""

    source: Literal["lms"] = "lms"
    total: int
    items: list[LmsStudentOut]


class LmsHealthResponse(BaseModel):
    """Health check payload for LMS Service."""

    service: str = "lms-service"
    status: str = "UP"
    database: str
    student_count: int


class LmsSyncStudentRequest(BaseModel):
    """Inbound payload for idempotent student sync upsert into LMS."""

    student_id: str = Field(..., description="Canonical student ID matching ^SV\\d{3,6}$")
    full_name: str = Field(..., description="Student full name (2..100 chars)")
    email: str = Field(..., description="Student email normalized to lowercase")
    class_code: str = Field(..., description="Student class code (2..30 chars)")
    status: str = Field(default="ACTIVE", description="ACTIVE | INACTIVE | GRADUATED")
    source_updated_at: datetime | None = Field(
        default=None,
        description="Timestamp when source record was last updated in Academic",
    )

    @field_validator("student_id", mode="before")
    @classmethod
    def check_student_id(cls, value: object) -> str:
        return validate_student_id(value)  # type: ignore[arg-type]

    @field_validator("full_name", mode="before")
    @classmethod
    def check_full_name(cls, value: object) -> str:
        return validate_full_name(value)  # type: ignore[arg-type]

    @field_validator("email", mode="before")
    @classmethod
    def check_email(cls, value: object) -> str:
        return validate_email(value)  # type: ignore[arg-type]

    @field_validator("class_code", mode="before")
    @classmethod
    def check_class_code(cls, value: object) -> str:
        return validate_class_code(value)  # type: ignore[arg-type]

    @field_validator("status", mode="before")
    @classmethod
    def check_status(cls, value: object) -> str:
        return validate_status(value)  # type: ignore[arg-type]

    @field_validator("source_updated_at")
    @classmethod
    def normalize_source_updated_at(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value)


class LmsSyncStudentResponse(BaseModel):
    """Response payload after idempotent sync upsert on LMS."""

    action: Literal["CREATE", "UPDATE", "NOOP"]
    previous_email: str | None = None
    student: LmsStudentOut


class LmsErrorResponse(BaseModel):
    """Structured error response body."""

    error_code: str
    message: str
