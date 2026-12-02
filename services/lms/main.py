"""FastAPI application for LMS Service (Downstream Consumer, :8002)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from typing import Any

from fastapi import Depends, FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from services.lms import models  # noqa: F401 - register ORM metadata before init_db
from services.lms.config import settings
from services.lms.database import get_db, init_db
from services.lms.schemas import (
    LmsErrorResponse,
    LmsHealthResponse,
    LmsStudentListResponse,
    LmsStudentOut,
    LmsSyncStudentRequest,
    LmsSyncStudentResponse,
)
from services.lms.service import (
    LmsDomainError,
    count_students,
    get_student,
    list_students,
    upsert_student,
)

logger = logging.getLogger("lms-service")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize LMS database tables on startup when DB is reachable."""
    try:
        init_db()
    except SQLAlchemyError as exc:  # pragma: no cover - allows test overrides without MySQL
        logger.warning("Skipping startup init_db because database is unreachable: %s", exc)
    yield


app = FastAPI(
    title="LMS Service (Downstream Consumer)",
    version="1.0.0",
    description="Independent LMS service managing lms_db and idempotent student sync.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(LmsDomainError)
async def lms_domain_error_handler(_request: Request, exc: LmsDomainError) -> JSONResponse:
    """Return structured error JSON matching contracts/lms-api.md."""
    return JSONResponse(
        status_code=exc.status_code,
        content=LmsErrorResponse(error_code=exc.error_code, message=exc.message).model_dump(),
    )


@app.get("/health", response_model=LmsHealthResponse, tags=["Health"])
def health_check(db: Session = Depends(get_db)) -> LmsHealthResponse:
    """Report LMS service health and current student count in lms_db."""
    total = count_students(db)
    return LmsHealthResponse(
        service=settings.service_name,
        status="UP",
        database=settings.database_name,
        student_count=total,
    )


@app.get("/api/v1/students", response_model=LmsStudentListResponse, tags=["Students"])
def get_all_students(db: Session = Depends(get_db)) -> LmsStudentListResponse:
    """List all students currently stored in lms_db."""
    students = list_students(db)
    return LmsStudentListResponse(
        source="lms",
        total=len(students),
        items=[LmsStudentOut.model_validate(item) for item in students],
    )


@app.get(
    "/api/v1/students/{student_id}",
    response_model=LmsStudentOut,
    responses={404: {"model": LmsErrorResponse}},
    tags=["Students"],
)
def get_student_detail(student_id: str, db: Session = Depends(get_db)) -> LmsStudentOut:
    """Get detail of a single student stored in lms_db."""
    student = get_student(db, student_id)
    return LmsStudentOut.model_validate(student)


@app.put(
    "/api/v1/sync/students/{student_id}",
    response_model=LmsSyncStudentResponse,
    responses={
        400: {"model": LmsErrorResponse},
        409: {"model": LmsErrorResponse},
    },
    tags=["Sync Receiver"],
)
def sync_student_upsert(
    student_id: str,
    payload: LmsSyncStudentRequest,
    db: Session = Depends(get_db),
) -> Any:
    """Receive one-way student sync payload with idempotent CREATE/UPDATE/NOOP handling."""
    action, previous_email, student = upsert_student(db, student_id, payload)
    body = LmsSyncStudentResponse(
        action=action,  # type: ignore[arg-type]
        previous_email=previous_email,
        student=LmsStudentOut.model_validate(student),
    )
    http_status = status.HTTP_201_CREATED if action == "CREATE" else status.HTTP_200_OK
    return JSONResponse(status_code=http_status, content=body.model_dump(mode="json"))
