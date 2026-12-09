"""In-process event hub feeding the WebSocket channels (EIR-04, TR-INT-02).

Routers and the ingest service publish here; each open WebSocket holds a queue
and receives what was published after it subscribed. A slow client has a bounded
queue: when it falls too far behind its oldest messages are dropped, because a
live dashboard prefers a fresh picture to a complete replay.

Endpoints run in FastAPI's thread pool, so ``publish`` may be called from a
thread with no running event loop. The hub therefore keeps the loop it was
started on and hands the work over with ``call_soon_threadsafe``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

logger = logging.getLogger("petirpulse.core")

STREAM = "stream"
ISSUES = "issues"
NETWORK = "network"
CHANNELS = (STREAM, ISSUES, NETWORK)

PROTOCOL_VERSION = 1
QUEUE_SIZE = 256


def envelope(message_type: str, data: dict[str, Any]) -> dict[str, Any]:
    """Versioned WebSocket frame: ``{"v": 1, "type": ..., "data": ...}`` (TR-INT-02)."""
    return {"v": PROTOCOL_VERSION, "type": message_type, "data": data}


class EventHub:
    """Fan-out of versioned messages to the subscribers of each channel."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {
            channel: set() for channel in CHANNELS
        }
        self._loop: asyncio.AbstractEventLoop | None = None
        self.published = 0

    def bind(self) -> None:
        """Record the running loop; call once from the application lifespan."""
        self._loop = asyncio.get_running_loop()

    @asynccontextmanager
    async def subscribe(self, channel: str) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._subscribers[channel].add(queue)
        # The sockets live on whatever loop is running now; bind to it so
        # publishes from worker threads are handed to the right loop.
        self._loop = asyncio.get_running_loop()
        try:
            yield queue
        finally:
            self._subscribers[channel].discard(queue)

    def publish(self, channel: str, message_type: str, data: dict[str, Any]) -> None:
        """Send one frame to every subscriber of ``channel``."""
        if channel not in self._subscribers:
            raise ValueError(f"unknown channel {channel!r}")
        frame = envelope(message_type, data)
        self.published += 1
        loop = self._loop
        if loop is None or loop.is_closed():
            # Nobody bound a loop, so nothing can have subscribed.
            return
        try:
            running: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            # Called from a worker thread: hand over to the loop the sockets live on.
            running = None
        if running is loop:
            self._offer(channel, frame)
        else:
            loop.call_soon_threadsafe(self._offer, channel, frame)

    def _offer(self, channel: str, frame: dict[str, Any]) -> None:
        for queue in self._subscribers[channel]:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                logger.debug("dropping an older frame for a slow %s subscriber", channel)
            try:
                queue.put_nowait(frame)
            except asyncio.QueueFull:
                pass


HUB = EventHub()


__all__ = [
    "CHANNELS",
    "HUB",
    "ISSUES",
    "NETWORK",
    "PROTOCOL_VERSION",
    "QUEUE_SIZE",
    "EventHub",
    "envelope",
]
