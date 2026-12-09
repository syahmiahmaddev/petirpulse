"""Trial REST API acceptance tests, offline with the mock provider (FR-TR-15)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.app.api import trials as trials_api
from backend.app.config import load_config
from backend.app.trial.llm.base import LLMProviderError
from backend.app.trial.orchestrator import TrialRateLimitError


def test_start_trial_returns_summary_and_detail(client: TestClient, issue: Any) -> None:
    response = client.post(f"/api/issues/{issue.id}/trial")
    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["issue_id"] == issue.id
    assert summary["disposition"] == "WORK_ORDER"
    assert summary["mock"] is True
    assert summary["cached"] is False
    assert summary["work_order_id"] is not None
    assert summary["ticket_ids"] == []
    assert summary["verdict"]["cause"] == "LIGHTNING_DAMAGE"

    detail_response = client.get(f"/api/trials/{summary['trial_id']}")
    assert detail_response.status_code == 200, detail_response.text
    detail = detail_response.json()
    assert detail["trial_id"] == summary["trial_id"]
    assert detail["issue_id"] == issue.id
    assert detail["packet"]["asset_id"] == "CH-1"
    assert detail["prosecutor"]["role"] == "PROSECUTOR"
    assert detail["defence"]["role"] == "DEFENCE"
    assert detail["witness"]["trust"] == "TRUSTED"
    assert detail["verdict"]["cause"] == "LIGHTNING_DAMAGE"
    assert detail["prompt_version"] == load_config().trial.prompt_version
    assert set(detail["timings"]["agents"]) == {"PROSECUTOR", "DEFENCE", "WITNESS", "JUDGE"}
    assert detail["timings"]["total_duration_ms"] >= 0


def test_unknown_issue_uses_error_envelope(client: TestClient) -> None:
    response = client.post("/api/issues/999999/trial")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "issue_not_found"
    assert error["message"]


def test_unknown_trial_uses_error_envelope(client: TestClient) -> None:
    response = client.get("/api/trials/999999")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "trial_not_found"


def test_invalid_issue_id_is_a_validation_error(client: TestClient) -> None:
    response = client.post("/api/issues/not-a-number/trial")
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"]


def test_rate_limit_maps_to_429(
    client: TestClient, issue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def limited(*_args: Any, **_kwargs: Any) -> None:
        raise TrialRateLimitError("trial rate limit reached (30 per hour)")

    monkeypatch.setattr(trials_api, "run_trial", limited)
    response = client.post(f"/api/issues/{issue.id}/trial")
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "rate_limited"


def test_unconfigured_provider_maps_to_503(
    client: TestClient, issue: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(_cfg: Any) -> None:
        raise LLMProviderError("LLM_API_KEY is not configured")

    monkeypatch.setattr(trials_api, "build_provider", unavailable)
    response = client.post(f"/api/issues/{issue.id}/trial")
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "llm_unavailable"
    assert "LLM_API_KEY" not in error["message"]


def test_second_start_while_in_flight_returns_409(client: TestClient, issue: Any) -> None:
    trials_api._in_flight.add(issue.id)
    response = client.post(f"/api/issues/{issue.id}/trial")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "trial_in_progress"
