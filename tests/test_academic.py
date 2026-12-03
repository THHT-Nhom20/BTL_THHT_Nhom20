from __future__ import annotations

import json
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from services.academic.database import (
    Base,
    create_academic_engine,
    create_session_factory,
    get_db,
)
from services.academic.main import create_app
from services.academic.schemas import StudentCreateRequest, StudentEmailUpdateRequest


@pytest.fixture()
def academic_client() -> Generator[TestClient, None, None]:
    test_engine = create_academic_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(bind=test_engine)
    TestingSessionLocal = create_session_factory(test_engine)

    def _override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db

    with TestClient(app) as client:
        yield client

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()


def _sample_student(
    student_id: str = "SV001",
    full_name: str = "Nguyễn Sinh Viên 1",
    email: str = "sv1@gmail.com",
    class_code: str = "B24DCCC001",
    status: str = "ACTIVE",
) -> dict[str, str]:
    return {
        "student_id": student_id,
        "full_name": full_name,
        "email": email,
        "class_code": class_code,
        "status": status,
    }


def test_health_check_empty_and_with_students(academic_client: TestClient) -> None:
    resp = academic_client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["service"] == "academic-service"
    assert body["status"] == "UP"
    assert body["database"] == "academic_db"
    assert body["student_count"] == 0

    create_resp = academic_client.post("/api/v1/students", json=_sample_student())
    assert create_resp.status_code == 201

    resp_after = academic_client.get("/health")
    assert resp_after.status_code == 200
    assert resp_after.json()["student_count"] == 1


def test_create_list_and_get_student_with_normalization(
    academic_client: TestClient,
) -> None:
    payload = {
        "student_id": "  sv002  ",
        "full_name": "  Nguyễn Sinh Viên 2  ",
        "email": "  SV2@Gmail.COM  ",
        "class_code": "  B24DCCC002  ",
        "status": "  active  ",
    }
    create_resp = academic_client.post("/api/v1/students", json=payload)
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["student_id"] == "SV002"
    assert created["full_name"] == "Nguyễn Sinh Viên 2"
    assert created["email"] == "sv2@gmail.com"
    assert created["class_code"] == "B24DCCC002"
    assert created["status"] == "ACTIVE"
    assert created["created_at"].endswith("Z")
    assert created["updated_at"].endswith("Z")

    resp_sv001 = academic_client.post(
        "/api/v1/students",
        json={
            "student_id": "SV001",
            "full_name": "Nguyễn Sinh Viên 1",
            "email": "sv1@gmail.com",
            "class_code": "B24DCCC001",
        },
    )
    assert resp_sv001.status_code == 201
    assert resp_sv001.json()["status"] == "ACTIVE"

    list_resp = academic_client.get("/api/v1/students")
    assert list_resp.status_code == 200
    list_body = list_resp.json()
    assert list_body["source"] == "academic"
    assert list_body["total"] == 2
    assert [item["student_id"] for item in list_body["items"]] == ["SV001", "SV002"]

    get_resp = academic_client.get("/api/v1/students/sv002")
    assert get_resp.status_code == 200
    assert get_resp.json()["email"] == "sv2@gmail.com"


def test_get_student_not_found_matches_contract(academic_client: TestClient) -> None:
    resp = academic_client.get("/api/v1/students/SV999")
    assert resp.status_code == 404
    assert resp.json() == {
        "error_code": "STUDENT_NOT_FOUND",
        "message": "Student SV999 not found in Academic database",
    }


def test_create_duplicate_student_id_and_email_returns_409(
    academic_client: TestClient,
) -> None:
    first = academic_client.post("/api/v1/students", json=_sample_student())
    assert first.status_code == 201

    dup_id = academic_client.post(
        "/api/v1/students",
        json=_sample_student(
            student_id="sv001",
            email="different@gmail.com",
        ),
    )
    assert dup_id.status_code == 409
    assert dup_id.json()["error_code"] == "DUPLICATE_STUDENT_ID"

    dup_email = academic_client.post(
        "/api/v1/students",
        json=_sample_student(
            student_id="SV002",
            email="SV1@GMAIL.COM",
        ),
    )
    assert dup_email.status_code == 409
    assert dup_email.json()["error_code"] == "EMAIL_CONFLICT"


@pytest.mark.parametrize(
    "bad_payload",
    [
        _sample_student(student_id="ABC001"),
        _sample_student(student_id="SV12"),
        _sample_student(student_id=""),
        _sample_student(full_name="   "),
        _sample_student(full_name="A"),
        _sample_student(email="not-an-email"),
        _sample_student(email=""),
        _sample_student(email="sv 1@gmail.com"),
        _sample_student(class_code="X"),
        _sample_student(status="SUSPENDED"),
        {"student_id": "SV001", "full_name": "Missing Email"},
    ],
)
def test_create_invalid_student_returns_422(
    academic_client: TestClient,
    bad_payload: dict[str, str],
) -> None:
    resp = academic_client.post("/api/v1/students", json=bad_payload)
    assert resp.status_code == 422


def test_update_email_success_self_noop_conflict_not_found_and_invalid(
    academic_client: TestClient,
) -> None:
    academic_client.post("/api/v1/students", json=_sample_student("SV001", email="sv1@gmail.com"))
    academic_client.post("/api/v1/students", json=_sample_student("SV002", email="sv2@gmail.com"))

    resp = academic_client.put(
        "/api/v1/students/sv001/email",
        json={"email": "  SV1.NEW@Gmail.COM  "},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["message"] == "Student email updated in Academic (Authoritative Source)"
    assert body["previous_email"] == "sv1@gmail.com"
    assert body["student"]["student_id"] == "SV001"
    assert body["student"]["email"] == "sv1.new@gmail.com"

    same_resp = academic_client.put(
        "/api/v1/students/SV001/email",
        json={"email": "sv1.new@gmail.com"},
    )
    assert same_resp.status_code == 200
    assert same_resp.json()["previous_email"] == "sv1.new@gmail.com"

    conflict_resp = academic_client.put(
        "/api/v1/students/SV001/email",
        json={"email": "SV2@gmail.com"},
    )
    assert conflict_resp.status_code == 409
    assert conflict_resp.json()["error_code"] == "EMAIL_CONFLICT"

    invalid_resp = academic_client.put(
        "/api/v1/students/SV001/email",
        json={"email": "email-khong-hop-le"},
    )
    assert invalid_resp.status_code == 422

    missing_resp = academic_client.put(
        "/api/v1/students/SV999/email",
        json={"email": "ghost@gmail.com"},
    )
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error_code"] == "STUDENT_NOT_FOUND"

    current = academic_client.get("/api/v1/students/SV001").json()
    assert current["email"] == "sv1.new@gmail.com"


def test_update_full_profile_success_conflict_not_found_and_invalid(
    academic_client: TestClient,
) -> None:
    academic_client.post("/api/v1/students", json=_sample_student("SV001", email="sv1@gmail.com"))
    academic_client.post("/api/v1/students", json=_sample_student("SV002", email="sv2@gmail.com"))

    update_resp = academic_client.put(
        "/api/v1/students/SV001",
        json={
            "full_name": "  Nguyễn Sinh Viên 1 Updated ",
            "email": "SV1.UPDATED@GMAIL.COM",
            "class_code": "B24DCCC009",
            "status": "graduated",
        },
    )
    assert update_resp.status_code == 200
    updated = update_resp.json()
    assert updated["student_id"] == "SV001"
    assert updated["full_name"] == "Nguyễn Sinh Viên 1 Updated"
    assert updated["email"] == "sv1.updated@gmail.com"
    assert updated["class_code"] == "B24DCCC009"
    assert updated["status"] == "GRADUATED"

    conflict_resp = academic_client.put(
        "/api/v1/students/SV001",
        json={
            "full_name": "Nguyễn Sinh Viên 1 Updated",
            "email": "sv2@gmail.com",
            "class_code": "B24DCCC009",
            "status": "ACTIVE",
        },
    )
    assert conflict_resp.status_code == 409
    assert conflict_resp.json()["error_code"] == "EMAIL_CONFLICT"

    not_found_resp = academic_client.put(
        "/api/v1/students/SV999",
        json={
            "full_name": "Ghost Student",
            "email": "ghost@gmail.com",
            "class_code": "B24DCCC009",
            "status": "ACTIVE",
        },
    )
    assert not_found_resp.status_code == 404

    invalid_resp = academic_client.put(
        "/api/v1/students/SV001",
        json={
            "full_name": "Nguyễn Sinh Viên 1",
            "email": "bad-email",
            "class_code": "B24DCCC009",
            "status": "ACTIVE",
        },
    )
    assert invalid_resp.status_code == 422


def test_seed_dataset_matches_academic_validation_rules() -> None:
    seed_path = Path(__file__).resolve().parent.parent / "data" / "seed_students.json"
    data = json.loads(seed_path.read_text(encoding="utf-8"))

    students = data["students"]
    assert len(students) >= 10

    seen_ids: set[str] = set()
    seen_emails: set[str] = set()
    for raw in students:
        validated = StudentCreateRequest.model_validate(raw)
        assert validated.student_id not in seen_ids
        assert validated.email not in seen_emails
        seen_ids.add(validated.student_id)
        seen_emails.add(validated.email)

    for sid, drift_email in data.get("demo_drift_overrides", {}).items():
        assert sid in seen_ids
        StudentEmailUpdateRequest.model_validate({"email": drift_email})
