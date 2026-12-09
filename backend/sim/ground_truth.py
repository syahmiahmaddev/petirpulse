"""Ground-truth SQLite store (data/ground_truth.db).

ONLY this module may write ground_truth.db (TR-ARC-05, FR-SIM-09, ADR-7).
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import DateTime, Integer, String, Text, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

REPO_ROOT = Path(__file__).resolve().parents[2]
GROUND_TRUTH_DB_PATH = REPO_ROOT / "data" / "ground_truth.db"


class GroundTruthBase(DeclarativeBase):
    """Declarative base isolated to ground_truth.db."""


class GroundTruthRecord(GroundTruthBase):
    __tablename__ = "ground_truth"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scenario_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    asset_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    true_cause: Mapped[str] = mapped_column(String(64), nullable=False)
    fault_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")


def get_ground_truth_engine(db_path: Path | None = None) -> Engine:
    path = db_path or GROUND_TRUTH_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(
        f"sqlite:///{path}", future=True, connect_args={"check_same_thread": False}
    )


def init_ground_truth_db(db_path: Path | None = None) -> Engine:
    engine = get_ground_truth_engine(db_path)
    GroundTruthBase.metadata.create_all(bind=engine)
    return engine


def record_ground_truth(
    scenario_id: str,
    asset_id: str,
    true_cause: str,
    fault_start: datetime | None = None,
    failure_date: datetime | None = None,
    notes: str = "",
    db_path: Path | None = None,
) -> GroundTruthRecord:
    engine = init_ground_truth_db(db_path)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with Session(engine) as session:
        rec = GroundTruthRecord(
            scenario_id=scenario_id,
            asset_id=asset_id,
            true_cause=true_cause,
            fault_start=fault_start,
            failure_date=failure_date,
            notes=notes,
        )
        session.add(rec)
        session.commit()
        session.refresh(rec)
        _ = session_factory
        return rec
