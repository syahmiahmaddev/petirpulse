"""Sustainability ledger endpoint (FR-SUS-01..08, TR-SUS-01..04)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.ledger import build_ledger_summary

router = APIRouter(prefix="/api/ledger", tags=["ledger"])

SessionDep = Annotated[Session, Depends(get_session)]
ConfigDep = Annotated[AppConfig, Depends(load_config)]


@router.get("")
def ledger(session: SessionDep, cfg: ConfigDep) -> dict[str, Any]:
    """Return sustainability ledger estimates with assumptions (TR-SUS-01..04)."""
    return build_ledger_summary(session, cfg)


__all__ = ["router"]
