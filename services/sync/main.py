"""FastAPI application for Sync Service (Integration Middleware, :8003)."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import asynccontextmanager
import logging
from pathlib import Path
from typing import Any

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from services.sync import models  # noqa: F401 - register ORM metadata before init_db
from services.sync.clients import AcademicClient, IntegrationClientError, LmsClient
from services.sync.config import settings
from services.sync.database import get_db, init_db
from services.sync.engine import (
    compare_students,
    get_health_status,
    query_sync_logs,
    sync_all,
    sync_custom,
    sync_student,
)
from services.sync.schemas import (
    CompareResponse,
    CustomSyncRequest,
    CustomSyncResponse,
    SyncErrorResponse,
    SyncHealthResponse,
    SyncLogListResponse,
    SyncRunResponse,
    SyncTriggerRequest,
)

logger = logging.getLogger("sync-service")
STATIC_INDEX_FILE = Path(__file__).resolve().parent / "static" / "index.html"

_DASHBOARD_FALLBACK_HTML = """<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8" />
  <title>Sync Middleware (:8003)</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 720px; margin: 48px auto; padding: 0 16px; color: #1e293b; }
    code { background: #f1f5f9; padding: 2px 6px; border-radius: 4px; }
    a { color: #2563eb; }
  </style>
</head>
<body>
  <h1>Sync Middleware Service (:8003)</h1>
  <p>Integration Middleware đang hoạt động với <code>sync_db</code>.</p>
  <ul>
    <li><a href="/docs">Swagger API Docs (/docs)</a></li>
    <li><a href="/health">Health Check (/health)</a></li>
    <li><a href="/api/v1/compare">So sánh Academic vs LMS (/api/v1/compare)</a></li>
    <li><a href="/api/v1/sync/logs">Nhật ký đồng bộ (/api/v1/sync/logs)</a></li>
  </ul>
  <p><em>Trang Demo Dashboard đầy đủ sẽ hiển thị tại đây khi <code>services/sync/static/index.html</code> sẵn sàng.</em></p>
</body>
</html>
"""


def get_academic_client() -> Generator[AcademicClient, None, None]:
    """Yield configured HTTP client for Academic Service (:8001)."""
    client = AcademicClient(
        settings.academic_base_url,
        connect_timeout=settings.http_connect_timeout,
        read_timeout=settings.http_read_timeout,
        health_timeout=settings.health_timeout,
    )
    try:
        yield client
    finally:
        client.close()


def get_lms_client() -> Generator[LmsClient, None, None]:
    """Yield configured HTTP client for LMS Service (:8002)."""
    client = LmsClient(
        settings.lms_base_url,
        connect_timeout=settings.http_connect_timeout,
        read_timeout=settings.http_read_timeout,
        health_timeout=settings.health_timeout,
    )
    try:
        yield client
    finally:
        client.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize Sync database tables on startup when DB is reachable."""
    try:
        init_db()
    except SQLAlchemyError as exc:  # pragma: no cover - allows test overrides without MySQL
        logger.warning("Skipping startup init_db because database is unreachable: %s", exc)
    yield


app = FastAPI(
    title="Sync Middleware Service (Academic <-> LMS Integration)",
    version="1.0.0",
    description="Integration middleware coordinating one-way Academic -> LMS sync and audit logs in sync_db.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(IntegrationClientError)
async def integration_client_error_handler(
    _request: Request,
    exc: IntegrationClientError,
) -> JSONResponse:
    """Return structured JSON for dependency/client errors on /compare."""
    return JSONResponse(
        status_code=exc.status_code,
        content=SyncErrorResponse(
            error_code=exc.error_code,
            error_message=exc.message,
            message=exc.message,
        ).model_dump(),
    )


@app.get("/", include_in_schema=False)
def demo_dashboard() -> Any:
    """Serve static Demo Dashboard if present, otherwise a lightweight fallback page."""
    if STATIC_INDEX_FILE.is_file():
        return FileResponse(STATIC_INDEX_FILE, media_type="text/html")
    return HTMLResponse(content=_DASHBOARD_FALLBACK_HTML, status_code=200)


@app.get(
    "/health",
    response_model=SyncHealthResponse,
    responses={503: {"model": SyncHealthResponse}},
    tags=["Health"],
)
def health_check(
    db: Session = Depends(get_db),
    academic_client: AcademicClient = Depends(get_academic_client),
    lms_client: LmsClient = Depends(get_lms_client),
) -> JSONResponse:
    """Report Sync service DB health and dependency availability (Academic & LMS)."""
    http_status, body = get_health_status(db, academic_client, lms_client)
    return JSONResponse(status_code=http_status, content=body.model_dump())


@app.get(
    "/api/v1/compare",
    response_model=CompareResponse,
    responses={503: {"model": SyncErrorResponse}},
    tags=["Comparison"],
)
def compare_academic_and_lms(
    academic_client: AcademicClient = Depends(get_academic_client),
    lms_client: LmsClient = Depends(get_lms_client),
) -> CompareResponse:
    """Compare Academic (authoritative) vs LMS records to detect Data Silos."""
    return compare_students(academic_client, lms_client)


@app.post(
    "/api/v1/sync/all",
    response_model=SyncRunResponse,
    responses={503: {"model": SyncRunResponse}},
    tags=["Synchronization"],
)
def trigger_full_sync(
    payload: SyncTriggerRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    academic_client: AcademicClient = Depends(get_academic_client),
    lms_client: LmsClient = Depends(get_lms_client),
) -> JSONResponse:
    """Synchronize all students from Academic to LMS and persist audit logs."""
    triggered_by = payload.triggered_by if payload is not None else "operator"
    http_status, body = sync_all(
        db,
        academic_client,
        lms_client,
        triggered_by=triggered_by,
    )
    return JSONResponse(status_code=http_status, content=body.model_dump(mode="json"))


@app.post(
    "/api/v1/sync/students/{student_id}",
    response_model=SyncRunResponse,
    responses={
        404: {"model": SyncErrorResponse},
        422: {"model": SyncRunResponse},
        503: {"model": SyncRunResponse},
    },
    tags=["Synchronization"],
)
def trigger_single_student_sync(
    student_id: str,
    payload: SyncTriggerRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    academic_client: AcademicClient = Depends(get_academic_client),
    lms_client: LmsClient = Depends(get_lms_client),
) -> JSONResponse:
    """Synchronize a single student from Academic to LMS and persist audit logs."""
    triggered_by = payload.triggered_by if payload is not None else "operator"
    http_status, body = sync_student(
        db,
        academic_client,
        lms_client,
        student_id,
        triggered_by=triggered_by,
    )
    return JSONResponse(status_code=http_status, content=body.model_dump(mode="json"))


@app.post(
    "/api/v1/sync/custom",
    response_model=CustomSyncResponse,
    responses={
        409: {"model": CustomSyncResponse},
        422: {"model": CustomSyncResponse},
        503: {"model": CustomSyncResponse},
    },
    tags=["Synchronization"],
)
def trigger_custom_payload_sync(
    payload: CustomSyncRequest,
    db: Session = Depends(get_db),
    lms_client: LmsClient = Depends(get_lms_client),
) -> JSONResponse:
    """Validate and push a custom student payload (logs REJECTED on invalid input)."""
    http_status, body = sync_custom(db, lms_client, payload)
    return JSONResponse(status_code=http_status, content=body.model_dump(mode="json"))


@app.get(
    "/api/v1/sync/logs",
    response_model=SyncLogListResponse,
    tags=["Audit Logs"],
)
def list_sync_logs(
    student_id: str | None = Query(default=None, description="Filter logs by student_id"),
    status: str | None = Query(
        default=None,
        description="Filter logs by status (SUCCESS, UNCHANGED, REJECTED, FAILED)",
    ),
    limit: int = Query(default=50, ge=1, le=500, description="Max number of log rows to return"),
    db: Session = Depends(get_db),
) -> SyncLogListResponse:
    """Retrieve structured synchronization audit logs from sync_db."""
    try:
        return query_sync_logs(db, student_id=student_id, status=status, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
