"""Issue-scoped WebSocket updates for SIDANG MESIN trials (FR-TR-15, TR-ARC-03).

``/ws/issues`` broadcasts the same ``{"v": 1, "type": ..., "data": ...}``
envelope the simulator stream uses. Batch 4 emits two event types:

* ``TrialStarted`` after the evidence packet is built and before any LLM call;
* ``VerdictReady`` once the trial is persisted.

The hub is in-process and best-effort: a slow or closed socket must never fail
a trial, so delivery errors only drop that connection.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)

router = APIRouter()


class IssueHub:
    """Tracks connected issue clients and broadcasts enveloped events."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast(self, event_type: str, data: dict[str, Any]) -> None:
        """Send one v1 frame to every connected client, dropping dead sockets."""
        if not self._connections:
            return
        frame = json.dumps({"v": 1, "type": event_type, "data": data})
        for websocket in list(self._connections):
            try:
                await websocket.send_text(frame)
            except Exception:  # noqa: BLE001 — a dead socket must not fail the trial
                logger.warning("dropping issue WebSocket after send failure")
                self.disconnect(websocket)


HUB = IssueHub()


@router.websocket("/ws/issues")
async def issues_socket(websocket: WebSocket) -> None:
    """Broadcast-only feed: clients listen, the Core API publishes."""
    await HUB.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        HUB.disconnect(websocket)
