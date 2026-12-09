"""Edge byte counters (FR-NET-01, FR-NET-02, TDD 9).

The simulator counts the raw bytes a gateway streaming full samples would put on
the wire. The edge counts the bytes of the summaries and event records it
actually sends to the core. The difference is the data reduction the edge and
cloud split achieves, and it is measured, never modelled: both numbers come from
serialising the real messages.

All edge-to-core traffic is machine lane traffic (TR-INT-04); the tenant lane
carries technician pages and is counted by whoever sends them.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from shared.schemas.messages_v1 import ByteCounter

MACHINE_LANE = "MACHINE"


def payload_bytes(payload: dict[str, Any]) -> int:
    """UTF-8 bytes of a message serialised compactly, as it goes on the wire."""
    return len(json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8"))


@dataclass
class ByteCounters:
    """Raw and summary byte totals for the edge process."""

    raw_bytes: int = 0
    summary_bytes: int = 0
    messages: int = 0
    by_type: dict[str, int] = field(default_factory=dict)

    def count(self, message_type: str, payload: dict[str, Any]) -> int:
        size = payload_bytes(payload)
        self.summary_bytes += size
        self.messages += 1
        self.by_type[message_type] = self.by_type.get(message_type, 0) + 1
        return size

    def reduction_pct(self) -> float | None:
        """Share of raw bytes not sent upstream; ``None`` until raw bytes are known."""
        if self.raw_bytes <= 0:
            return None
        return max(0.0, 100.0 * (1.0 - self.summary_bytes / self.raw_bytes))

    def message(self, ts: datetime, lane: str = MACHINE_LANE) -> ByteCounter:
        return ByteCounter(
            ts=ts,
            raw_bytes=self.raw_bytes,
            summary_bytes=self.summary_bytes,
            lane=lane,  # type: ignore[arg-type]
        )


__all__ = ["MACHINE_LANE", "ByteCounters", "payload_bytes"]
