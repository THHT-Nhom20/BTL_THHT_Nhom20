"""SQLAlchemy ORM model for LMS Service (lms_db.lms_students)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from services.lms.database import LmsBase


class LmsStudent(LmsBase):
    """Downstream copy of a student record stored in ``lms_db.lms_students``."""

    __tablename__ = "lms_students"

    student_id: Mapped[str] = mapped_column(String(20), primary_key=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    class_code: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
