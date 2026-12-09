"""Cached verdict tests: strict fingerprint matching, no fabricated verdicts (AT-11)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from backend.app.trial.cache import (
    DEFAULT_CACHE_PATH,
    VerdictCache,
    packet_fingerprint,
)
from backend.app.trial.packet import EvidenceItem, EvidencePacket

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def make_packet(**overrides: Any) -> EvidencePacket:
    values: dict[str, Any] = {
        "issue_id": 7,
        "asset_id": "CH-1",
        "generated_at": NOW,
        "window_start": NOW - timedelta(days=14),
        "window_end": NOW,
        "time_left_days": (10, 40),
        "items": [
            EvidenceItem(id="E1", section="issue", summary="Anomaly.", data={"kind": "DRIFT"}),
            EvidenceItem(id="E2", section="surge", summary="Surges.", data={"asset_dose": 2.5}),
            EvidenceItem(
                id="E3",
                section="history",
                summary="History.",
                data={"earlier_trials": [{"id": 1}]},
            ),
        ],
    }
    values.update(overrides)
    return EvidencePacket(**values)


def cached_verdict(**overrides: Any) -> dict[str, Any]:
    verdict: dict[str, Any] = {
        "cause": "LIGHTNING_DAMAGE",
        "confidence": 0.8,
        "priority": "HIGH",
        "reason": "Surge evidence (E2).",
        "actions": ["Inspect SPD."],
        "time_left_days": [10, 40],
        "needs_human_confirmation": False,
    }
    verdict.update(overrides)
    return verdict


def write_cache(tmp_path: Path, key: str, **overrides: Any) -> VerdictCache:
    entry: dict[str, Any] = {
        "packet_fingerprint": key,
        "prompt_version": "v1",
        "model": "real-model-1",
        "source": "real_trial",
        "generated_at": NOW.isoformat(),
        "mock": False,
        "verdict": cached_verdict(),
    }
    entry.update(overrides)
    path = tmp_path / "verdicts.json"
    path.write_text(json.dumps({key: entry}), encoding="utf-8")
    return VerdictCache(path)


def test_fingerprint_is_stable_across_run_metadata() -> None:
    first = packet_fingerprint(make_packet())
    second = packet_fingerprint(
        make_packet(
            issue_id=99,
            generated_at=NOW + timedelta(hours=5),
            window_start=NOW - timedelta(days=3),
            window_end=NOW + timedelta(hours=5),
        )
    )
    assert first == second


def test_fingerprint_changes_with_evidence_or_time_left() -> None:
    base = packet_fingerprint(make_packet())
    changed_dose = make_packet()
    changed_dose.items[1].data = {"asset_dose": 9.9}
    assert packet_fingerprint(changed_dose) != base
    assert packet_fingerprint(make_packet(time_left_days=(10, 41))) != base
    assert packet_fingerprint(make_packet(asset_id="CH-2")) != base


def test_fingerprint_ignores_history_bookkeeping() -> None:
    base = packet_fingerprint(make_packet())
    changed = make_packet()
    changed.items[2].data = {"earlier_trials": [{"id": 42}]}
    assert packet_fingerprint(changed) == base


def test_default_cache_file_is_empty_and_never_written() -> None:
    cache = VerdictCache()
    assert cache.get(make_packet(), "v1") is None
    assert DEFAULT_CACHE_PATH.read_text(encoding="utf-8").strip() == "{}"


def test_missing_or_malformed_cache_is_empty(tmp_path: Path) -> None:
    assert VerdictCache(tmp_path / "missing.json").entries() == {}
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert VerdictCache(broken).get(make_packet(), "v1") is None
    listed = tmp_path / "list.json"
    listed.write_text("[]", encoding="utf-8")
    assert VerdictCache(listed).get(make_packet(), "v1") is None


def test_matching_entry_is_returned(tmp_path: Path) -> None:
    packet = make_packet()
    key = packet_fingerprint(packet)
    cache = write_cache(tmp_path, key)

    entry = cache.get(packet, "v1")

    assert entry is not None
    assert entry.verdict.cause.value == "LIGHTNING_DAMAGE"
    assert entry.model == "real-model-1"
    assert entry.packet_fingerprint == key


@pytest.mark.parametrize(
    "overrides",
    [
        {"prompt_version": "v2"},
        {"mock": True},
        {"source": "mock"},
        {"packet_fingerprint": "other"},
        {"model": ""},
        {"generated_at": "not-a-date"},
        {"verdict": cached_verdict(time_left_days=[9, 40])},
        {"verdict": cached_verdict(confidence=1.5)},
        {"verdict": None},
    ],
)
def test_stale_or_mismatched_entries_are_rejected(
    tmp_path: Path, overrides: dict[str, Any]
) -> None:
    packet = make_packet()
    key = packet_fingerprint(packet)
    cache = write_cache(tmp_path, key, **overrides)
    assert cache.get(packet, "v1") is None


def test_entry_keyed_under_another_fingerprint_is_rejected(tmp_path: Path) -> None:
    packet = make_packet()
    cache = write_cache(tmp_path, "unrelated-key")
    assert cache.get(packet, "v1") is None
