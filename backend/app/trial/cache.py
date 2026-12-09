"""Cached Judge verdicts for demo fallback (TDD 5.5, FR-TR-12, AT-11).

The cache is written only by ``scripts/build_cached_verdicts.py`` from real
provider runs. The orchestrator only reads it, and only for an identical
sanitized evidence packet. Mock output, a different prompt version, a missing
fingerprint or a mismatched time-left range are all rejected so a stale or
mismatched verdict can never be reused.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from backend.app.trial.packet import EvidencePacket
from backend.app.trial.schemas import Verdict

DEFAULT_CACHE_PATH = Path(__file__).resolve().parent / "cached" / "verdicts.json"
CACHE_SOURCE = "real_trial"

# Sections whose data changes between identical trials (work orders and earlier
# trials are bookkeeping, not machine evidence). They stay in the packet but do
# not change its fingerprint.
VOLATILE_SECTIONS = frozenset({"history"})


def packet_fingerprint(packet: EvidencePacket) -> str:
    """Return a stable, non-sensitive fingerprint of the sanitized packet.

    The fingerprint covers the asset, the time-left range and every evidence
    item. Packet metadata that changes per run (issue id, generated/window
    timestamps) is excluded. It contains no ground truth, scenario name, tenant
    name or personal data because the packet contains none.
    """
    payload: dict[str, Any] = {
        "asset_id": packet.asset_id,
        "time_left_days": list(packet.time_left_days) if packet.time_left_days else None,
        "items": [
            {
                "id": item.id,
                "section": item.section,
                "summary": item.summary,
                "data": {} if item.section in VOLATILE_SECTIONS else item.data,
            }
            for item in packet.items
        ],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class CacheEntry:
    """A validated cached verdict and its provenance."""

    verdict: Verdict
    packet_fingerprint: str
    prompt_version: str
    model: str
    generated_at: datetime


class VerdictCache:
    """Read-only loader for ``cached/verdicts.json``."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or DEFAULT_CACHE_PATH

    def entries(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def get(self, packet: EvidencePacket, prompt_version: str) -> CacheEntry | None:
        """Return a matching cached verdict, or ``None`` when unusable."""
        key = packet_fingerprint(packet)
        raw = self.entries().get(key)
        if not isinstance(raw, dict):
            return None

        if raw.get("packet_fingerprint") != key:
            return None
        if raw.get("prompt_version") != prompt_version:
            return None
        if raw.get("source") != CACHE_SOURCE:
            return None
        if raw.get("mock") is not False:
            return None

        model = raw.get("model")
        generated_at = raw.get("generated_at")
        if not isinstance(model, str) or not model.strip():
            return None
        if not isinstance(generated_at, str):
            return None
        try:
            parsed_at = datetime.fromisoformat(generated_at)
        except ValueError:
            return None

        try:
            verdict = Verdict.model_validate(raw.get("verdict"))
        except (ValidationError, TypeError):
            return None
        if verdict.time_left_days != packet.time_left_days:
            return None

        return CacheEntry(
            verdict=verdict,
            packet_fingerprint=key,
            prompt_version=prompt_version,
            model=model,
            generated_at=parsed_at,
        )
