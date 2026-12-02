"""Domain service layer for LMS Service (:8002)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.lms.models import LmsStudent
from services.lms.schemas import LmsSyncStudentRequest
from shared.validators import normalize_student_id


class LmsDomainError(Exception):
    """Base domain exception for LMS service."""

    def __init__(self, error_code: str, message: str, status_code: int) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code


class StudentNotFoundError(LmsDomainError):
    """Raised when a student record does not exist in lms_db."""

    def __init__(self, student_id: str) -> None:
        super().__init__(
            error_code="STUDENT_NOT_FOUND",
            message=f"Student {student_id} not found in LMS database",
            status_code=404,
        )


class StudentIdMismatchError(LmsDomainError):
    """Raised when path student_id differs from body student_id."""

    def __init__(self, path_student_id: str, body_student_id: str) -> None:
        super().__init__(
            error_code="STUDENT_ID_MISMATCH",
            message=(
                f"Path student_id '{path_student_id}' does not match "
                f"body student_id '{body_student_id}'"
            ),
            status_code=400,
        )


class EmailConflictError(LmsDomainError):
    """Raised when an email is already assigned to another student in lms_db."""

    def __init__(self, email: str, existing_student_id: str) -> None:
        super().__init__(
            error_code="EMAIL_CONFLICT",
            message=(
                f"Email '{email}' is already assigned to another student "
                f"({existing_student_id}) in LMS database"
            ),
            status_code=409,
        )


def _utc_now() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


def count_students(db: Session) -> int:
    """Count total student records currently stored in lms_db."""
    total = db.execute(select(func.count()).select_from(LmsStudent)).scalar_one()
    return int(total)


def list_students(db: Session) -> list[LmsStudent]:
    """Return all LMS student records ordered by student_id."""
    stmt = select(LmsStudent).order_by(LmsStudent.student_id.asc())
    return list(db.execute(stmt).scalars().all())


def get_student(db: Session, student_id: str) -> LmsStudent:
    """Retrieve a single student by student_id or raise StudentNotFoundError."""
    normalized_id = normalize_student_id(student_id)
    student = db.get(LmsStudent, normalized_id)
    if student is None:
        raise StudentNotFoundError(normalized_id)
    return student


def upsert_student(
    db: Session,
    path_student_id: str,
    payload: LmsSyncStudentRequest,
) -> tuple[str, str | None, LmsStudent]:
    """Perform an idempotent upsert (CREATE / UPDATE / NOOP) on lms_db.

    Returns ``(action, previous_email, student)``.
    """
    normalized_path_id = normalize_student_id(path_student_id)
    if normalized_path_id != payload.student_id:
        raise StudentIdMismatchError(normalized_path_id, payload.student_id)

    conflict_stmt = select(LmsStudent).where(
        LmsStudent.email == payload.email,
        LmsStudent.student_id != payload.student_id,
    )
    conflicting = db.execute(conflict_stmt).scalar_one_or_none()
    if conflicting is not None:
        raise EmailConflictError(payload.email, conflicting.student_id)

    existing = db.get(LmsStudent, payload.student_id)
    if existing is None:
        created = LmsStudent(
            student_id=payload.student_id,
            full_name=payload.full_name,
            email=payload.email,
            class_code=payload.class_code,
            status=payload.status,
            source_updated_at=payload.source_updated_at,
            synced_at=_utc_now(),
        )
        db.add(created)
        db.commit()
        db.refresh(created)
        return "CREATE", None, created

    previous_email = existing.email
    has_changes = (
        existing.full_name != payload.full_name
        or existing.email != payload.email
        or existing.class_code != payload.class_code
        or existing.status != payload.status
    )

    if not has_changes:
        return "NOOP", previous_email, existing

    existing.full_name = payload.full_name
    existing.email = payload.email
    existing.class_code = payload.class_code
    existing.status = payload.status
    if payload.source_updated_at is not None:
        existing.source_updated_at = payload.source_updated_at
    existing.synced_at = _utc_now()

    db.commit()
    db.refresh(existing)
    return "UPDATE", previous_email, existing
