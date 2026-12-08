"""Sliding-window rate limiting for protected endpoints (TR-SEC-04).

Limits and window come from ``api.rate_limit_requests_per_minute`` and
``api.rate_limit_window_s`` in config, never from code (TR-ARC-06). The store is
in memory: the prototype is a single process, and a shared store would be
infrastructure the project rules forbid (AI_CODING_RULES section 2).
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field

from fastapi import HTTPException, Request

from backend.app.config import AppConfig, load_config


@dataclass
class SlidingWindowLimiter:
    """At most ``requests`` calls per ``window_s`` per caller key."""

    requests: int
    window_s: float
    _hits: dict[str, deque[float]] = field(default_factory=dict)

    def check(self, key: str) -> float:
        """Register one call for ``key``. Returns 0, or the seconds to wait."""
        now = time.monotonic()
        window = self._hits.setdefault(key, deque())
        while window and now - window[0] > self.window_s:
            window.popleft()
        if len(window) >= self.requests:
            return max(0.1, self.window_s - (now - window[0]))
        window.append(now)
        return 0.0

    def reset(self) -> None:
        self._hits.clear()


def client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def limiter_from_config(cfg: AppConfig | None = None) -> SlidingWindowLimiter:
    config = cfg or load_config()
    return SlidingWindowLimiter(
        requests=config.api.rate_limit_requests_per_minute,
        window_s=config.api.rate_limit_window_s,
    )


@dataclass(eq=False)
class RateLimited:
    """FastAPI dependency with its own bucket, one per protected endpoint group.

    Usage: ``Depends(sim_rate_limit)`` where ``sim_rate_limit = RateLimited("...")``.
    The limiter is created on first use so config overrides in tests apply.
    ``eq=False`` keeps the object hashable: FastAPI keys dependencies by identity.
    """

    message: str
    limiter: SlidingWindowLimiter | None = None

    def reset(self) -> None:
        """Clear the counters (tests and demo resets)."""
        if self.limiter is not None:
            self.limiter.reset()

    def __call__(self, request: Request) -> None:
        if self.limiter is None:
            self.limiter = limiter_from_config()
        wait = self.limiter.check(client_key(request))
        if wait > 0:
            raise HTTPException(
                status_code=429,
                detail=self.message,
                headers={"Retry-After": str(int(wait) + 1)},
            )


__all__ = ["RateLimited", "SlidingWindowLimiter", "client_key", "limiter_from_config"]
