from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from services.academic.database import Base
from shared.validators import (
    ALLOWED_STATUSES,
    CLASS_CODE_MAX_LENGTH,
    EMAIL_MAX_LENGTH,
    FULL_NAME_MAX_LENGTH,
    STUDENT_ID_MAX_LENGTH,
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


_STATUS_CHECK_SQL = ", ".join(f"'{status}'" for status in ALLOWED_STATUSES)


class AcademicStudent(Base):
    __tablename__ = "students"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({_STATUS_CHECK_SQL})",
            name="ck_students_status",
        ),
    )

    student_id: Mapped[str] = mapped_column(
        String(STUDENT_ID_MAX_LENGTH),
        primary_key=True,
        nullable=False,
    )
    full_name: Mapped[str] = mapped_column(
        String(FULL_NAME_MAX_LENGTH),
        nullable=False,
    )
    email: Mapped[str] = mapped_column(
        String(EMAIL_MAX_LENGTH),
        unique=True,
        nullable=False,
        index=True,
    )
    class_code: Mapped[str] = mapped_column(
        String(CLASS_CODE_MAX_LENGTH),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="ACTIVE",
        server_default="ACTIVE",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
    )

    def __repr__(self) -> str:
        return (
            f"AcademicStudent(student_id={self.student_id!r}, "
            f"email={self.email!r}, status={self.status!r})"
        )
