"""End-to-end integration tests for Sync Service (:8003) across 3 isolated DBs."""

from __future__ import annotations

import time

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from scripts.seed_data import load_seed_dataset, seed_databases
from services.sync.clients import AcademicClient
from services.sync.config import SyncSettings, get_settings
from services.sync.database import get_db as sync_get_db
from services.sync.main import app as sync_app, get_academic_client
from services.sync.models import SyncLogEntry, SyncRun
from tests.conftest import IsolatedE2EContext


def _seed_isolated(ctx: IsolatedE2EContext, mode: str = "clean") -> dict:
    return seed_databases(
        mode=mode,
        academic_database_url=ctx.academic_db_url,
        lms_database_url=ctx.lms_db_url,
    )


def test_true_silo_isolation_in_sync_config() -> None:
    """Sync config must stay strictly scoped to sync_db (Constitution Principle I)."""
    cfg = get_settings()
    assert isinstance(cfg, SyncSettings)
    assert not hasattr(cfg, "academic_database_url")
    assert not hasattr(cfg, "lms_database_url")
    assert "sync_db" in cfg.database_name


def test_health_reports_up_and_dependency_outages_with_200(
    isolated_e2e: IsolatedE2EContext,
) -> None:
    res_up = isolated_e2e.sync_client.get("/health")
    assert res_up.status_code == 200
    assert res_up.json()["service"] == "sync-service"
    assert res_up.json()["status"] == "UP"
    assert res_up.json()["dependencies"] == {"academic": "UP", "lms": "UP"}

    isolated_e2e.lms_transport.mode = "down"
    res_lms_down = isolated_e2e.sync_client.get("/health")
    assert res_lms_down.status_code == 200
    assert res_lms_down.json()["status"] == "UP"
    assert res_lms_down.json()["dependencies"] == {"academic": "UP", "lms": "DOWN"}

    isolated_e2e.lms_transport.mode = "up"
    isolated_e2e.academic_transport.mode = "timeout"
    res_acad_down = isolated_e2e.sync_client.get("/health")
    assert res_acad_down.status_code == 200
    assert res_acad_down.json()["dependencies"] == {"academic": "DOWN", "lms": "UP"}


def test_dashboard_root_endpoint_serves_html(isolated_e2e: IsolatedE2EContext) -> None:
    res = isolated_e2e.sync_client.get("/")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]


def test_demo_drift_seed_and_compare_before_sync(
    isolated_e2e: IsolatedE2EContext,
) -> None:
    seed_summary = _seed_isolated(isolated_e2e, mode="demo-drift")
    assert seed_summary["academic_count"] == 12
    assert seed_summary["lms_count"] == 12
    assert seed_summary["drifted_student_ids"] == ["SV001", "SV002"]

    compare_res = isolated_e2e.sync_client.get("/api/v1/compare")
    assert compare_res.status_code == 200
    data = compare_res.json()
    assert data["compared_at"].endswith("Z")
    assert data["summary"] == {
        "total_academic": 12,
        "total_lms": 12,
        "synced": 10,
        "out_of_sync": 2,
        "missing_in_lms": 0,
    }
    by_id = {item["student_id"]: item for item in data["items"]}
    assert by_id["SV001"]["sync_state"] == "OUT_OF_SYNC"
    assert by_id["SV001"]["mismatched_fields"] == ["email"]
    assert by_id["SV001"]["academic_email"] != by_id["SV001"]["lms_email"]
    assert by_id["SV002"]["sync_state"] == "OUT_OF_SYNC"
    assert by_id["SV003"]["sync_state"] == "SYNCED"


def test_full_e2e_email_change_sync_audit_logs_and_idempotency(
    isolated_e2e: IsolatedE2EContext,
) -> None:
    _seed_isolated(isolated_e2e, mode="clean")
    students, _ = load_seed_dataset()
    sv1_old_email = next(s["email"] for s in students if s["student_id"] == "SV001")
    sv1_new_email = "sv1.updated@example.edu.vn"

    # 1. Confirm clean initial state
    initial_cmp = isolated_e2e.sync_client.get("/api/v1/compare").json()
    assert initial_cmp["summary"]["synced"] == 12
    assert initial_cmp["summary"]["out_of_sync"] == 0

    # 2. Mutate email on Academic (with messy case/whitespace to verify normalization)
    acad_upd = isolated_e2e.academic_client.put(
        "/api/v1/students/SV001/email",
        json={"email": f"  {sv1_new_email.upper()}  "},
    )
    assert acad_upd.status_code == 200

    # 3. Verify Data Silo before sync
    before_cmp = isolated_e2e.sync_client.get("/api/v1/compare").json()
    assert before_cmp["summary"]["out_of_sync"] == 1
    before_sv1 = next(i for i in before_cmp["items"] if i["student_id"] == "SV001")
    assert before_sv1["academic_email"] == sv1_new_email
    assert before_sv1["lms_email"] == sv1_old_email
    assert before_sv1["sync_state"] == "OUT_OF_SYNC"

    # 4. Run full sync -> 1 UPDATE + 11 NOOP
    sync_res = isolated_e2e.sync_client.post(
        "/api/v1/sync/all",
        json={"triggered_by": "pytest-e2e"},
    )
    assert sync_res.status_code == 200
    sync_data = sync_res.json()
    assert sync_data["sync_mode"] == "FULL"
    assert sync_data["summary"] == {
        "total_records": 12,
        "success_count": 1,
        "unchanged_count": 11,
        "rejected_count": 0,
        "failed_count": 0,
    }
    sv1_result = next(r for r in sync_data["results"] if r["student_id"] == "SV001")
    assert sv1_result["action"] == "UPDATE"
    assert sv1_result["old_email"] == sv1_old_email
    assert sv1_result["new_email"] == sv1_new_email
    assert sv1_result["status"] == "SUCCESS"

    # 5. Verify LMS updated & Compare shows 12/12 SYNCED
    lms_sv1 = isolated_e2e.lms_client.get("/api/v1/students/SV001").json()
    assert lms_sv1["email"] == sv1_new_email

    after_cmp = isolated_e2e.sync_client.get("/api/v1/compare").json()
    assert after_cmp["summary"]["synced"] == 12
    assert after_cmp["summary"]["out_of_sync"] == 0

    # 6. Query audit logs for SV001
    logs_res = isolated_e2e.sync_client.get("/api/v1/sync/logs?student_id=SV001&status=SUCCESS")
    assert logs_res.status_code == 200
    logs_data = logs_res.json()
    assert logs_data["total"] == 1
    assert logs_data["items"][0]["action"] == "UPDATE"
    assert logs_data["items"][0]["old_email"] == sv1_old_email
    assert logs_data["items"][0]["new_email"] == sv1_new_email
    assert logs_data["items"][0]["timestamp"].endswith("Z")

    # 7. Idempotent second run (empty POST body supported)
    second_res = isolated_e2e.sync_client.post("/api/v1/sync/all")
    assert second_res.status_code == 200
    second_data = second_res.json()
    assert second_data["summary"] == {
        "total_records": 12,
        "success_count": 0,
        "unchanged_count": 12,
        "rejected_count": 0,
        "failed_count": 0,
    }
    assert isolated_e2e.lms_client.get("/health").json()["student_count"] == 12


def test_new_student_in_academic_shows_missing_and_syncs_via_create(
    isolated_e2e: IsolatedE2EContext,
) -> None:
    _seed_isolated(isolated_e2e, mode="clean")

    create_res = isolated_e2e.academic_client.post(
        "/api/v1/students",
        json={
            "student_id": "SV013",
            "full_name": "Tran Minh Khoa",
            "email": "khoa.tran@example.edu.vn",
            "class_code": "D22CQIS02",
            "status": "ACTIVE",
        },
    )
    assert create_res.status_code == 201

    before_cmp = isolated_e2e.sync_client.get("/api/v1/compare").json()
    assert before_cmp["summary"]["total_academic"] == 13
    assert before_cmp["summary"]["total_lms"] == 12
    assert before_cmp["summary"]["missing_in_lms"] == 1
    sv13_cmp = next(i for i in before_cmp["items"] if i["student_id"] == "SV013")
    assert sv13_cmp["sync_state"] == "MISSING_IN_LMS"
    assert sv13_cmp["lms_email"] is None

    single_sync = isolated_e2e.sync_client.post("/api/v1/sync/students/SV013")
    assert single_sync.status_code == 200
    single_data = single_sync.json()
    assert single_data["sync_mode"] == "SINGLE"
    assert single_data["results"][0]["action"] == "CREATE"
    assert single_data["results"][0]["old_email"] is None
    assert single_data["results"][0]["status"] == "SUCCESS"

    lms_sv13 = isolated_e2e.lms_client.get("/api/v1/students/SV013")
    assert lms_sv13.status_code == 200
    assert lms_sv13.json()["email"] == "khoa.tran@example.edu.vn"


def test_compare_detects_non_email_field_drift(
    isolated_e2e: IsolatedE2EContext,
) -> None:
    _seed_isolated(isolated_e2e, mode="clean")
    students, _ = load_seed_dataset()
    sv4 = next(s for s in students if s["student_id"] == "SV004")

    upd = isolated_e2e.academic_client.put(
        "/api/v1/students/SV004",
        json={
            "full_name": "Nguyen Sinh Vien Bon",
            "email": sv4["email"],
            "class_code": sv4["class_code"],
            "status": "GRADUATED",
        },
    )
    assert upd.status_code == 200

    cmp_data = isolated_e2e.sync_client.get("/api/v1/compare").json()
    sv4_item = next(i for i in cmp_data["items"] if i["student_id"] == "SV004")
    assert sv4_item["sync_state"] == "OUT_OF_SYNC"
    assert sv4_item["mismatched_fields"] == ["full_name", "status"]

    res = isolated_e2e.sync_client.post("/api/v1/sync/students/SV004")
    assert res.status_code == 200
    assert res.json()["results"][0]["action"] == "UPDATE"


def test_compare_returns_503_when_dependency_unavailable(
    isolated_e2e: IsolatedE2EContext,
) -> None:
    isolated_e2e.lms_transport.mode = "down"
    res_lms = isolated_e2e.sync_client.get("/api/v1/compare")
    assert res_lms.status_code == 503
    assert res_lms.json()["error_code"] == "TARGET_UNAVAILABLE"

    isolated_e2e.lms_transport.mode = "up"
    isolated_e2e.academic_transport.mode = "down"
    res_acad = isolated_e2e.sync_client.get("/api/v1/compare")
    assert res_acad.status_code == 503
    assert res_acad.json()["error_code"] == "SOURCE_UNAVAILABLE"


def test_lms_down_and_timeout_failures_log_failed_and_recover_on_restart(
    isolated_e2e: IsolatedE2EContext,
) -> None:
    _seed_isolated(isolated_e2e, mode="clean")
    students, _ = load_seed_dataset()
    sv2_old_email = next(s["email"] for s in students if s["student_id"] == "SV002")
    sv2_new_email = "sv2.recovery@example.edu.vn"

    assert (
        isolated_e2e.academic_client.put(
            "/api/v1/students/SV002/email",
            json={"email": sv2_new_email},
        ).status_code
        == 200
    )

    # 1. Stop LMS -> single sync fails 503 TARGET_UNAVAILABLE with FAILED log
    isolated_e2e.lms_transport.mode = "down"
    fail_single = isolated_e2e.sync_client.post("/api/v1/sync/students/SV002")
    assert fail_single.status_code == 503
    fail_body = fail_single.json()
    assert fail_body["error_code"] == "TARGET_UNAVAILABLE"
    assert fail_body["summary"]["failed_count"] == 1
    assert fail_body["results"][0]["status"] == "FAILED"

    # 2. Timeout during full sync -> fail fast < 5s, 503 TARGET_TIMEOUT, 12 FAILED logs
    isolated_e2e.lms_transport.mode = "timeout"
    t0 = time.monotonic()
    fail_all = isolated_e2e.sync_client.post("/api/v1/sync/all")
    elapsed = time.monotonic() - t0
    assert elapsed < 5.0
    assert fail_all.status_code == 503
    assert fail_all.json()["error_code"] == "TARGET_TIMEOUT"
    assert fail_all.json()["summary"]["failed_count"] == 12

    failed_logs = isolated_e2e.sync_client.get("/api/v1/sync/logs?status=FAILED").json()
    assert failed_logs["total"] == 13

    # 3. Restore LMS -> verify old email stayed intact, then sync recovers cleanly
    isolated_e2e.lms_transport.mode = "up"
    assert isolated_e2e.lms_client.get("/api/v1/students/SV002").json()["email"] == sv2_old_email

    recover_res = isolated_e2e.sync_client.post("/api/v1/sync/students/SV002")
    assert recover_res.status_code == 200
    assert recover_res.json()["results"][0]["status"] == "SUCCESS"
    assert isolated_e2e.lms_client.get("/api/v1/students/SV002").json()["email"] == sv2_new_email


def test_single_sync_missing_source_student_404_logs_failed(
    isolated_e2e: IsolatedE2EContext,
) -> None:
    _seed_isolated(isolated_e2e, mode="clean")

    res = isolated_e2e.sync_client.post("/api/v1/sync/students/SV999")
    assert res.status_code == 404
    body = res.json()
    assert body["error_code"] == "SOURCE_NOT_FOUND"
    assert body["status"] == "FAILED"
    assert body["student_id"] == "SV999"

    logs = isolated_e2e.sync_client.get("/api/v1/sync/logs?student_id=SV999&status=FAILED").json()
    assert logs["total"] == 1
    assert logs["items"][0]["error_code"] == "SOURCE_NOT_FOUND"


@pytest.mark.parametrize(
    "bad_fields",
    [
        {"email": "email-khong-hop-le"},
        {"full_name": "   "},
        {"full_name": None},
        {"student_id": "INVALID99"},
        {"status": "SUSPENDED"},
        {"class_code": "A"},
    ],
)
def test_custom_invalid_payload_422_logs_rejected_and_preserves_lms(
    isolated_e2e: IsolatedE2EContext,
    bad_fields: dict[str, object],
) -> None:
    _seed_isolated(isolated_e2e, mode="clean")
    students, _ = load_seed_dataset()
    sv3 = next(s for s in students if s["student_id"] == "SV003")

    payload: dict[str, object] = {
        "student_id": "SV003",
        "full_name": sv3["full_name"],
        "email": sv3["email"],
        "class_code": sv3["class_code"],
        "status": sv3["status"],
        "triggered_by": "postman",
    }
    payload.update(bad_fields)

    res = isolated_e2e.sync_client.post("/api/v1/sync/custom", json=payload)
    assert res.status_code == 422
    data = res.json()
    assert data["status"] == "REJECTED"
    assert data["error_code"] == "INVALID_DATA"
    assert data["lms_modified"] is False
    assert data["run_id"]

    # LMS data must stay intact
    preserved = isolated_e2e.lms_client.get("/api/v1/students/SV003").json()
    assert preserved["email"] == sv3["email"]
    assert preserved["full_name"] == sv3["full_name"]

    rejected_logs = isolated_e2e.sync_client.get("/api/v1/sync/logs?status=REJECTED").json()
    assert rejected_logs["total"] == 1
    assert rejected_logs["items"][0]["action"] == "VALIDATE"
    assert rejected_logs["items"][0]["error_code"] == "INVALID_DATA"


def test_custom_valid_payload_and_email_conflict_409(
    isolated_e2e: IsolatedE2EContext,
) -> None:
    _seed_isolated(isolated_e2e, mode="clean")
    students, _ = load_seed_dataset()
    sv1 = next(s for s in students if s["student_id"] == "SV001")
    sv2 = next(s for s in students if s["student_id"] == "SV002")

    # Conflict: try setting SV002's email to SV001's existing email -> 409 REJECTED
    conflict_res = isolated_e2e.sync_client.post(
        "/api/v1/sync/custom",
        json={
            "student_id": "SV002",
            "full_name": sv2["full_name"],
            "email": sv1["email"],
            "class_code": sv2["class_code"],
            "status": "ACTIVE",
        },
    )
    assert conflict_res.status_code == 409
    assert conflict_res.json()["status"] == "REJECTED"
    assert conflict_res.json()["error_code"] == "EMAIL_CONFLICT"
    assert conflict_res.json()["lms_modified"] is False

    # Valid custom payload updates LMS -> 200 SUCCESS
    ok_res = isolated_e2e.sync_client.post(
        "/api/v1/sync/custom",
        json={
            "student_id": "SV002",
            "full_name": sv2["full_name"],
            "email": "sv2.custom@example.edu.vn",
            "class_code": sv2["class_code"],
            "status": "ACTIVE",
        },
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["status"] == "SUCCESS"
    assert ok_res.json()["lms_modified"] is True


def test_logs_query_filters_limit_and_audit_run_integrity(
    isolated_e2e: IsolatedE2EContext,
) -> None:
    _seed_isolated(isolated_e2e, mode="demo-drift")
    isolated_e2e.sync_client.post("/api/v1/sync/all")

    limited = isolated_e2e.sync_client.get("/api/v1/sync/logs?limit=5").json()
    assert limited["total"] == 12
    assert len(limited["items"]) == 5

    unchanged = isolated_e2e.sync_client.get("/api/v1/sync/logs?status=unchanged").json()
    assert unchanged["total"] == 10

    bad_filter = isolated_e2e.sync_client.get("/api/v1/sync/logs?status=BOGUS")
    assert bad_filter.status_code == 422

    with isolated_e2e.sync_session_factory() as db:
        runs = list(db.execute(select(SyncRun)).scalars().all())
        logs = list(db.execute(select(SyncLogEntry)).scalars().all())
        assert len(runs) == 1
        assert runs[0].total_records == 12
        assert runs[0].success_count == 2
        assert runs[0].unchanged_count == 10
        assert len(logs) == 12


def test_health_returns_503_down_when_sync_db_unreachable(
    isolated_e2e: IsolatedE2EContext,
) -> None:
    class _BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception("db down"))

    prev_override = sync_app.dependency_overrides[sync_get_db]
    sync_app.dependency_overrides[sync_get_db] = lambda: _BrokenSession()
    try:
        res = isolated_e2e.sync_client.get("/health")
        assert res.status_code == 503
        body = res.json()
        assert body["status"] == "DOWN"
        assert body["dependencies"] == {"academic": "UP", "lms": "UP"}
    finally:
        sync_app.dependency_overrides[sync_get_db] = prev_override


def test_single_sync_handles_422_from_academic_as_rejected_not_503(
    isolated_e2e: IsolatedE2EContext,
) -> None:
    mock_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            422,
            json={"error_code": "INVALID_DATA", "message": "Invalid student_id format"},
        )
    )
    prev_override = sync_app.dependency_overrides[get_academic_client]
    sync_app.dependency_overrides[get_academic_client] = (
        lambda: AcademicClient("http://academic.test", transport=mock_transport)
    )
    try:
        res = isolated_e2e.sync_client.post("/api/v1/sync/students/BAD_ID")
        assert res.status_code == 422
        body = res.json()
        assert body["status"] == "REJECTED"
        assert body["error_code"] == "INVALID_DATA"
    finally:
        sync_app.dependency_overrides[get_academic_client] = prev_override

    logs = isolated_e2e.sync_client.get("/api/v1/sync/logs?student_id=BAD_ID&status=REJECTED").json()
    assert logs["total"] == 1
    assert logs["items"][0]["action"] == "VALIDATE"
