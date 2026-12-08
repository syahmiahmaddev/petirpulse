"""Edge-to-core sender with a bounded buffer (EIR-05, TR-NET-05).

The edge keeps working when the core API or the link is down. Messages that
cannot be delivered wait in an :class:`Outbox` and are sent later exactly as they
were built, sensor timestamps included, so a late message still describes the
moment it was measured. Retries back off exponentially so a dead core is not
hammered. When the buffer is full the oldest messages are dropped: the edge
cannot grow without bound, and a stale summary is worth less than a fresh one.

Only the message types of ``shared/schemas/messages_v1`` go through here; nothing
in this module reads ground truth, calls an LLM or imports another process's
internals (TR-ARC-05, TR-AI-01, TR-ARC-03).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Mapping
from typing import Any

import httpx

logger = logging.getLogger("petirpulse.edge")

DEFAULT_OUTBOX_SIZE = 10_000
BACKOFF_BASE_S = 0.5
BACKOFF_MAX_S = 30.0


class Outbox:
    """Ordered, bounded queue of ``(message_type, payload)`` pairs."""

    def __init__(self, max_size: int = DEFAULT_OUTBOX_SIZE) -> None:
        self.max_size = max_size
        self._items: deque[tuple[str, dict[str, Any]]] = deque()
        self.dropped = 0

    def put(self, message_type: str, payload: Mapping[str, Any]) -> None:
        while len(self._items) >= self.max_size:
            self._items.popleft()
            self.dropped += 1
        self._items.append((message_type, dict(payload)))

    def pop_all(self) -> list[tuple[str, dict[str, Any]]]:
        items = list(self._items)
        self._items.clear()
        return items

    def put_back(self, items: list[tuple[str, dict[str, Any]]]) -> None:
        """Re-queue undelivered items at the front, keeping their order."""
        self._items.extendleft(reversed(items))
        while len(self._items) > self.max_size:
            self._items.pop()
            self.dropped += 1

    def __len__(self) -> int:
        return len(self._items)


class CoreClient:
    """Sends edge messages to ``POST /internal/edge/{message_type}``.

    ``http`` is an ``httpx.AsyncClient`` so tests can supply a transport; the
    base URL is the core API. Every failure (connection error, timeout, non-2xx)
    leaves the message in the outbox. Nothing is logged at error level per
    message: an outage is one event, not a thousand.
    """

    def __init__(self, http: httpx.AsyncClient, outbox: Outbox | None = None) -> None:
        self.http = http
        self.outbox = outbox if outbox is not None else Outbox()
        self._failures = 0
        self._retry_at = 0.0
        self.sent = 0
        self.failed = 0
        self.rejected = 0

    def queue(self, message_type: str, payload: Mapping[str, Any]) -> None:
        self.outbox.put(message_type, payload)

    def _backoff(self) -> float:
        return min(BACKOFF_MAX_S, BACKOFF_BASE_S * (2.0 ** min(self._failures, 10)))

    async def _post(self, message_type: str, payload: Mapping[str, Any]) -> int:
        """Return the core's status code, or 0 when it could not be reached."""
        try:
            response = await self.http.post(f"/internal/edge/{message_type}", json=payload)
        except httpx.HTTPError:
            return 0
        return response.status_code

    async def send(self, message_type: str, payload: Mapping[str, Any]) -> bool:
        """Deliver one message now, or buffer it for later. True when delivered."""
        delivered = await self._drain([(message_type, dict(payload))], requeue_at_front=False)
        if delivered:
            self.sent += 1
        else:
            self.failed += 1
        return delivered

    async def flush(self) -> int:
        """Try the buffered messages in order; returns how many were delivered."""
        if len(self.outbox) == 0:
            return 0
        if time.monotonic() < self._retry_at:
            return 0
        delivered = await self._drain(self.outbox.pop_all(), requeue_at_front=True)
        self.sent += delivered
        return delivered

    async def _drain(self, items: list[tuple[str, dict[str, Any]]], requeue_at_front: bool) -> int:
        """Post items in order, stopping at the first failure (order matters upstream).

        Undelivered items go back where they came from: buffered messages return
        to the front of the queue, a fresh message that fails joins the back.

        A 4xx answer other than 408 or 429 means the core rejected this message
        for good (a schema violation, say). Retrying cannot fix it, and holding it
        at the head of the queue would block every message behind it, so it is
        dropped and counted in ``rejected``.
        """
        sent = 0
        for index, (message_type, payload) in enumerate(items):
            status = await self._post(message_type, payload)
            if 200 <= status < 300:
                sent += 1
                continue
            if 400 <= status < 500 and status not in (408, 429):
                self.rejected += 1
                logger.warning("core rejected %s message (%s); dropping it", message_type, status)
                continue
            self._failures += 1
            self._retry_at = time.monotonic() + self._backoff()
            remaining = items[index:]
            if requeue_at_front:
                self.outbox.put_back(remaining)
            else:
                for item in remaining:
                    self.outbox.put(*item)
            if self._failures == 1:
                logger.warning("core API unreachable; buffering edge messages")
            return sent
        if self._failures:
            logger.info("core API reachable again after %d failed attempts", self._failures)
        self._failures = 0
        self._retry_at = 0.0
        return sent


async def fetch_json(
    http: httpx.AsyncClient, url: str, timeout: float = 3.0
) -> dict[str, Any] | None:
    """GET a JSON object, or ``None`` if the call fails (never raises)."""
    try:
        response = await asyncio.wait_for(http.get(url), timeout=timeout)
        if 200 <= response.status_code < 300:
            return response.json()
    except (TimeoutError, httpx.HTTPError, ValueError):
        return None
    return None


__all__ = ["BACKOFF_BASE_S", "BACKOFF_MAX_S", "CoreClient", "Outbox", "fetch_json"]
