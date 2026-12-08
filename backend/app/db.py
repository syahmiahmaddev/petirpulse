"""SQLAlchemy 2.x engine, session management, and repository base class (TR-DAT-03, TR-DAT-05)."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import Any, Generic, TypeVar

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.app.config import REPO_ROOT, load_config

T = TypeVar("T")


class Base(DeclarativeBase):
    """Declarative base for operational PetirPulse tables."""


def _ensure_sqlite_dir(url: str) -> None:
    if url.startswith("sqlite:///"):
        db_path = Path(url.replace("sqlite:///", "", 1))
        db_path.parent.mkdir(parents=True, exist_ok=True)


def create_db_engine(database_url: str | None = None) -> Engine:
    url = database_url or load_config().env.database_url
    _ensure_sqlite_dir(url)
    connect_args: dict[str, Any] = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, future=True, connect_args=connect_args)

    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


engine = create_db_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db(target_engine: Engine | None = None) -> None:
    """Create all operational database tables if they do not exist."""
    import backend.app.models  # noqa: F401 — registers models on Base.metadata

    (REPO_ROOT / "data").mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=target_engine or engine)


def get_session() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


class BaseRepository(Generic[T]):
    """Generic SQLAlchemy repository base (TR-DAT-05)."""

    def __init__(self, session: Session, model: type[T]) -> None:
        self.session = session
        self.model = model

    def get(self, entity_id: Any) -> T | None:
        return self.session.get(self.model, entity_id)

    def list_all(self, limit: int = 100, offset: int = 0) -> list[T]:
        return list(self.session.query(self.model).offset(offset).limit(limit).all())

    def add(self, obj: T) -> T:
        self.session.add(obj)
        self.session.commit()
        self.session.refresh(obj)
        return obj

    def delete(self, obj: T) -> None:
        self.session.delete(obj)
        self.session.commit()
