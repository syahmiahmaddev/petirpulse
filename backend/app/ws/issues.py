"""``/ws/issues``: issue and trial events, work-order changes (TR-INT-02)."""

from __future__ import annotations

from backend.app.events import ISSUES
from backend.app.ws.channels import channel_router

router = channel_router("/ws/issues", ISSUES)

__all__ = ["router"]
