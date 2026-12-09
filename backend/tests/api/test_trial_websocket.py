"""``/ws/issues`` trial events (FR-TR-15, TR-ARC-03), offline with the mock provider."""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient


def test_trial_broadcasts_started_then_verdict(client: TestClient, issue: Any) -> None:
    with client.websocket_connect("/ws/issues") as websocket:
        response = client.post(f"/api/issues/{issue.id}/trial")
        assert response.status_code == 200, response.text
        frames = [json.loads(websocket.receive_text()), json.loads(websocket.receive_text())]

    summary = response.json()
    for frame in frames:
        assert set(frame) == {"v", "type", "data"}
        assert frame["v"] == 1
        assert isinstance(frame["data"], dict)

    started, verdict = frames
    assert started["type"] == "TrialStarted"
    assert started["data"]["issue_id"] == issue.id
    assert started["data"]["asset_id"] == "CH-1"
    assert started["data"]["packet_items"] > 0
    assert "trial_id" not in started["data"], "the trial row does not exist yet"

    assert verdict["type"] == "VerdictReady"
    data = verdict["data"]
    assert data["trial_id"] == summary["trial_id"]
    assert data["issue_id"] == issue.id
    assert data["disposition"] == "WORK_ORDER"
    assert data["work_order_id"] == summary["work_order_id"]
    assert data["ticket_ids"] == []
    assert data["verdict"]["cause"] == "LIGHTNING_DAMAGE"
    assert data["mock"] is True


def test_broadcast_without_clients_is_harmless(client: TestClient, issue: Any) -> None:
    """No listener must never fail a trial."""
    assert client.post(f"/api/issues/{issue.id}/trial").status_code == 200
