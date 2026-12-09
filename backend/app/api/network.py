"""Link status, lane counters, and connectivity tickets (FR-NET-01..08)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.app.config import AppConfig, load_config
from backend.app.db import get_session
from backend.app.models import ByteCounterModel, LinkStatusModel, Ticket

router = APIRouter(prefix="/api/link-status", tags=["network"])

SessionDep = Annotated[Session, Depends(get_session)]
ConfigDep = Annotated[AppConfig, Depends(load_config)]


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (
        value.replace(tzinfo=UTC).isoformat()
        if value.tzinfo is None
        else value.astimezone(UTC).isoformat()
    )


@router.get("")
def link_status(session: SessionDep, cfg: ConfigDep) -> dict[str, Any]:
    """Latest link health per node, per-lane byte counters, and connectivity tickets (EIR-04)."""
    nodes: dict[str, LinkStatusModel] = {}
    for row in session.scalars(select(LinkStatusModel).order_by(LinkStatusModel.id.asc())):
        nodes[row.node_id] = row  # later rows overwrite earlier ones

    latest: ByteCounterModel | None = session.scalars(
        select(ByteCounterModel).order_by(desc(ByteCounterModel.id)).limit(1)
    ).first()

    # Track latest byte counters per traffic lane (MACHINE vs TENANT, FR-NET-04/08).
    latest_by_lane: dict[str, ByteCounterModel] = {}
    for counter in session.scalars(select(ByteCounterModel).order_by(ByteCounterModel.id.asc())):
        latest_by_lane[counter.lane] = counter

    def _lane_summary(lane_name: str) -> dict[str, Any]:
        row = latest_by_lane.get(lane_name)
        raw = int(row.raw_bytes) if row else 0
        summary = int(row.summary_bytes) if row else 0
        red = max(0.0, 100.0 * (1.0 - summary / raw)) if raw > 0 else None
        return {
            "lane": lane_name,
            "raw_bytes": raw,
            "summary_bytes": summary,
            "reduction_pct": red,
            "ts": _iso(row.ts) if row else None,
            "simulated": True,
        }

    reduction = None
    if latest is not None and latest.raw_bytes > 0:
        reduction = max(0.0, 100.0 * (1.0 - latest.summary_bytes / latest.raw_bytes))

    connectivity_tickets = [
        {
            "id": t.id,
            "asset_id": t.asset_id,
            "kind": t.kind,
            "reason": t.reason,
            "status": t.status,
            "created_at": _iso(t.created_at),
        }
        for t in session.scalars(
            select(Ticket)
            .where(Ticket.kind == "CONNECTIVITY")
            .order_by(desc(Ticket.id))
            .limit(20)
        )
    ]

    return {
        "nodes": [
            {
                "node_id": node_id,
                "state": row.state,
                "signal_dbm": row.signal_dbm,
                "latency_ms": row.latency_ms,
                "loss_pct": row.loss_pct,
                "ts": _iso(row.ts),
                # FR-NET-08: every simulated 5G element is labelled.
                "simulated": bool(row.simulated),
            }
            for node_id, row in sorted(nodes.items())
        ],
        "bytes": {
            "raw_bytes": latest.raw_bytes if latest else 0,
            "summary_bytes": latest.summary_bytes if latest else 0,
            "reduction_pct": reduction,
            "lane": latest.lane if latest else "MACHINE",
            "ts": _iso(latest.ts) if latest else None,
            "raw_counter_source": "simulator",
            "simulated": True,
        },
        "lanes": {
            "MACHINE": _lane_summary("MACHINE"),
            "TENANT": _lane_summary("TENANT"),
        },
        "connectivity_tickets": connectivity_tickets,
        "configured_nodes": list(cfg.network.nodes),
    }


__all__ = ["router"]
