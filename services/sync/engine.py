"""Synchronization, comparison, validation, and audit logging engine for Sync Service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
import uuid

from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from services.sync.clients import (
    AcademicClient,
    IntegrationClientError,
    LmsClient,
    SourceNotFoundError,
    SourceRejectedError,
    TargetRejectedError,
    TargetTimeoutError,
    TargetUnavailableError,
)
from services.sync.config import settings
from services.sync.models import SyncLogEntry, SyncRun
from services.sync.schemas import (
    CompareResponse,
    CompareStudentItem,
    CompareSummary,
    CustomSyncRequest,
    CustomSyncResponse,
    DependencyHealth,
    SyncErrorResponse,
    SyncHealthResponse,
    SyncLogEntryOut,
    SyncLogListResponse,
    SyncRunResponse,
    SyncStudentOutcome,
    SyncSummary,
)
from shared.validators import (
    normalize_class_code,
    normalize_email,
    normalize_full_name,
    normalize_status,
    normalize_student_id,
    validate_student_payload,
)

ALLOWED_LOG_STATUSES = ("SUCCESS", "UNCHANGED", "REJECTED", "FAILED")
COMPARED_BUSINESS_FIELDS = ("full_name", "email", "class_code", "status")


def _utc_now() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


def _truncate(text: str | None, max_len: int) -> str | None:
    if text is None:
        return None
    return text[:max_len]


def _safe_log_student_id(raw_value: Any) -> str:
    """Extract a loggable student_id up to 50 chars even when validation fails."""
    if isinstance(raw_value, str):
        cleaned = raw_value.strip().upper()
        if cleaned:
            return cleaned[:50]
    return "UNKNOWN"


def _safe_log_email(raw_value: Any) -> str | None:
    """Extract a loggable email string up to 150 chars even when invalid."""
    if isinstance(raw_value, str):
        cleaned = raw_value.strip()
        if cleaned:
            return cleaned[:150]
    return None


def _normalize_compare_record(record: dict[str, Any]) -> dict[str, str]:
    """Normalize student fields safely for comparison across Academic and LMS."""
    def _safe_norm(key: str, normalizer) -> str:
        val = record.get(key)
        if not isinstance(val, str):
            return "" if val is None else str(val).strip()
        return normalizer(val)

    return {
        "student_id": _safe_norm("student_id", normalize_student_id),
        "full_name": _safe_norm("full_name", normalize_full_name),
        "email": _safe_norm("email", normalize_email),
        "class_code": _safe_norm("class_code", normalize_class_code),
        "status": _safe_norm("status", normalize_status),
    }


def get_health_status(
    db: Session,
    academic_client: AcademicClient,
    lms_client: LmsClient,
) -> tuple[int, SyncHealthResponse]:
    """Verify sync_db connectivity and aggregate dependency availability."""
    db_up = True
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        db_up = False

    academic_up = academic_client.check_health()
    lms_up = lms_client.check_health()
    http_status = 200 if db_up else 503
    return http_status, SyncHealthResponse(
        service=settings.service_name,
        status="UP" if db_up else "DOWN",
        database=settings.database_name,
        dependencies=DependencyHealth(
            academic="UP" if academic_up else "DOWN",
            lms="UP" if lms_up else "DOWN",
        ),
    )


def compare_students(
    academic_client: AcademicClient,
    lms_client: LmsClient,
) -> CompareResponse:
    """Compare Academic (authoritative) vs LMS (downstream) records field-by-field."""
    academic_raw = academic_client.list_students()
    lms_raw = lms_client.list_students()

    lms_by_id: dict[str, dict[str, str]] = {}
    for item in lms_raw:
        norm = _normalize_compare_record(item)
        if norm["student_id"]:
            lms_by_id[norm["student_id"]] = norm

    academic_norm = [_normalize_compare_record(item) for item in academic_raw]
    academic_norm.sort(key=lambda item: item["student_id"])

    synced_count = 0
    out_of_sync_count = 0
    missing_count = 0
    items: list[CompareStudentItem] = []

    for acad in academic_norm:
        sid = acad["student_id"]
        lms = lms_by_id.get(sid)
        if lms is None:
            missing_count += 1
            items.append(
                CompareStudentItem(
                    student_id=sid,
                    full_name=acad["full_name"],
                    academic_email=acad["email"],
                    lms_email=None,
                    sync_state="MISSING_IN_LMS",
                    mismatched_fields=[],
                )
            )
            continue

        mismatched = [
            field for field in COMPARED_BUSINESS_FIELDS if acad[field] != lms[field]
        ]
        if mismatched:
            out_of_sync_count += 1
            sync_state = "OUT_OF_SYNC"
        else:
            synced_count += 1
            sync_state = "SYNCED"

        items.append(
            CompareStudentItem(
                student_id=sid,
                full_name=acad["full_name"],
                academic_email=acad["email"],
                lms_email=lms["email"],
                sync_state=sync_state,  # type: ignore[arg-type]
                mismatched_fields=mismatched,
            )
        )

    return CompareResponse(
        compared_at=_utc_now(),
        summary=CompareSummary(
            total_academic=len(academic_norm),
            total_lms=len(lms_raw),
            synced=synced_count,
            out_of_sync=out_of_sync_count,
            missing_in_lms=missing_count,
        ),
        items=items,
    )


def _persist_run_and_logs(
    db: Session,
    *,
    run_id: str,
    sync_mode: str,
    triggered_by: str,
    started_at: datetime,
    outcomes: list[SyncStudentOutcome],
) -> SyncRun:
    """Persist a SyncRun summary and its child SyncLogEntry rows atomically."""
    finished_at = _utc_now()
    success_count = sum(1 for item in outcomes if item.status == "SUCCESS")
    unchanged_count = sum(1 for item in outcomes if item.status == "UNCHANGED")
    rejected_count = sum(1 for item in outcomes if item.status == "REJECTED")
    failed_count = sum(1 for item in outcomes if item.status == "FAILED")

    run = SyncRun(
        run_id=run_id,
        sync_mode=sync_mode,
        triggered_by=triggered_by[:50],
        started_at=started_at,
        finished_at=finished_at,
        total_records=len(outcomes),
        success_count=success_count,
        unchanged_count=unchanged_count,
        rejected_count=rejected_count,
        failed_count=failed_count,
    )
    db.add(run)

    for outcome in outcomes:
        db.add(
            SyncLogEntry(
                run_id=run_id,
                timestamp=finished_at,
                student_id=outcome.student_id[:50],
                action=outcome.action,
                old_email=_truncate(outcome.old_email, 150),
                new_email=_truncate(outcome.new_email, 150),
                status=outcome.status,
                error_code=_truncate(outcome.error_code, 50),
                error_message=_truncate(outcome.error_message, 500),
            )
        )

    db.commit()
    db.refresh(run)
    return run


def _failed_outcome(
    student_id: str,
    error_code: str,
    error_message: str,
    *,
    new_email: str | None = None,
) -> SyncStudentOutcome:
    """Construct a standardized FAILED SyncStudentOutcome for infrastructure/lookup errors."""
    return SyncStudentOutcome(
        student_id=student_id,
        action="ERROR",
        old_email=None,
        new_email=new_email,
        status="FAILED",
        error_code=error_code,
        error_message=_truncate(error_message, 500),
    )


def _to_run_response(
    run: SyncRun,
    outcomes: list[SyncStudentOutcome],
    *,
    error_code: str | None = None,
    error_message: str | None = None,
) -> SyncRunResponse:
    return SyncRunResponse(
        run_id=run.run_id,
        sync_mode=run.sync_mode,  # type: ignore[arg-type]
        started_at=run.started_at,
        finished_at=run.finished_at,
        summary=SyncSummary(
            total_records=run.total_records,
            success_count=run.success_count,
            unchanged_count=run.unchanged_count,
            rejected_count=run.rejected_count,
            failed_count=run.failed_count,
        ),
        results=outcomes,
        error_code=error_code,
        error_message=error_message,
    )


def _push_single_record(
    lms_client: LmsClient,
    raw_student: dict[str, Any],
) -> tuple[SyncStudentOutcome, IntegrationClientError | None, int]:
    """Validate and push one student record to LMS without leaking exceptions.

    Returns ``(outcome, infra_error_if_any, suggested_http_status)``.
    """
    log_sid = _safe_log_student_id(raw_student.get("student_id"))
    log_email = _safe_log_email(raw_student.get("email"))

    try:
        normalized = validate_student_payload(raw_student)
    except ValueError as exc:
        outcome = SyncStudentOutcome(
            student_id=log_sid,
            action="VALIDATE",
            old_email=None,
            new_email=log_email,
            status="REJECTED",
            error_code="INVALID_DATA",
            error_message=_truncate(str(exc), 500),
        )
        return outcome, None, 422

    lms_payload: dict[str, Any] = {
        **normalized,
        "source_updated_at": raw_student.get("updated_at") or raw_student.get("source_updated_at"),
    }

    try:
        resp = lms_client.upsert_student(normalized["student_id"], lms_payload)
    except TargetRejectedError as exc:
        action = "VALIDATE" if exc.status_code == 422 else "ERROR"
        outcome = SyncStudentOutcome(
            student_id=normalized["student_id"],
            action=action,  # type: ignore[arg-type]
            old_email=None,
            new_email=normalized["email"],
            status="REJECTED",
            error_code=exc.error_code,
            error_message=_truncate(exc.message, 500),
        )
        return outcome, None, exc.status_code
    except (TargetUnavailableError, TargetTimeoutError) as exc:
        outcome = _failed_outcome(
            normalized["student_id"],
            exc.error_code,
            exc.message,
            new_email=normalized["email"],
        )
        return outcome, exc, 503

    lms_action = str(resp.get("action", "UPDATE")).upper()
    if lms_action not in ("CREATE", "UPDATE", "NOOP"):
        lms_action = "UPDATE"
    log_status = "UNCHANGED" if lms_action == "NOOP" else "SUCCESS"

    outcome = SyncStudentOutcome(
        student_id=normalized["student_id"],
        action=lms_action,  # type: ignore[arg-type]
        old_email=resp.get("previous_email"),
        new_email=normalized["email"],
        status=log_status,  # type: ignore[arg-type]
        error_code=None,
        error_message=None,
    )
    return outcome, None, 200


def sync_all(
    db: Session,
    academic_client: AcademicClient,
    lms_client: LmsClient,
    *,
    triggered_by: str = "operator",
) -> tuple[int, SyncRunResponse]:
    """Execute one-way full synchronization Academic -> LMS with fail-fast resilience."""
    run_id = str(uuid.uuid4())
    started_at = _utc_now()

    try:
        academic_students = academic_client.list_students()
    except IntegrationClientError as exc:
        failure = _failed_outcome("SYSTEM", exc.error_code, exc.message)
        run = _persist_run_and_logs(
            db,
            run_id=run_id,
            sync_mode="FULL",
            triggered_by=triggered_by,
            started_at=started_at,
            outcomes=[failure],
        )
        return exc.status_code, _to_run_response(
            run,
            [failure],
            error_code=exc.error_code,
            error_message=exc.message,
        )

    outcomes: list[SyncStudentOutcome] = []
    infra_error: IntegrationClientError | None = None

    for raw_student in academic_students:
        if infra_error is not None:
            # Fail fast once LMS connectivity/timeout is already broken to stay < 5s.
            outcomes.append(
                _failed_outcome(
                    _safe_log_student_id(raw_student.get("student_id")),
                    infra_error.error_code,
                    infra_error.message,
                    new_email=_safe_log_email(raw_student.get("email")),
                )
            )
            continue

        outcome, err, _ = _push_single_record(lms_client, raw_student)
        outcomes.append(outcome)
        if err is not None:
            infra_error = err

    run = _persist_run_and_logs(
        db,
        run_id=run_id,
        sync_mode="FULL",
        triggered_by=triggered_by,
        started_at=started_at,
        outcomes=outcomes,
    )

    if infra_error is not None:
        return 503, _to_run_response(
            run,
            outcomes,
            error_code=infra_error.error_code,
            error_message=infra_error.message,
        )

    return 200, _to_run_response(run, outcomes)


def sync_student(
    db: Session,
    academic_client: AcademicClient,
    lms_client: LmsClient,
    student_id: str,
    *,
    triggered_by: str = "operator",
) -> tuple[int, SyncRunResponse | SyncErrorResponse]:
    """Synchronize a single student from Academic to LMS and persist audit trail."""
    run_id = str(uuid.uuid4())
    started_at = _utc_now()
    lookup_id = _safe_log_student_id(student_id)

    try:
        raw_student = academic_client.get_student(lookup_id)
    except (SourceNotFoundError, SourceRejectedError) as exc:
        is_rejected = isinstance(exc, SourceRejectedError)
        status_label = "REJECTED" if is_rejected else "FAILED"
        outcome = SyncStudentOutcome(
            student_id=lookup_id,
            action="VALIDATE" if is_rejected else "ERROR",
            old_email=None,
            new_email=None,
            status=status_label,
            error_code=exc.error_code,
            error_message=_truncate(exc.message, 500),
        )
        _persist_run_and_logs(
            db,
            run_id=run_id,
            sync_mode="SINGLE",
            triggered_by=triggered_by,
            started_at=started_at,
            outcomes=[outcome],
        )
        return exc.status_code, SyncErrorResponse(
            run_id=run_id,
            student_id=lookup_id,
            status=status_label,
            error_code=exc.error_code,
            error_message=exc.message,
            message=exc.message,
        )
    except IntegrationClientError as exc:
        outcome = _failed_outcome(lookup_id, exc.error_code, exc.message)
        run = _persist_run_and_logs(
            db,
            run_id=run_id,
            sync_mode="SINGLE",
            triggered_by=triggered_by,
            started_at=started_at,
            outcomes=[outcome],
        )
        return 503, _to_run_response(
            run,
            [outcome],
            error_code=exc.error_code,
            error_message=exc.message,
        )

    outcome, infra_error, http_status = _push_single_record(lms_client, raw_student)
    run = _persist_run_and_logs(
        db,
        run_id=run_id,
        sync_mode="SINGLE",
        triggered_by=triggered_by,
        started_at=started_at,
        outcomes=[outcome],
    )

    if infra_error is not None or http_status != 200:
        err_code = infra_error.error_code if infra_error is not None else outcome.error_code
        err_msg = infra_error.message if infra_error is not None else outcome.error_message
        return (503 if infra_error is not None else http_status), _to_run_response(
            run,
            [outcome],
            error_code=err_code,
            error_message=err_msg,
        )

    return 200, _to_run_response(run, [outcome])


def sync_custom(
    db: Session,
    lms_client: LmsClient,
    payload: CustomSyncRequest,
) -> tuple[int, CustomSyncResponse]:
    """Validate and push a custom payload to demonstrate rejection logging (422 REJECTED)."""
    run_id = str(uuid.uuid4())
    started_at = _utc_now()
    raw_triggered = payload.triggered_by
    triggered_by = (
        raw_triggered.strip()[:50]
        if isinstance(raw_triggered, str) and raw_triggered.strip()
        else "custom"
    )

    raw_student = {
        "student_id": payload.student_id,
        "full_name": payload.full_name,
        "email": payload.email,
        "class_code": payload.class_code,
        "status": payload.status,
        "source_updated_at": payload.source_updated_at,
    }

    outcome, _, http_status = _push_single_record(lms_client, raw_student)
    _persist_run_and_logs(
        db,
        run_id=run_id,
        sync_mode="CUSTOM_PAYLOAD",
        triggered_by=triggered_by,
        started_at=started_at,
        outcomes=[outcome],
    )

    lms_modified = outcome.status == "SUCCESS"
    response = CustomSyncResponse(
        run_id=run_id,
        student_id=outcome.student_id,
        status=outcome.status,
        action=outcome.action,
        old_email=outcome.old_email,
        new_email=outcome.new_email,
        error_code=outcome.error_code,
        error_message=outcome.error_message,
        lms_modified=lms_modified,
    )
    return http_status, response


def query_sync_logs(
    db: Session,
    *,
    student_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
) -> SyncLogListResponse:
    """Query structured audit logs ordered newest-first with optional filters."""
    conditions = []
    if student_id is not None and student_id.strip():
        conditions.append(SyncLogEntry.student_id == student_id.strip().upper())

    if status is not None and status.strip():
        normalized_status = status.strip().upper()
        if normalized_status not in ALLOWED_LOG_STATUSES:
            raise ValueError(
                f"Invalid status filter '{status}'. Allowed: {', '.join(ALLOWED_LOG_STATUSES)}"
            )
        conditions.append(SyncLogEntry.status == normalized_status)

    count_stmt = select(func.count()).select_from(SyncLogEntry)
    rows_stmt = select(SyncLogEntry)
    if conditions:
        count_stmt = count_stmt.where(*conditions)
        rows_stmt = rows_stmt.where(*conditions)

    total = int(db.execute(count_stmt).scalar_one())
    rows_stmt = rows_stmt.order_by(SyncLogEntry.timestamp.desc(), SyncLogEntry.id.desc()).limit(limit)
    rows = list(db.execute(rows_stmt).scalars().all())

    return SyncLogListResponse(
        total=total,
        items=[SyncLogEntryOut.model_validate(row) for row in rows],
    )
