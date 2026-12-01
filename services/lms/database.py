"""Isolated SQLAlchemy 2.0 database layer for LMS Service.

Bound exclusively to ``lms_db`` via ``LMS_DATABASE_URL``.
Supports MySQL 8.x in runtime/demo environments and isolated SQLite
databases in automated pytest runs.
"""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from services.lms.config import settings


class LmsBase(DeclarativeBase):
    """Declarative base for ORM models owned by LMS Service."""


Base = LmsBase


def create_lms_engine(
    database_url: str | None = None,
    *,
    echo: bool | None = None,
) -> Engine:
    """Create a SQLAlchemy engine bound strictly to the LMS database."""
    url = database_url or settings.database_url
    sql_echo = settings.db_echo if echo is None else echo

    engine_kwargs: dict[str, object] = {
        "echo": sql_echo,
        "future": True,
    }

    if url.startswith("sqlite"):
        engine_kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url or url.rstrip("/") == "sqlite://":
            engine_kwargs["poolclass"] = StaticPool
    else:
        engine_kwargs["pool_pre_ping"] = True
        engine_kwargs["pool_recycle"] = 3600

    return create_engine(url, **engine_kwargs)


def create_session_factory(bind_engine: Engine) -> sessionmaker[Session]:
    """Create a configured SQLAlchemy session factory."""
    return sessionmaker(
        bind=bind_engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )


engine: Engine = create_lms_engine()
SessionLocal: sessionmaker[Session] = create_session_factory(engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped LMS DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(bind_engine: Engine | None = None) -> None:
    """Create all tables registered on LMS ``LmsBase.metadata``."""
    target_engine = bind_engine or engine
    LmsBase.metadata.create_all(bind=target_engine)


def check_db_connection(bind_engine: Engine | None = None) -> bool:
    """Verify connectivity to ``lms_db`` with a lightweight SELECT 1."""
    target_engine = bind_engine or engine
    with target_engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return True
