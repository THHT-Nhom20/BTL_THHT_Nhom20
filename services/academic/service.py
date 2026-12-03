from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.academic.models import AcademicStudent, utcnow
from services.academic.schemas import (
    StudentCreateRequest,
    StudentEmailUpdateRequest,
    StudentUpdateRequest,
)
from shared.validators import normalize_student_id


class AcademicDomainError(Exception):
    status_code: int = 400
    error_code: str = "ACADEMIC_ERROR"

    def __init__(self, message: str, *, error_code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if error_code is not None:
            self.error_code = error_code


class StudentNotFoundError(AcademicDomainError):
    status_code = 404
    error_code = "STUDENT_NOT_FOUND"


class DuplicateStudentError(AcademicDomainError):
    status_code = 409
    error_code = "DUPLICATE_STUDENT_ID"


class EmailConflictError(AcademicDomainError):
    status_code = 409
    error_code = "EMAIL_CONFLICT"


def count_students(db: Session) -> int:
    stmt = select(func.count()).select_from(AcademicStudent)
    return int(db.execute(stmt).scalar_one())


def list_students(db: Session) -> list[AcademicStudent]:
    stmt = select(AcademicStudent).order_by(AcademicStudent.student_id.asc())
    return list(db.execute(stmt).scalars().all())


def get_student(db: Session, student_id: str) -> AcademicStudent:
    normalized_id = normalize_student_id(student_id)
    student = db.get(AcademicStudent, normalized_id)
    if student is None:
        raise StudentNotFoundError(
            f"Student {normalized_id} not found in Academic database"
        )
    return student


def _ensure_email_available(
    db: Session,
    email: str,
    *,
    exclude_student_id: str | None = None,
) -> None:
    stmt = select(AcademicStudent).where(AcademicStudent.email == email)
    existing = db.execute(stmt).scalar_one_or_none()
    if existing is not None and existing.student_id != exclude_student_id:
        raise EmailConflictError(
            f"Email '{email}' is already assigned to student {existing.student_id}"
        )


def create_student(db: Session, payload: StudentCreateRequest) -> AcademicStudent:
    if db.get(AcademicStudent, payload.student_id) is not None:
        raise DuplicateStudentError(
            f"Student {payload.student_id} already exists in Academic database"
        )

    _ensure_email_available(db, payload.email)

    now = utcnow()
    student = AcademicStudent(
        student_id=payload.student_id,
        full_name=payload.full_name,
        email=payload.email,
        class_code=payload.class_code,
        status=payload.status,
        created_at=now,
        updated_at=now,
    )
    db.add(student)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise EmailConflictError(
            f"Conflict saving student {payload.student_id} with email '{payload.email}'"
        ) from exc

    db.refresh(student)
    return student


def update_student_email(
    db: Session,
    student_id: str,
    payload: StudentEmailUpdateRequest,
) -> tuple[str, AcademicStudent]:
    student = get_student(db, student_id)
    previous_email = student.email

    _ensure_email_available(
        db,
        payload.email,
        exclude_student_id=student.student_id,
    )

    student.email = payload.email
    student.updated_at = utcnow()

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise EmailConflictError(
            f"Email '{payload.email}' is already assigned to another student"
        ) from exc

    db.refresh(student)
    return previous_email, student


def update_student_profile(
    db: Session,
    student_id: str,
    payload: StudentUpdateRequest,
) -> AcademicStudent:
    student = get_student(db, student_id)

    _ensure_email_available(
        db,
        payload.email,
        exclude_student_id=student.student_id,
    )

    student.full_name = payload.full_name
    student.email = payload.email
    student.class_code = payload.class_code
    student.status = payload.status
    student.updated_at = utcnow()

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise EmailConflictError(
            f"Email '{payload.email}' is already assigned to another student"
        ) from exc

    db.refresh(student)
    return student
