"""``/ws/stream``: reading summaries, surge events, dose updates, sensor status (TR-INT-02)."""

from __future__ import annotations

from backend.app.events import STREAM
from backend.app.ws.channels import channel_router

router = channel_router("/ws/stream", STREAM)

__all__ = ["router"]
