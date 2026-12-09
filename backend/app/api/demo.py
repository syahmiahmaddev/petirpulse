"""Demo-only helpers (DEMO_MODE): seed the technician phone with labelled demo jobs."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.api.sim import enforce_demo_mode
from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.services import demo_seed

router = APIRouter(prefix="/api/demo", tags=["demo"], dependencies=[Depends(enforce_demo_mode)])

SessionDep = Annotated[Session, Depends(get_session)]
ConfigDep = Annotated[AppConfig, Depends(load_config)]


@router.post("/technician-seed", status_code=201)
def technician_seed(session: SessionDep, cfg: ConfigDep) -> dict[str, Any]:
    """Create the demo work orders and inspection history that are not there yet."""
    return demo_seed.seed(session, cfg)


__all__ = ["router"]
