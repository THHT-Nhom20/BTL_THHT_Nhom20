from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_serializer, field_validator

from shared.validators import (
    validate_class_code,
    validate_email,
    validate_full_name,
    validate_status,
    validate_student_id,
)

StudentStatus = Literal["ACTIVE", "INACTIVE", "GRADUATED"]


def _format_utc_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        utc_dt = dt.replace(tzinfo=timezone.utc)
    else:
        utc_dt = dt.astimezone(timezone.utc)
    return utc_dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")


class StudentCreateRequest(BaseModel):
    student_id: str
    full_name: str
    email: str
    class_code: str
    status: str = "ACTIVE"

    @field_validator("student_id", mode="before")
    @classmethod
    def _check_student_id(cls, value: Any) -> str:
        return validate_student_id(value)

    @field_validator("full_name", mode="before")
    @classmethod
    def _check_full_name(cls, value: Any) -> str:
        return validate_full_name(value)

    @field_validator("email", mode="before")
    @classmethod
    def _check_email(cls, value: Any) -> str:
        return validate_email(value)

    @field_validator("class_code", mode="before")
    @classmethod
    def _check_class_code(cls, value: Any) -> str:
        return validate_class_code(value)

    @field_validator("status", mode="before")
    @classmethod
    def _check_status(cls, value: Any) -> str:
        return validate_status(value)


class StudentUpdateRequest(BaseModel):
    full_name: str
    email: str
    class_code: str
    status: str = "ACTIVE"

    @field_validator("full_name", mode="before")
    @classmethod
    def _check_full_name(cls, value: Any) -> str:
        return validate_full_name(value)

    @field_validator("email", mode="before")
    @classmethod
    def _check_email(cls, value: Any) -> str:
        return validate_email(value)

    @field_validator("class_code", mode="before")
    @classmethod
    def _check_class_code(cls, value: Any) -> str:
        return validate_class_code(value)

    @field_validator("status", mode="before")
    @classmethod
    def _check_status(cls, value: Any) -> str:
        return validate_status(value)


class StudentEmailUpdateRequest(BaseModel):
    email: str

    @field_validator("email", mode="before")
    @classmethod
    def _check_email(cls, value: Any) -> str:
        return validate_email(value)


class AcademicStudentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    student_id: str
    full_name: str
    email: str
    class_code: str
    status: StudentStatus
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at")
    def _serialize_dt(self, value: datetime) -> str:
        return _format_utc_iso(value)


class StudentListResponse(BaseModel):
    source: Literal["academic"] = "academic"
    total: int
    items: list[AcademicStudentResponse]


class EmailUpdateResponse(BaseModel):
    message: str = "Student email updated in Academic (Authoritative Source)"
    previous_email: str
    student: AcademicStudentResponse


class HealthResponse(BaseModel):
    service: str
    status: Literal["UP", "DOWN"]
    database: str
    student_count: int


class ErrorResponse(BaseModel):
    error_code: str
    message: str
