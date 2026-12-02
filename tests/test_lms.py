"""Unit and API tests for LMS Service (:8002) and seed_data CLI."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import MetaData, select

from scripts.seed_data import main as seed_cli_main
from services.academic.database import create_academic_engine
from services.lms.database import LmsBase, create_lms_engine, create_session_factory, get_db, init_db
from services.lms.main import app
from services.lms.models import LmsStudent


@pytest.fixture()
def lms_test_client(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, object], None, None]:
    """Provide an isolated FastAPI TestClient backed by an in-memory SQLite DB."""
    test_engine = create_lms_engine("sqlite:///:memory:", echo=False)
    init_db(bind_engine=test_engine)
    TestingSessionLocal = create_session_factory(test_engine)
    monkeypatch.setattr("services.lms.main.init_db", lambda *args, **kwargs: None)

    def override_get_db() -> Generator:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client, TestingSessionLocal
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()


def _sample_payload(
    student_id: str = "SV001",
    full_name: str = "Nguyen Van An",
    email: str = "an.nguyen.old@example.edu.vn",
    class_code: str = "D22CQIS01",
    status: str = "ACTIVE",
    source_updated_at: str = "2026-12-02T10:00:00Z",
) -> dict[str, str]:
    return {
        "student_id": student_id,
        "full_name": full_name,
        "email": email,
        "class_code": class_code,
        "status": status,
        "source_updated_at": source_updated_at,
    }


def test_health_and_empty_students(lms_test_client: tuple[TestClient, object]) -> None:
    client, _ = lms_test_client

    health_res = client.get("/health")
    assert health_res.status_code == 200
    health_data = health_res.json()
    assert health_data["service"] == "lms-service"
    assert health_data["status"] == "UP"
    assert health_data["student_count"] == 0

    list_res = client.get("/api/v1/students")
    assert list_res.status_code == 200
    assert list_res.json() == {"source": "lms", "total": 0, "items": []}


def test_get_student_not_found(lms_test_client: tuple[TestClient, object]) -> None:
    client, _ = lms_test_client

    res = client.get("/api/v1/students/SV999")
    assert res.status_code == 404
    body = res.json()
    assert body["error_code"] == "STUDENT_NOT_FOUND"
    assert "SV999" in body["message"]


def test_sync_upsert_create_update_noop_idempotent(
    lms_test_client: tuple[TestClient, object],
) -> None:
    client, _ = lms_test_client

    # 1. CREATE -> 201
    create_res = client.put("/api/v1/sync/students/SV001", json=_sample_payload())
    assert create_res.status_code == 201
    create_data = create_res.json()
    assert create_data["action"] == "CREATE"
    assert create_data["previous_email"] is None
    assert create_data["student"]["student_id"] == "SV001"
    assert create_data["student"]["email"] == "an.nguyen.old@example.edu.vn"
    assert create_data["student"]["synced_at"].endswith("Z")
    first_synced_at = create_data["student"]["synced_at"]

    # Read back detail (case-insensitive student_id path) and list
    detail_res = client.get("/api/v1/students/sv001")
    assert detail_res.status_code == 200
    assert detail_res.json()["student_id"] == "SV001"

    # 2. UPDATE email -> 200
    update_payload = _sample_payload(
        email="  An.Nguyen.NEW@Example.EDU.VN ",
        source_updated_at="2026-12-02T10:05:00Z",
    )
    update_res = client.put("/api/v1/sync/students/SV001", json=update_payload)
    assert update_res.status_code == 200
    update_data = update_res.json()
    assert update_data["action"] == "UPDATE"
    assert update_data["previous_email"] == "an.nguyen.old@example.edu.vn"
    assert update_data["student"]["email"] == "an.nguyen.new@example.edu.vn"
    updated_synced_at = update_data["student"]["synced_at"]
    assert updated_synced_at >= first_synced_at

    # 3. NOOP idempotent re-run with unnormalized whitespace/casing -> 200 & no duplicate
    noop_payload = _sample_payload(
        student_id=" sv001 ",
        full_name="  Nguyen Van An  ",
        email="AN.NGUYEN.NEW@example.edu.vn",
        class_code=" D22CQIS01 ",
        status="active",
        source_updated_at="2026-12-02T10:05:00Z",
    )
    noop_res = client.put("/api/v1/sync/students/SV001", json=noop_payload)
    assert noop_res.status_code == 200
    noop_data = noop_res.json()
    assert noop_data["action"] == "NOOP"
    assert noop_data["previous_email"] == "an.nguyen.new@example.edu.vn"
    assert noop_data["student"]["synced_at"] == updated_synced_at

    health_res = client.get("/health")
    assert health_res.json()["student_count"] == 1


def test_sync_rejects_path_body_mismatch_400(
    lms_test_client: tuple[TestClient, object],
) -> None:
    client, _ = lms_test_client

    res = client.put(
        "/api/v1/sync/students/SV001",
        json=_sample_payload(student_id="SV002"),
    )
    assert res.status_code == 400
    assert res.json()["error_code"] == "STUDENT_ID_MISMATCH"


def test_sync_rejects_email_conflict_409(
    lms_test_client: tuple[TestClient, object],
) -> None:
    client, _ = lms_test_client

    assert (
        client.put(
            "/api/v1/sync/students/SV001",
            json=_sample_payload(student_id="SV001", email="sv1@example.edu.vn"),
        ).status_code
        == 201
    )
    assert (
        client.put(
            "/api/v1/sync/students/SV002",
            json=_sample_payload(student_id="SV002", email="sv2@example.edu.vn"),
        ).status_code
        == 201
    )

    conflict_res = client.put(
        "/api/v1/sync/students/SV002",
        json=_sample_payload(student_id="SV002", email="sv1@example.edu.vn"),
    )
    assert conflict_res.status_code == 409
    assert conflict_res.json()["error_code"] == "EMAIL_CONFLICT"

    # Existing record remains untouched
    sv2_res = client.get("/api/v1/students/SV002")
    assert sv2_res.json()["email"] == "sv2@example.edu.vn"


@pytest.mark.parametrize(
    "bad_overrides",
    [
        {"email": "email-sai-dinh-dang"},
        {"full_name": "   "},
        {"student_id": "INVALID99"},
        {"status": "SUSPENDED"},
        {"class_code": "A"},
    ],
)
def test_sync_rejects_invalid_payload_422_and_preserves_existing_data(
    lms_test_client: tuple[TestClient, object],
    bad_overrides: dict[str, str],
) -> None:
    client, _ = lms_test_client

    # Seed valid student first
    seed_res = client.put(
        "/api/v1/sync/students/SV003",
        json=_sample_payload(
            student_id="SV003",
            full_name="Le Hoang Cuong",
            email="cuong.le@example.edu.vn",
        ),
    )
    assert seed_res.status_code == 201

    bad_payload = _sample_payload(
        student_id="SV003",
        full_name="Le Hoang Cuong",
        email="cuong.le@example.edu.vn",
    )
    bad_payload.update(bad_overrides)

    bad_res = client.put("/api/v1/sync/students/SV003", json=bad_payload)
    assert bad_res.status_code == 422

    # Valid record in LMS must stay intact
    preserved = client.get("/api/v1/students/SV003").json()
    assert preserved["email"] == "cuong.le@example.edu.vn"
    assert preserved["full_name"] == "Le Hoang Cuong"
    assert preserved["status"] == "ACTIVE"


def test_seed_data_clean_and_demo_drift_modes(tmp_path: Path) -> None:
    academic_url = f"sqlite:///{(tmp_path / 'academic.db').as_posix()}"
    lms_url = f"sqlite:///{(tmp_path / 'lms.db').as_posix()}"

    # 1. Clean mode (run twice to verify repeatable reset)
    for _ in range(2):
        exit_code = seed_cli_main(
            [
                "--mode",
                "clean",
                "--academic-url",
                academic_url,
                "--lms-url",
                lms_url,
            ]
        )
        assert exit_code == 0

    acad_engine = create_academic_engine(academic_url)
    lms_engine = create_lms_engine(lms_url)
    try:
        acad_meta = MetaData()
        acad_meta.reflect(bind=acad_engine)
        acad_table = acad_meta.tables["students"]

        with acad_engine.connect() as conn:
            acad_rows = {
                row.student_id: row.email
                for row in conn.execute(select(acad_table.c.student_id, acad_table.c.email))
            }

        LmsSession = create_session_factory(lms_engine)
        with LmsSession() as db:
            lms_rows = {
                row.student_id: row.email
                for row in db.execute(select(LmsStudent)).scalars().all()
            }

        assert len(acad_rows) == 12
        assert len(lms_rows) == 12
        assert acad_rows == lms_rows

        # 2. Demo-drift mode
        exit_code = seed_cli_main(
            [
                "--mode",
                "demo-drift",
                "--academic-url",
                academic_url,
                "--lms-url",
                lms_url,
            ]
        )
        assert exit_code == 0

        with acad_engine.connect() as conn:
            acad_drift = {
                row.student_id: row.email
                for row in conn.execute(select(acad_table.c.student_id, acad_table.c.email))
            }
        with LmsSession() as db:
            lms_drift = {
                row.student_id: row.email
                for row in db.execute(select(LmsStudent)).scalars().all()
            }

        assert acad_drift["SV001"] == "sv1.new@gmail.com"
        assert acad_drift["SV002"] == "sv2.new@gmail.com"
        assert lms_drift["SV001"] == "sv1@gmail.com"
        assert lms_drift["SV002"] == "sv2@gmail.com"
        for sid in [f"SV{i:03d}" for i in range(3, 13)]:
            assert acad_drift[sid] == lms_drift[sid]
    finally:
        acad_engine.dispose()
        lms_engine.dispose()
