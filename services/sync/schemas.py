"""Pydantic v2 request and response schemas for Sync Service (:8003)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator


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


class DependencyHealth(BaseModel):
    """Availability status of upstream Academic and downstream LMS services."""

    academic: Literal["UP", "DOWN"]
    lms: Literal["UP", "DOWN"]


class SyncHealthResponse(BaseModel):
    """Aggregated health check payload for Sync Service."""

    service: str = "sync-service"
    status: Literal["UP", "DOWN"] = "UP"
    database: str
    dependencies: DependencyHealth


class CompareSummary(BaseModel):
    """Summary counters for before/after comparison between Academic and LMS."""

    total_academic: int
    total_lms: int
    synced: int
    out_of_sync: int
    missing_in_lms: int


class CompareStudentItem(BaseModel):
    """Side-by-side comparison state for a single authoritative student record."""

    student_id: str
    full_name: str
    academic_email: str | None = None
    lms_email: str | None = None
    sync_state: Literal["SYNCED", "OUT_OF_SYNC", "MISSING_IN_LMS"]
    mismatched_fields: list[str]


class CompareResponse(BaseModel):
    """Full comparison payload returned by GET /api/v1/compare."""

    compared_at: datetime
    summary: CompareSummary
    items: list[CompareStudentItem]

    @field_serializer("compared_at")
    def serialize_compared_at(self, value: datetime) -> str | None:
        return _format_utc_iso(value)


class SyncTriggerRequest(BaseModel):
    """Optional request body identifying who/what triggered a sync run."""

    triggered_by: str = Field(default="operator", max_length=50)

    @field_validator("triggered_by", mode="before")
    @classmethod
    def normalize_triggered_by(cls, value: object) -> str:
        if value is None:
            return "operator"
        if not isinstance(value, str):
            raise ValueError("triggered_by must be a string")
        cleaned = value.strip()
        if not cleaned:
            return "operator"
        return cleaned[:50]


class SyncStudentOutcome(BaseModel):
    """Per-student sync execution outcome returned in SyncRunResponse."""

    student_id: str
    action: Literal["CREATE", "UPDATE", "NOOP", "VALIDATE", "ERROR"]
    old_email: str | None = None
    new_email: str | None = None
    status: Literal["SUCCESS", "UNCHANGED", "REJECTED", "FAILED"]
    error_code: str | None = None
    error_message: str | None = None


class SyncSummary(BaseModel):
    """Counters for a completed or failed synchronization run."""

    total_records: int
    success_count: int
    unchanged_count: int
    rejected_count: int
    failed_count: int


class SyncRunResponse(BaseModel):
    """Response payload for POST /api/v1/sync/all and /sync/students/{student_id}."""

    run_id: str
    sync_mode: Literal["FULL", "SINGLE", "CUSTOM_PAYLOAD"]
    started_at: datetime
    finished_at: datetime | None = None
    summary: SyncSummary
    results: list[SyncStudentOutcome]
    error_code: str | None = None
    error_message: str | None = None

    @field_serializer("started_at", "finished_at")
    def serialize_dt(self, value: datetime | None) -> str | None:
        return _format_utc_iso(value)


class CustomSyncRequest(BaseModel):
    """Raw inbound payload for POST /api/v1/sync/custom.

    Fields are intentionally untyped/lenient at request-parsing time so that
    invalid inputs reach the Sync engine, trigger shared validation, persist a
    REJECTED audit entry in sync_db, and return the contracted 422 JSON shape.
    """

    student_id: Any = None
    full_name: Any = None
    email: Any = None
    class_code: Any = None
    status: Any = "ACTIVE"
    source_updated_at: Any = None
    triggered_by: Any = "custom"


class CustomSyncResponse(BaseModel):
    """Response payload for POST /api/v1/sync/custom (200 / 422 / 409 / 503)."""

    run_id: str
    student_id: str
    status: Literal["SUCCESS", "UNCHANGED", "REJECTED", "FAILED"]
    action: Literal["CREATE", "UPDATE", "NOOP", "VALIDATE", "ERROR"] | None = None
    old_email: str | None = None
    new_email: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    lms_modified: bool


class SyncErrorResponse(BaseModel):
    """Structured error response for compare/single-sync dependency or lookup failures."""

    run_id: str | None = None
    student_id: str | None = None
    status: Literal["FAILED", "REJECTED"] | None = None
    error_code: str
    error_message: str
    message: str


class SyncLogEntryOut(BaseModel):
    """Serialized audit log entry returned by GET /api/v1/sync/logs."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: str
    timestamp: datetime
    student_id: str
    action: str
    old_email: str | None = None
    new_email: str | None = None
    status: str
    error_code: str | None = None
    error_message: str | None = None

    @field_serializer("timestamp")
    def serialize_timestamp(self, value: datetime) -> str | None:
        return _format_utc_iso(value)


class SyncLogListResponse(BaseModel):
    """Paginated/filtered audit log query response."""

    total: int
    items: list[SyncLogEntryOut]
