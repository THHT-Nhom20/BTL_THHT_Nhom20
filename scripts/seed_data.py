"""Repeatable CLI script to seed or reset synthetic student data across Academic and LMS DBs.

Usage:
    python scripts/seed_data.py --mode clean
    python scripts/seed_data.py --mode demo-drift
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import Column, DateTime, Engine, MetaData, String, Table, delete, insert

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.academic.config import settings as academic_settings  # noqa: E402
from services.academic.database import Base as AcademicBase  # noqa: E402
from services.academic.database import create_academic_engine  # noqa: E402
from services.lms.config import settings as lms_settings  # noqa: E402
from services.lms.database import LmsBase, create_lms_engine  # noqa: E402
from services.lms.models import LmsStudent  # noqa: E402
from shared.validators import validate_email, validate_student_id, validate_student_payload  # noqa: E402

DEFAULT_SEED_FILE = PROJECT_ROOT / "data" / "seed_students.json"


def _resolve_academic_students_table(academic_engine: Engine) -> Table:
    """Resolve or create the Academic ``students`` table matching data-model.md."""
    try:
        import services.academic.models  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        pass

    if "students" in AcademicBase.metadata.tables:
        AcademicBase.metadata.create_all(bind=academic_engine)
        return AcademicBase.metadata.tables["students"]

    fallback_metadata = MetaData()
    students_table = Table(
        "students",
        fallback_metadata,
        Column("student_id", String(20), primary_key=True, nullable=False),
        Column("full_name", String(100), nullable=False),
        Column("email", String(150), unique=True, nullable=False),
        Column("class_code", String(30), nullable=False),
        Column("status", String(20), nullable=False, default="ACTIVE"),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("updated_at", DateTime(timezone=True), nullable=False),
    )
    fallback_metadata.create_all(bind=academic_engine)
    return students_table


def load_seed_dataset(seed_file: Path = DEFAULT_SEED_FILE) -> tuple[list[dict[str, str]], dict[str, str]]:
    """Load and validate synthetic students and drift overrides from JSON."""
    raw = json.loads(seed_file.read_text(encoding="utf-8"))
    raw_students: list[dict[str, Any]] = raw.get("students", [])
    if len(raw_students) < 10:
        raise ValueError(f"Seed dataset must contain at least 10 students, got {len(raw_students)}")

    students = [validate_student_payload(item) for item in raw_students]

    raw_overrides: dict[str, str] = raw.get("demo_drift_overrides", {})
    overrides = {
        validate_student_id(sid): validate_email(email)
        for sid, email in raw_overrides.items()
    }
    return students, overrides


def seed_databases(
    mode: str = "clean",
    *,
    academic_database_url: str | None = None,
    lms_database_url: str | None = None,
    seed_file: Path = DEFAULT_SEED_FILE,
) -> dict[str, Any]:
    """Reset and populate ``academic_db`` and ``lms_db`` independently."""
    if mode not in {"clean", "demo-drift"}:
        raise ValueError(f"Unsupported mode '{mode}'. Expected 'clean' or 'demo-drift'.")

    students, overrides = load_seed_dataset(seed_file)
    base_time = datetime.now(timezone.utc).replace(microsecond=0)
    drift_time = base_time + timedelta(minutes=5)

    acad_url = academic_database_url or os.getenv("ACADEMIC_DATABASE_URL", academic_settings.database_url)
    lms_url = lms_database_url or os.getenv("LMS_DATABASE_URL", lms_settings.database_url)

    academic_engine = create_academic_engine(acad_url)
    lms_engine = create_lms_engine(lms_url)

    try:
        academic_table = _resolve_academic_students_table(academic_engine)
        LmsBase.metadata.create_all(bind=lms_engine)
        lms_table = LmsStudent.__table__

        academic_rows: list[dict[str, Any]] = []
        lms_rows: list[dict[str, Any]] = []
        drifted_ids: list[str] = []

        for student in students:
            sid = student["student_id"]
            is_drifted = mode == "demo-drift" and sid in overrides
            academic_email = overrides[sid] if is_drifted else student["email"]
            if is_drifted:
                drifted_ids.append(sid)

            academic_rows.append(
                {
                    "student_id": sid,
                    "full_name": student["full_name"],
                    "email": academic_email,
                    "class_code": student["class_code"],
                    "status": student["status"],
                    "created_at": base_time,
                    "updated_at": drift_time if is_drifted else base_time,
                }
            )
            lms_rows.append(
                {
                    "student_id": sid,
                    "full_name": student["full_name"],
                    "email": student["email"],
                    "class_code": student["class_code"],
                    "status": student["status"],
                    "source_updated_at": base_time,
                    "synced_at": base_time,
                }
            )

        with academic_engine.begin() as conn:
            conn.execute(delete(academic_table))
            conn.execute(insert(academic_table), academic_rows)

        with lms_engine.begin() as conn:
            conn.execute(delete(lms_table))
            conn.execute(insert(lms_table), lms_rows)

        return {
            "mode": mode,
            "academic_count": len(academic_rows),
            "lms_count": len(lms_rows),
            "drifted_student_ids": drifted_ids,
        }
    finally:
        academic_engine.dispose()
        lms_engine.dispose()


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Seed or reset synthetic student records for Academic and LMS databases."
    )
    parser.add_argument(
        "--mode",
        choices=["clean", "demo-drift"],
        default="clean",
        help="'clean' = 12 matching students; 'demo-drift' = SV001 & SV002 drifted in academic_db.",
    )
    parser.add_argument(
        "--academic-url",
        default=None,
        help="Optional override for ACADEMIC_DATABASE_URL.",
    )
    parser.add_argument(
        "--lms-url",
        default=None,
        help="Optional override for LMS_DATABASE_URL.",
    )
    parser.add_argument(
        "--seed-file",
        type=Path,
        default=DEFAULT_SEED_FILE,
        help="Path to synthetic seed_students.json file.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    summary = seed_databases(
        mode=args.mode,
        academic_database_url=args.academic_url,
        lms_database_url=args.lms_url,
        seed_file=args.seed_file,
    )
    print(
        f"[seed_data] mode={summary['mode']} | "
        f"academic_db={summary['academic_count']} students | "
        f"lms_db={summary['lms_count']} students | "
        f"drifted={summary['drifted_student_ids']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
