"""Sustainability ledger endpoint: a labelled stub until Phase 7 (FR-SUS-01..03).

The phase prompt asks for ``GET /api/ledger`` now and the metrics in Phase 7. The
endpoint therefore says plainly that nothing is computed yet, instead of
returning zeros that would look like measurements. The emission factor is
reported as configured or not; it is never invented (TR-SUS-03).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from backend.app.config import AppConfig, load_config

router = APIRouter(prefix="/api/ledger", tags=["ledger"])

ConfigDep = Annotated[AppConfig, Depends(load_config)]


@router.get("")
def ledger(cfg: ConfigDep) -> dict[str, Any]:
    factor = cfg.ledger.grid_emission_factor_kg_per_kwh
    return {
        "available": False,
        "reason": "The sustainability ledger is built in Phase 7; no metrics are computed yet.",
        "metrics": [],
        # Every ledger figure carries this label once the ledger exists.
        "label": "estimate",
        "emission_factor": {
            "kg_per_kwh": factor,
            "source": cfg.ledger.emission_factor_source,
            "year": cfg.ledger.emission_factor_year,
            "configured": factor is not None,
            "message": None if factor is not None else "emission factor not configured",
        },
    }


__all__ = ["router"]
