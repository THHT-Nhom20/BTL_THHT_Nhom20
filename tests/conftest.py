"""Shared pytest fixtures spinning up 3 isolated SQLite DBs and FastAPI apps.

Provides clean Silo-isolated test environments for Academic (:8001),
LMS (:8002), and Sync (:8003), wired together via an in-process httpx
transport with controllable failure/timeout injection.
"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass
from datetime import datetime, timezone
import importlib
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
import httpx
from pydantic import BaseModel, Field, field_validator
import pytest
from sqlalchemy import Column, DateTime, MetaData, String, Table, insert, select, update

from services.academic.database import create_academic_engine
from services.lms.database import (
    create_lms_engine,
    create_session_factory as create_lms_session_factory,
    get_db as lms_get_db,
    init_db as lms_init_db,
)
from services.lms.main import app as lms_app
from services.sync.clients import AcademicClient, LmsClient
from services.sync.database import (
    create_session_factory as create_sync_session_factory,
    create_sync_engine,
    get_db as sync_get_db,
    init_db as sync_init_db,
)
from services.sync.main import (
    app as sync_app,
    get_academic_client,
    get_lms_client,
)
from shared.validators import (
    normalize_student_id,
    validate_class_code,
    validate_email,
    validate_full_name,
    validate_status,
    validate_student_id,
)


class ControllableTransport(httpx.BaseTransport):
    """Sync httpx transport delegating to a FastAPI TestClient or simulating outages."""

    def __init__(self, test_client: TestClient) -> None:
        self._test_client = test_client
        self.mode: str = "up"  # "up" | "down" | "timeout"

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if self.mode == "down":
            raise httpx.ConnectError(
                f"Simulated connection refused for {request.url}",
                request=request,
            )
        if self.mode == "timeout":
            raise httpx.ReadTimeout(
                f"Simulated read timeout for {request.url}",
                request=request,
            )
        forwarded_headers = {
            k: v
            for k, v in request.headers.items()
            if k.lower() not in {"host", "content-length"}
        }
        path_with_query = request.url.raw_path.decode("ascii")
        res = self._test_client.request(
            method=request.method,
            url=path_with_query,
            headers=forwarded_headers,
            content=request.content,
        )
        return httpx.Response(
            status_code=res.status_code,
            headers=res.headers,
            content=res.content,
            request=request,
        )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class _StubAcademicError(Exception):
    def __init__(self, error_code: str, message: str, status_code: int) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code


class _StubEmailUpdate(BaseModel):
    email: str

    @field_validator("email", mode="before")
    @classmethod
    def _v_email(cls, val: object) -> str:
        return validate_email(val)  # type: ignore[arg-type]


class _StubStudentUpdate(_StubEmailUpdate):
    full_name: str
    class_code: str
    status: str = Field(default="ACTIVE")

    @field_validator("full_name", mode="before")
    @classmethod
    def _v_name(cls, val: object) -> str:
        return validate_full_name(val)  # type: ignore[arg-type]

    @field_validator("class_code", mode="before")
    @classmethod
    def _v_cls(cls, val: object) -> str:
        return validate_class_code(val)  # type: ignore[arg-type]

    @field_validator("status", mode="before")
    @classmethod
    def _v_status(cls, val: object) -> str:
        return validate_status(val)  # type: ignore[arg-type]


class _StubStudentCreate(_StubStudentUpdate):
    student_id: str

    @field_validator("student_id", mode="before")
    @classmethod
    def _v_sid(cls, val: object) -> str:
        return validate_student_id(val)  # type: ignore[arg-type]


def _build_contract_academic_app(academic_engine) -> FastAPI:
    """Create an isolated contract-compliant Academic test app when services.academic.main is absent.

    Uses a dedicated MetaData backed by the isolated academic_test.db so
    AcademicBase.metadata remains untouched and zero files in services/academic are created.
    """
    meta = MetaData()
    students_table = Table(
        "students",
        meta,
        Column("student_id", String(20), primary_key=True, nullable=False),
        Column("full_name", String(100), nullable=False),
        Column("email", String(150), unique=True, nullable=False),
        Column("class_code", String(30), nullable=False),
        Column("status", String(20), nullable=False, default="ACTIVE"),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("updated_at", DateTime(timezone=True), nullable=False),
    )
    meta.create_all(bind=academic_engine)

    def _row_to_dict(row: Any) -> dict[str, Any]:
        return {
            "student_id": row.student_id,
            "full_name": row.full_name,
            "email": row.email,
            "class_code": row.class_code,
            "status": row.status,
            "created_at": _format_utc(row.created_at),
            "updated_at": _format_utc(row.updated_at),
        }

    def _require_student(conn: Any, sid: str) -> Any:
        row = conn.execute(select(students_table).where(students_table.c.student_id == sid)).first()
        if row is None:
            raise _StubAcademicError(
                "STUDENT_NOT_FOUND",
                f"Student {sid} not found in Academic database",
                404,
            )
        return row

    def _ensure_unique_email(conn: Any, email: str, sid: str) -> None:
        conflict = conn.execute(
            select(students_table).where(
                students_table.c.email == email,
                students_table.c.student_id != sid,
            )
        ).first()
        if conflict is not None:
            raise _StubAcademicError("EMAIL_CONFLICT", f"Email {email} already assigned", 409)

    fallback_app = FastAPI(title="Academic Contract Stub (Test Isolation)")

    @fallback_app.exception_handler(_StubAcademicError)
    async def _err_handler(_req: Request, exc: _StubAcademicError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error_code": exc.error_code, "message": exc.message},
        )

    @fallback_app.get("/health")
    def _health() -> dict[str, Any]:
        with academic_engine.connect() as conn:
            rows = conn.execute(select(students_table.c.student_id)).all()
        return {
            "service": "academic-service",
            "status": "UP",
            "database": "academic_test",
            "student_count": len(rows),
        }

    @fallback_app.get("/api/v1/students")
    def _list_students() -> dict[str, Any]:
        with academic_engine.connect() as conn:
            rows = conn.execute(
                select(students_table).order_by(students_table.c.student_id.asc())
            ).all()
        items = [_row_to_dict(r) for r in rows]
        return {"source": "academic", "total": len(items), "items": items}

    @fallback_app.get("/api/v1/students/{student_id}")
    def _get_student(student_id: str) -> dict[str, Any]:
        sid = normalize_student_id(student_id)
        with academic_engine.connect() as conn:
            row = _require_student(conn, sid)
        return _row_to_dict(row)

    @fallback_app.post("/api/v1/students", status_code=201)
    def _create_student(payload: _StubStudentCreate) -> dict[str, Any]:
        now = _utc_now()
        with academic_engine.begin() as conn:
            existing_id = conn.execute(
                select(students_table).where(students_table.c.student_id == payload.student_id)
            ).first()
            if existing_id is not None:
                raise _StubAcademicError("STUDENT_ID_CONFLICT", f"Student {payload.student_id} already exists", 409)
            _ensure_unique_email(conn, payload.email, payload.student_id)
            conn.execute(
                insert(students_table).values(
                    student_id=payload.student_id,
                    full_name=payload.full_name,
                    email=payload.email,
                    class_code=payload.class_code,
                    status=payload.status,
                    created_at=now,
                    updated_at=now,
                )
            )
            created = _require_student(conn, payload.student_id)
        return _row_to_dict(created)

    @fallback_app.put("/api/v1/students/{student_id}/email")
    def _update_email(student_id: str, payload: _StubEmailUpdate) -> dict[str, Any]:
        sid = normalize_student_id(student_id)
        now = _utc_now()
        with academic_engine.begin() as conn:
            existing = _require_student(conn, sid)
            _ensure_unique_email(conn, payload.email, sid)
            previous_email = existing.email
            conn.execute(
                update(students_table)
                .where(students_table.c.student_id == sid)
                .values(email=payload.email, updated_at=now)
            )
            updated = _require_student(conn, sid)
        return {
            "message": "Student email updated in Academic (Authoritative Source)",
            "previous_email": previous_email,
            "student": _row_to_dict(updated),
        }

    @fallback_app.put("/api/v1/students/{student_id}")
    def _update_student(student_id: str, payload: _StubStudentUpdate) -> dict[str, Any]:
        sid = normalize_student_id(student_id)
        now = _utc_now()
        with academic_engine.begin() as conn:
            _require_student(conn, sid)
            _ensure_unique_email(conn, payload.email, sid)
            conn.execute(
                update(students_table)
                .where(students_table.c.student_id == sid)
                .values(
                    full_name=payload.full_name,
                    email=payload.email,
                    class_code=payload.class_code,
                    status=payload.status,
                    updated_at=now,
                )
            )
            updated = _require_student(conn, sid)
        return _row_to_dict(updated)

    return fallback_app


def _resolve_academic_app(
    academic_engine,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[FastAPI, bool]:
    """Use real services.academic.main:app when available; fallback to contract stub otherwise."""
    try:
        importlib.import_module("services.academic.models")
        academic_main = importlib.import_module("services.academic.main")
        academic_db = importlib.import_module("services.academic.database")
    except ModuleNotFoundError:
        return _build_contract_academic_app(academic_engine), False

    real_app: FastAPI = academic_main.app
    academic_db.init_db(bind_engine=academic_engine)
    session_factory = academic_db.create_session_factory(academic_engine)
    if hasattr(academic_main, "init_db"):
        monkeypatch.setattr(academic_main, "init_db", lambda *args, **kwargs: None)

    def _override_academic_db() -> Generator:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    real_app.dependency_overrides[academic_db.get_db] = _override_academic_db
    return real_app, True


@dataclass
class IsolatedE2EContext:
    """Bundle of 3 isolated SQLite DB URLs, TestClients, and outage simulators."""

    academic_db_url: str
    lms_db_url: str
    sync_db_url: str
    academic_client: TestClient
    lms_client: TestClient
    sync_client: TestClient
    academic_transport: ControllableTransport
    lms_transport: ControllableTransport
    sync_session_factory: Any


@pytest.fixture()
def isolated_e2e(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[IsolatedE2EContext, None, None]:
    """Spin up 3 completely isolated SQLite DBs and FastAPI TestClients."""
    academic_url = f"sqlite:///{(tmp_path / 'academic_test.db').as_posix()}"
    lms_url = f"sqlite:///{(tmp_path / 'lms_test.db').as_posix()}"
    sync_url = f"sqlite:///{(tmp_path / 'sync_test.db').as_posix()}"

    academic_engine = create_academic_engine(academic_url, echo=False)
    lms_engine = create_lms_engine(lms_url, echo=False)
    sync_engine = create_sync_engine(sync_url, echo=False)

    lms_init_db(bind_engine=lms_engine)
    sync_init_db(bind_engine=sync_engine)

    LmsSessionLocal = create_lms_session_factory(lms_engine)
    SyncSessionLocal = create_sync_session_factory(sync_engine)

    monkeypatch.setattr("services.lms.main.init_db", lambda *args, **kwargs: None)
    monkeypatch.setattr("services.sync.main.init_db", lambda *args, **kwargs: None)

    def _override_lms_db() -> Generator:
        db = LmsSessionLocal()
        try:
            yield db
        finally:
            db.close()

    def _override_sync_db() -> Generator:
        db = SyncSessionLocal()
        try:
            yield db
        finally:
            db.close()

    lms_app.dependency_overrides[lms_get_db] = _override_lms_db
    sync_app.dependency_overrides[sync_get_db] = _override_sync_db

    academic_app, uses_real_academic = _resolve_academic_app(academic_engine, monkeypatch)

    try:
        with (
            TestClient(academic_app) as acad_tc,
            TestClient(lms_app) as lms_tc,
            TestClient(sync_app) as sync_tc,
        ):
            academic_transport = ControllableTransport(acad_tc)
            lms_transport = ControllableTransport(lms_tc)

            def _override_academic_http_client() -> Generator[AcademicClient, None, None]:
                client = AcademicClient("http://academic.test", transport=academic_transport)
                try:
                    yield client
                finally:
                    client.close()

            def _override_lms_http_client() -> Generator[LmsClient, None, None]:
                client = LmsClient("http://lms.test", transport=lms_transport)
                try:
                    yield client
                finally:
                    client.close()

            sync_app.dependency_overrides[get_academic_client] = _override_academic_http_client
            sync_app.dependency_overrides[get_lms_client] = _override_lms_http_client

            yield IsolatedE2EContext(
                academic_db_url=academic_url,
                lms_db_url=lms_url,
                sync_db_url=sync_url,
                academic_client=acad_tc,
                lms_client=lms_tc,
                sync_client=sync_tc,
                academic_transport=academic_transport,
                lms_transport=lms_transport,
                sync_session_factory=SyncSessionLocal,
            )
    finally:
        sync_app.dependency_overrides.clear()
        lms_app.dependency_overrides.clear()
        if uses_real_academic:
            academic_app.dependency_overrides.clear()
        academic_engine.dispose()
        lms_engine.dispose()
        sync_engine.dispose()
