"""Simulator control proxy (TR-SEC-04, TR-SEC-05).

The browser must not talk to the simulator directly: every call is proxied here
so the demo-mode gate and the rate limit live in one place, and the simulator's
own status codes are passed through unchanged so the control panel can still
show a real failure (TR-INT-01).

Two guards, both mandatory:

* **403 unless demo mode** — ``cfg.demo_mode`` (``DEMO_MODE`` env var) must be
  true; the simulator-control endpoints are demo furniture, not product surface.
* **30 requests per minute** — a simple in-memory fixed-window counter. The
  prototype is a single process, so a shared store would be over-engineering
  (AI_CODING_RULES §2: no extra infrastructure).
"""

from __future__ import annotations

import os
import time
from collections import deque
from collections.abc import Iterator
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from backend.app.config import AppConfig, load_config

RATE_LIMIT_REQUESTS = 30
RATE_LIMIT_WINDOW_S = 60.0
PROXY_TIMEOUT_S = 5.0

SIM_PATHS = {
    "state": "/state",
    "forecast": "/forecast",
    "scenario": "/scenario",
    "clock": "/clock",
    "link": "/link",
    "repair": "/repair",
    "reset": "/reset",
}

_hits: dict[str, deque[float]] = {}


def sim_base_url() -> str:
    """Simulator base URL from the environment, falling back to config."""
    return os.getenv("SIM_URL") or load_config().env.sim_url


def get_http_client() -> httpx.Client:
    """Client factory, overridable in tests with an ``httpx.MockTransport``."""
    return httpx.Client(timeout=PROXY_TIMEOUT_S)


def reset_rate_limit() -> None:
    """Clear the counters (tests and demo resets)."""
    _hits.clear()


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


ConfigDep = Annotated[AppConfig, Depends(load_config)]


def enforce_demo_mode(cfg: ConfigDep) -> AppConfig:
    """TR-SEC-05: 403 for every simulator-control route unless demo mode is on."""
    if not cfg.demo_mode:
        raise HTTPException(
            status_code=403,
            detail="simulator controls are disabled outside demo mode",
        )
    return cfg


def enforce_rate_limit(request: Request) -> None:
    """TR-SEC-04: the configured request limit per rolling window, per caller.

    The limit and the window come from ``api.*`` in config (TR-ARC-06); the
    constants above are the defaults those settings replace.
    """
    cfg = load_config()
    limit = cfg.api.rate_limit_requests_per_minute
    window_s = cfg.api.rate_limit_window_s
    key = _client_key(request)
    now = time.monotonic()
    window = _hits.setdefault(key, deque())
    while window and now - window[0] > window_s:
        window.popleft()
    if len(window) >= limit:
        retry_after = max(1, int(window_s - (now - window[0])))
        raise HTTPException(
            status_code=429,
            detail="simulator control rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )
    window.append(now)


router = APIRouter(
    prefix="/api/sim",
    tags=["sim"],
    # Both guards apply to every route. Demo mode runs first, so a caller
    # outside demo mode gets 403 and never consumes the rate budget.
    dependencies=[Depends(enforce_demo_mode), Depends(enforce_rate_limit)],
)


def _proxied(path: str, method: str, body: dict[str, Any] | None, client: httpx.Client) -> Response:
    """Forward one call and mirror the simulator's status code and JSON body.

    The client is a parameter so tests can override the ``sim_client``
    dependency with an ``httpx.MockTransport``.
    """
    url = f"{sim_base_url()}{path}"
    try:
        if method == "POST":
            forwarded = client.post(url, json=body or {})
        else:
            forwarded = client.get(url)
    except httpx.HTTPError as exc:
        # The simulator being unreachable is a real failure the panel must show,
        # not a silent success.
        raise HTTPException(status_code=503, detail=f"simulator unreachable: {exc}") from exc

    try:
        payload = forwarded.json()
    except ValueError:
        payload = {"error": {"code": "bad_gateway", "message": forwarded.text}}
    return JSONResponse(status_code=forwarded.status_code, content=payload)


def sim_client() -> Iterator[httpx.Client]:
    """One client per request, closed afterwards (the dependency owns it)."""
    client = get_http_client()
    try:
        yield client
    finally:
        client.close()


ClientDep = Annotated[httpx.Client, Depends(sim_client)]


@router.get("/state")
def get_state(client: ClientDep) -> Response:
    """Proxy ``GET /state`` of the simulator."""
    return _proxied(SIM_PATHS["state"], "GET", None, client)


@router.get("/forecast")
def get_forecast(client: ClientDep) -> Response:
    """Proxy ``GET /forecast`` of the simulator (FR-STM-01)."""
    return _proxied(SIM_PATHS["forecast"], "GET", None, client)


@router.post("/scenario")
def post_scenario(body: dict[str, Any], client: ClientDep) -> Response:
    """Proxy ``POST /scenario`` and pass 404/400 through untouched."""
    return _proxied(SIM_PATHS["scenario"], "POST", body, client)


@router.post("/clock")
def post_clock(body: dict[str, Any], client: ClientDep) -> Response:
    """Proxy ``POST /clock`` (play, pause, speed, fast-forward, reset)."""
    return _proxied(SIM_PATHS["clock"], "POST", body, client)


@router.post("/link")
def post_link(body: dict[str, Any], client: ClientDep) -> Response:
    """Proxy ``POST /link``."""
    return _proxied(SIM_PATHS["link"], "POST", body, client)


@router.post("/repair")
def post_repair(body: dict[str, Any], client: ClientDep) -> Response:
    """Proxy ``POST /repair``."""
    return _proxied(SIM_PATHS["repair"], "POST", body, client)


@router.post("/reset")
def post_reset(client: ClientDep) -> Response:
    """Proxy ``POST /reset``."""
    return _proxied(SIM_PATHS["reset"], "POST", None, client)


__all__ = [
    "RATE_LIMIT_REQUESTS",
    "RATE_LIMIT_WINDOW_S",
    "enforce_demo_mode",
    "enforce_rate_limit",
    "get_forecast",
    "get_state",
    "reset_rate_limit",
    "router",
    "sim_base_url",
    "sim_client",
]
