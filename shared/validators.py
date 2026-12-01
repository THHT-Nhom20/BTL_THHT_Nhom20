"""Pure normalization and validation helpers for student records (no DB access)."""

import re
from typing import Any

from email_validator import EmailNotValidError
from email_validator import validate_email as _validate_rfc_email

STUDENT_ID_PATTERN = re.compile(r"^SV\d{3,6}$")
ALLOWED_STATUSES = ("ACTIVE", "INACTIVE", "GRADUATED")

STUDENT_ID_MAX_LENGTH = 20
FULL_NAME_MIN_LENGTH = 2
FULL_NAME_MAX_LENGTH = 100
EMAIL_MAX_LENGTH = 150
CLASS_CODE_MIN_LENGTH = 2
CLASS_CODE_MAX_LENGTH = 30


def _require_str(value: Any, field_name: str) -> str:
    """Ensure the input value is a string before normalizing."""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    return value


def normalize_student_id(value: str) -> str:
    """Trim surrounding whitespace and uppercase student_id."""
    return _require_str(value, "student_id").strip().upper()


def validate_student_id(value: str) -> str:
    """Normalize and validate student_id against ^SV\\d{3,6}$ and max length."""
    normalized = normalize_student_id(value)
    if not normalized or len(normalized) > STUDENT_ID_MAX_LENGTH or not STUDENT_ID_PATTERN.match(normalized):
        raise ValueError(f"Invalid student_id format: '{value}'. Expected pattern ^SV\\d{{3,6}}$")
    return normalized


def normalize_full_name(value: str) -> str:
    """Trim surrounding whitespace from full_name."""
    return _require_str(value, "full_name").strip()


def validate_full_name(value: str) -> str:
    """Normalize and validate full_name length (2..100, non-blank)."""
    normalized = normalize_full_name(value)
    if len(normalized) < FULL_NAME_MIN_LENGTH or len(normalized) > FULL_NAME_MAX_LENGTH:
        raise ValueError(
            f"full_name length must be between {FULL_NAME_MIN_LENGTH} and {FULL_NAME_MAX_LENGTH} characters"
        )
    return normalized


def normalize_email(value: str) -> str:
    """Trim surrounding whitespace and lowercase email."""
    return _require_str(value, "email").strip().lower()


def validate_email(value: str) -> str:
    """Normalize and validate RFC email format without DNS deliverability checks."""
    normalized = normalize_email(value)
    if not normalized or any(ch.isspace() for ch in normalized) or len(normalized) > EMAIL_MAX_LENGTH:
        raise ValueError(f"Invalid email format: '{value}'")
    try:
        # Synthetic domain @example.edu.vn requires check_deliverability=False.
        result = _validate_rfc_email(normalized, check_deliverability=False)
    except EmailNotValidError as exc:
        raise ValueError(f"Invalid email format: '{value}'") from exc
    return result.normalized.lower()


def normalize_class_code(value: str) -> str:
    """Trim surrounding whitespace from class_code."""
    return _require_str(value, "class_code").strip()


def validate_class_code(value: str) -> str:
    """Normalize and validate class_code length (2..30, non-blank)."""
    normalized = normalize_class_code(value)
    if len(normalized) < CLASS_CODE_MIN_LENGTH or len(normalized) > CLASS_CODE_MAX_LENGTH:
        raise ValueError(
            f"class_code length must be between {CLASS_CODE_MIN_LENGTH} and {CLASS_CODE_MAX_LENGTH} characters"
        )
    return normalized


def normalize_status(value: str) -> str:
    """Trim surrounding whitespace and uppercase status."""
    return _require_str(value, "status").strip().upper()


def validate_status(value: str) -> str:
    """Normalize and validate status against ALLOWED_STATUSES."""
    normalized = normalize_status(value)
    if normalized not in ALLOWED_STATUSES:
        raise ValueError(f"Invalid status '{value}'. Allowed values: {', '.join(ALLOWED_STATUSES)}")
    return normalized


def validate_student_payload(payload: dict[str, Any]) -> dict[str, str]:
    """Normalize and validate a full student payload dictionary."""
    if not isinstance(payload, dict):
        raise ValueError("Student payload must be a dictionary")

    raw_status = payload["status"] if "status" in payload else "ACTIVE"
    return {
        "student_id": validate_student_id(payload.get("student_id")),
        "full_name": validate_full_name(payload.get("full_name")),
        "email": validate_email(payload.get("email")),
        "class_code": validate_class_code(payload.get("class_code")),
        "status": validate_status(raw_status),
    }
