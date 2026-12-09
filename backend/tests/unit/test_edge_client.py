"""Edge sender tests (EIR-05, TR-NET-05): buffering, order, backoff, rejection."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from backend.edge.client import BACKOFF_MAX_S, CoreClient, Outbox, fetch_json
from backend.edge.counters import ByteCounters, payload_bytes


def client_with(handler: Any) -> tuple[CoreClient, httpx.AsyncClient]:
    http = httpx.AsyncClient(base_url="http://core.test", transport=httpx.MockTransport(handler))
    return CoreClient(http), http


@pytest.mark.asyncio
async def test_delivers_when_the_core_is_up() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append({"path": request.url.path, "body": json.loads(request.content)})
        return httpx.Response(202)

    client, http = client_with(handler)
    try:
        assert await client.send(
            "reading_summary", {"asset_id": "CH-1", "ts": "2026-01-05T00:00:00Z"}
        )
    finally:
        await http.aclose()
    assert seen == [
        {
            "path": "/internal/edge/reading_summary",
            "body": {"asset_id": "CH-1", "ts": "2026-01-05T00:00:00Z"},
        }
    ]
    assert len(client.outbox) == 0


@pytest.mark.asyncio
async def test_buffers_while_the_core_is_down_then_sends_in_order_with_original_timestamps() -> (
    None
):
    up = False
    delivered: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if not up:
            return httpx.Response(503)
        delivered.append(json.loads(request.content))
        return httpx.Response(202)

    client, http = client_with(handler)
    try:
        for minute in range(3):
            stamp = f"2026-01-05T00:0{minute}:00Z"
            assert not await client.send("link_status", {"node_id": "node-ch1", "ts": stamp})
        assert len(client.outbox) == 3
        assert client.failed == 3
        up = True
        client._retry_at = 0.0  # the backoff is tested separately below
        assert await client.flush() == 3
    finally:
        await http.aclose()
    assert [item["ts"] for item in delivered] == [f"2026-01-05T00:0{m}:00Z" for m in range(3)]
    assert len(client.outbox) == 0


def test_outbox_is_bounded_and_drops_the_oldest_first() -> None:
    outbox = Outbox(max_size=3)
    for index in range(5):
        outbox.put("reading_summary", {"n": index})
    assert [payload["n"] for _, payload in outbox.pop_all()] == [2, 3, 4]
    assert outbox.dropped == 2


def test_put_back_keeps_order_at_the_front() -> None:
    outbox = Outbox()
    outbox.put("a", {"n": 9})
    outbox.put_back([("b", {"n": 1}), ("c", {"n": 2})])
    assert [payload["n"] for _, payload in outbox.pop_all()] == [1, 2, 9]


@pytest.mark.asyncio
async def test_backoff_delays_the_retry_and_caps_out() -> None:
    client, http = client_with(lambda request: httpx.Response(503))
    try:
        await client.send("link_status", {"n": 1})
        first_wait = client._retry_at - __import__("time").monotonic()
        assert 0 < first_wait <= BACKOFF_MAX_S
        # Inside the backoff window nothing is attempted.
        assert await client.flush() == 0
    finally:
        await http.aclose()
    assert client._backoff() <= BACKOFF_MAX_S


@pytest.mark.asyncio
async def test_a_rejected_message_is_dropped_and_does_not_block_the_queue() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        body = json.loads(request.content)
        # The core refuses one malformed payload for good.
        return httpx.Response(422) if body.get("broken") else httpx.Response(202)

    client, http = client_with(handler)
    try:
        client.queue("reading_summary", {"n": 1})
        client.queue("reading_summary", {"broken": True})
        client.queue("reading_summary", {"n": 2})
        assert await client.flush() == 2
    finally:
        await http.aclose()
    assert len(client.outbox) == 0
    assert client.rejected == 1
    assert len(paths) == 3


@pytest.mark.asyncio
async def test_fetch_json_returns_none_on_failure() -> None:
    http = httpx.AsyncClient(
        base_url="http://core.test",
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
    )
    try:
        assert await fetch_json(http, "/internal/edge/dose-state") is None
    finally:
        await http.aclose()


def test_counters_count_real_serialised_bytes() -> None:
    counters = ByteCounters()
    size = counters.count("reading_summary", {"asset_id": "CH-1", "power": 250.5})
    assert size == payload_bytes({"asset_id": "CH-1", "power": 250.5})
    assert counters.summary_bytes == size
    counters.raw_bytes = 1000
    assert counters.reduction_pct() == pytest.approx(100.0 * (1.0 - size / 1000))
    counters.raw_bytes = 0
    assert counters.reduction_pct() is None
