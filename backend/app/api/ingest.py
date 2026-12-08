"""Edge ingest endpoints (EIR-05, FR-SG-04, FR-SD-07).

``POST /internal/edge/{message_type}`` validates the body against the shared v1
schema for that type and hands it to :class:`IngestService`. A malformed body is
a 422 with the error object; an unknown type is a 404. The router holds no
business logic (AI_CODING_RULES section 6).

``GET /internal/edge/dose-state`` lets a restarted edge resume from the dose the
core already holds (FR-SG-04).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.errors import ApiError
from backend.app.repositories import ops
from backend.app.services.ingest import MESSAGE_MODELS, IngestService

router = APIRouter(prefix="/internal/edge", tags=["internal"])

SessionDep = Annotated[Session, Depends(get_session)]
ConfigDep = Annotated[AppConfig, Depends(load_config)]


def _spd_ids(cfg: AppConfig) -> set[str]:
    ids = {asset.spd for asset in cfg.assets.values() if asset.spd is not None}
    return ids | {key for key, asset in cfg.assets.items() if asset.type == "spd"}


@router.post("/{message_type}", status_code=202)
def ingest(
    message_type: str, payload: dict[str, Any], session: SessionDep, cfg: ConfigDep
) -> dict[str, Any]:
    model = MESSAGE_MODELS.get(message_type)
    if model is None:
        raise ApiError(404, "unknown_message_type", f"unknown edge message type {message_type!r}")
    try:
        message = model.model_validate(payload)
    except ValidationError as exc:
        fields = [
            {"field": ".".join(str(part) for part in item["loc"]), "message": item["msg"]}
            for item in exc.errors()
        ]
        raise ApiError(
            422, "validation_error", "edge message failed schema validation", {"fields": fields}
        ) from exc
    return IngestService(session, cfg).handle(message_type, message)


@router.get("/dose-state")
def dose_state(session: SessionDep, cfg: ConfigDep) -> dict[str, Any]:
    assets, spds = ops.dose_totals(session, _spd_ids(cfg))
    return {"assets": assets, "spds": spds}


__all__ = ["router"]
