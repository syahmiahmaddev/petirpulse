"""``/ws/network``: link status and byte counters (TR-INT-02)."""

from __future__ import annotations

from backend.app.events import NETWORK
from backend.app.ws.channels import channel_router

router = channel_router("/ws/network", NETWORK)

__all__ = ["router"]
