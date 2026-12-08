"""Core API tests through HTTP (FR-RK-*, FR-WO-*, FR-SG-04, FR-SG-08, EIR-03..05, EIR-07,
TR-INT-01, TR-INT-02, TR-SEC-03..05).

The application under test is the real ``create_app()``; only the database and
the simulator HTTP client are swapped (see ``conftest.py``).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.api import sim as sim_api
from backend.app.api import work_orders as work_orders_api
from backend.app.api.trials import trial_rate_limit
from backend.app.config import load_config
from backend.tests.core.conftest import build_core_app, candidate, post_edge, summary, surge

T0 = datetime(2026, 1, 1, tzinfo=UTC)
HOURLY = timedelta(hours=1)


def at(hours: float) -> str:
    return (T0 + timedelta(hours=hours)).isoformat()


def assert_error_object(response: Any, status: int, code: str | None = None) -> dict[str, Any]:
    """TR-INT-01: every error is ``{"error": {"code", "message", "details"}}``."""
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}, body
    assert set(body["error"]) == {"code", "message", "details"}
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    if code is not None:
        assert body["error"]["code"] == code, body
    return body


# -- platform ---------------------------------------------------------------


def test_health_openapi_and_error_object(client: TestClient) -> None:
    """TR-OBS-04, TR-INT-01: health, /docs, and a 404 in the shared error shape."""
    assert client.get("/health").json() == {"status": "ok", "service": "core"}
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200
    assert_error_object(client.get("/api/does-not-exist"), 404, "not_found")


def test_validation_error_lists_fields_not_values(client: TestClient) -> None:
    """TR-SEC-03: a bad body is 422 with the error object; values are not echoed."""
    response = client.post("/api/work-orders", json={"issue_id": "not-a-number", "secret": "x"})
    body = assert_error_object(response, 422, "validation_error")
    fields = {item["field"] for item in body["error"]["details"]["fields"]}
    assert "issue_id" in fields
    assert "not-a-number" not in response.text
    assert_error_object(client.get("/api/assets/CH-1/timeline?limit=0"), 422, "validation_error")


# -- ingest (EIR-05, EIR-07) ------------------------------------------------


def test_ingest_validates_against_the_shared_schema(client: TestClient) -> None:
    assert_error_object(
        client.post("/internal/edge/not_a_type", json={}), 404, "unknown_message_type"
    )
    body = assert_error_object(
        client.post("/internal/edge/reading_summary", json={"asset_id": "CH-1"}),
        422,
        "validation_error",
    )
    assert body["error"]["details"]["fields"]
    assert_error_object(
        client.post("/internal/edge/reading_summary", json=summary("CH-9", at(0), 1.0, 0.0)),
        422,
        "unknown_asset",
    )


def test_reading_summary_is_stored_and_streamed_on_the_timeline(client: TestClient) -> None:
    response = post_edge(client, "reading_summary", summary("CH-1", at(0), 300.0, 5.0))
    assert response.status_code == 202
    assert response.json() == {"stored": True, "work_orders_closed": []}
    timeline = client.get("/api/assets/CH-1/timeline").json()
    assert len(timeline["readings"]) == 1
    assert timeline["readings"][0]["residual_kw"] == pytest.approx(5.0)
    assert timeline["readings"][0]["power_kw"] == pytest.approx(300.0)
    assert timeline["readings"][0]["expected_kw"] == pytest.approx(295.0)
    assert_error_object(client.get("/api/assets/CH-9/timeline"), 404, "not_found")


def test_surge_events_are_deduplicated_by_event_id(client: TestClient) -> None:
    """FR-SG-08: a resent message (edge outbox retry) must not count twice."""
    assert post_edge(client, "surge_event", surge("SRG-1")).json() == {
        "stored": True,
        "duplicate": False,
    }
    assert post_edge(client, "surge_event", surge("SRG-1")).json() == {
        "stored": False,
        "duplicate": True,
    }
    assert len(client.get("/api/assets/CH-1/timeline").json()["surges"]) == 1


def test_dose_never_decreases_and_survives_for_the_edge(client: TestClient) -> None:
    """FR-SG-04, FR-SG-08: dose only grows; a restarted edge resumes from the core."""
    post_edge(client, "dose_update", {"asset_id": "CH-1", "dose": 40.0})
    post_edge(client, "dose_update", {"asset_id": "CH-1", "dose": 55.0})
    post_edge(client, "dose_update", {"asset_id": "CH-1", "dose": 12.0})  # stale, out of order
    state = client.get("/internal/edge/dose-state").json()
    assert state["assets"]["CH-1"] == pytest.approx(55.0)
    assert client.get("/api/assets/CH-1/timeline").json()["dose"]["dose"] == pytest.approx(55.0)


def test_dose_state_labels_the_model(client: TestClient) -> None:
    """TR-SUS / AI_CODING_RULES rule 7: the dose is a modelling assumption."""
    post_edge(client, "dose_update", {"asset_id": "CH-1", "dose": 40.0})
    body = client.get("/api/assets").json()
    chiller = next(asset for asset in body["assets"] if asset["id"] == "CH-1")
    assert "modelling assumption" in chiller["dose_model"]
    assert chiller["spd_status"] == "UNKNOWN"  # no SPD reading yet: no invented value


def test_sensor_status_opens_and_closes_a_ticket_never_an_issue(client: TestClient) -> None:
    """FR-SD-07: sensor problems are tickets, never machine issues."""
    body = {
        "sensor_id": "CH-1:power_kw",
        "node_id": "node-ch1",
        "trust": "UNTRUSTED",
        "reasons": ["flat line"],
    }
    assert post_edge(client, "sensor_status", body).json()["ticket_id"] == 1
    assert post_edge(client, "sensor_status", body).json()["ticket_id"] == 1  # one open ticket
    assert client.get("/api/issues").json()["count"] == 0
    recovered = {**body, "trust": "TRUSTED", "reasons": []}
    assert post_edge(client, "sensor_status", recovered).json()["ticket_id"] is None


def test_assets_come_from_config(client: TestClient) -> None:
    """EIR-03: every configured asset with its status."""
    ids = {asset["id"] for asset in client.get("/api/assets").json()["assets"]}
    assert ids == set(load_config().assets)


# -- issues and ranking (FR-RK-*) -------------------------------------------


def test_candidate_becomes_an_awaiting_trial_issue(client: TestClient) -> None:
    """FR-RK-01..06: ranked issue; no verdict and no work order until the trial."""
    response = post_edge(client, "anomaly_candidate", candidate())
    assert response.status_code == 202
    assert response.json()["created"] is True
    body = response.json()
    issue = client.get(f"/api/issues/{body['issue_id']}").json()
    assert issue["status"] == "AWAITING_TRIAL"
    assert issue["verdict"] is None and issue["recommended_action"] is None
    assert issue["work_orders"] == []
    assert issue["asset_id"] == "CH-1" and issue["kind"] == "DRIFT"
    assert 0.0 <= issue["score"] <= 1.0 and 0.0 <= issue["failure_risk"] <= 1.0
    assert issue["time_left_days"] == {"low": 10.0, "high": 14.0}
    assert issue["evidence"]["trend_kw_per_day"] == pytest.approx(2.5)
    assert client.get("/api/assets").json()["assets"][0]["rated_kw"] == 350.0


def test_repeated_candidates_refresh_the_issue_instead_of_piling_up(client: TestClient) -> None:
    """FR-RK-07: one open issue per asset and kind; the numbers move."""
    first = post_edge(client, "anomaly_candidate", candidate(excess_kw=10.0)).json()
    second = post_edge(client, "anomaly_candidate", candidate(excess_kw=60.0, trend=4.0)).json()
    assert second["issue_id"] == first["issue_id"]
    assert second["created"] is False
    assert client.get("/api/issues").json()["count"] == 1
    issue = client.get(f"/api/issues/{first['issue_id']}").json()
    assert issue["excess_kw"] == pytest.approx(60.0)
    assert issue["score"] > 0.0


def test_issue_list_is_ranked_by_score(client: TestClient) -> None:
    """FR-RK-05: a severe chiller fault outranks a small pump drift."""
    pump = post_edge(
        client, "anomaly_candidate", candidate("PU-1", excess_kw=1.0, kind="VIBRATION")
    ).json()
    chiller = post_edge(client, "anomaly_candidate", candidate("CH-1", excess_kw=70.0)).json()
    listed = client.get("/api/issues").json()
    assert [issue["id"] for issue in listed["issues"]] == [chiller["issue_id"], pump["issue_id"]]
    assert listed["override_rate"] == {"overrides": 0, "verdicts": 0, "rate": None}


def test_wide_time_left_range_sets_the_review_flag(client: TestClient) -> None:
    """FR-RK-07 / TDD 4.5."""
    body = candidate(time_left_low=2.0, time_left_high=40.0)
    issue_id = post_edge(client, "anomaly_candidate", body).json()["issue_id"]
    assert client.get(f"/api/issues/{issue_id}").json()["review_flag"] is True


def test_overrides_require_a_reason_and_are_counted(client: TestClient) -> None:
    """FR-WO-05, FR-WO-06: approve, reject and override with a reason."""
    issue_id = post_edge(client, "anomaly_candidate", candidate()).json()["issue_id"]
    assert_error_object(
        client.post(f"/api/issues/{issue_id}/override", json={"action": "approve"}),
        422,
        "validation_error",
    )
    assert_error_object(
        client.post(f"/api/issues/{issue_id}/override", json={"action": "reject", "reason": ""}),
        422,
        "validation_error",
    )
    assert_error_object(
        client.post(
            f"/api/issues/{issue_id}/override", json={"action": "override", "reason": "typo"}
        ),
        422,
        "new_cause_required",
    )
    assert_error_object(
        client.post("/api/issues/999/override", json={"action": "approve", "reason": "x"}), 404
    )

    approved = client.post(
        f"/api/issues/{issue_id}/override", json={"action": "approve", "reason": "seen it"}
    )
    assert approved.status_code == 201
    assert approved.json()["override_rate"] == {"overrides": 1, "verdicts": 0, "rate": None}

    overridden = client.post(
        f"/api/issues/{issue_id}/override",
        json={"action": "override", "reason": "cause was wrong", "new_cause": "NORMAL_LOAD"},
    )
    assert overridden.status_code == 201
    assert overridden.json()["new_cause"] == "NORMAL_LOAD"

    detail = client.get(f"/api/issues/{issue_id}").json()
    assert [row["action"] for row in detail["overrides"]] == ["approve", "override"]
    assert all(row["reason"] for row in detail["overrides"])

    # A rejected issue leaves the ranked list until a new candidate revives it.
    assert (
        client.post(
            f"/api/issues/{issue_id}/override", json={"action": "reject", "reason": "wrong"}
        ).status_code
        == 201
    )
    assert client.get("/api/issues").json()["count"] == 0
    assert post_edge(client, "anomaly_candidate", candidate()).json()["status"] != "REJECTED"
    assert client.get("/api/issues").json()["count"] == 1


# -- work orders (FR-WO-01..03) ---------------------------------------------


def create_fixed_ready_issue(client: TestClient) -> int:
    return post_edge(client, "anomaly_candidate", candidate()).json()["issue_id"]


def test_work_order_lifecycle_calls_the_repair_on_fixed(client: TestClient, fake_sim: Any) -> None:
    """FR-WO-01..03: create, start, fix. Fixing removes the fault first."""
    issue_id = create_fixed_ready_issue(client)
    assert_error_object(client.post("/api/work-orders", json={"issue_id": 999}), 404, "not_found")

    created = client.post(
        "/api/work-orders", json={"issue_id": issue_id, "summary_en": "Clean tubes"}
    )
    assert created.status_code == 201
    order = created.json()
    assert (
        order["state"] == "OPEN" and order["issue_id"] == issue_id and order["asset_id"] == "CH-1"
    )
    assert order["summary_en"] == "Clean tubes"
    assert fake_sim.repairs == []

    # FR-WO-01: one active work order per issue.
    assert_error_object(
        client.post("/api/work-orders", json={"issue_id": issue_id}), 409, "work_order_exists"
    )

    assert (
        client.patch(f"/api/work-orders/{order['id']}", json={"state": "IN_PROGRESS"}).json()[
            "state"
        ]
        == "IN_PROGRESS"
    )
    assert fake_sim.repairs == []

    fixed = client.patch(f"/api/work-orders/{order['id']}", json={"state": "FIXED", "note": "done"})
    assert fixed.status_code == 200
    assert fixed.json()["state"] == "FIXED"
    assert fake_sim.repairs == [{"asset_id": "CH-1"}]
    assert fixed.json()["recovery"]["confirmed"] is False

    detail = client.get(f"/api/issues/{issue_id}").json()
    assert detail["work_orders"][0]["state"] == "FIXED"


def test_invalid_transitions_are_refused(client: TestClient) -> None:
    """FR-WO-02: the state machine is enforced over the API."""
    issue_id = create_fixed_ready_issue(client)
    order_id = client.post("/api/work-orders", json={"issue_id": issue_id}).json()["id"]
    assert_error_object(
        client.patch(f"/api/work-orders/{order_id}", json={"state": "CLOSED"}),
        409,
        "invalid_transition",
    )
    assert_error_object(
        client.patch(f"/api/work-orders/{order_id}", json={"state": "OPEN"}),
        409,
        "invalid_transition",
    )
    assert_error_object(
        client.patch("/api/work-orders/999", json={"state": "IN_PROGRESS"}), 404, "not_found"
    )
    assert_error_object(
        client.patch(f"/api/work-orders/{order_id}", json={"state": "DONE"}),
        422,
        "validation_error",
    )
    assert client.get(f"/api/work-orders/{order_id}").json()["state"] == "OPEN"

    rejected = client.patch(f"/api/work-orders/{order_id}", json={"state": "REJECTED"})
    assert rejected.status_code == 200 and rejected.json()["state"] == "REJECTED"
    assert_error_object(
        client.patch(f"/api/work-orders/{order_id}", json={"state": "IN_PROGRESS"}),
        409,
        "invalid_transition",
    )
    # Rejected is final, so the issue may get a new work order.
    assert client.post("/api/work-orders", json={"issue_id": issue_id}).status_code == 201


def test_fix_fails_safe_when_the_simulator_cannot_repair(client: TestClient, fake_sim: Any) -> None:
    """AI_CODING_RULES rule 3: no FIXED state while the fault is still injected."""
    issue_id = create_fixed_ready_issue(client)
    order_id = client.post("/api/work-orders", json={"issue_id": issue_id}).json()["id"]

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("simulator down", request=request)

    client.app.dependency_overrides[work_orders_api.sim_http_client] = lambda: httpx.Client(  # type: ignore[attr-defined]
        base_url="http://sim.test", transport=httpx.MockTransport(unreachable)
    )
    response = client.patch(f"/api/work-orders/{order_id}", json={"state": "FIXED"})
    assert_error_object(response, 503, "simulator_unavailable")
    assert client.get(f"/api/work-orders/{order_id}").json()["state"] == "OPEN"

    fake_sim.status = 500
    client.app.dependency_overrides[work_orders_api.sim_http_client] = fake_sim.client  # type: ignore[attr-defined]
    assert_error_object(
        client.patch(f"/api/work-orders/{order_id}", json={"state": "FIXED"}), 502, "repair_failed"
    )
    assert client.get(f"/api/work-orders/{order_id}").json()["state"] == "OPEN"
    fake_sim.status = 200
    assert client.patch(f"/api/work-orders/{order_id}", json={"state": "FIXED"}).status_code == 200


def test_technician_feedback_is_stored_as_a_reference_case(client: TestClient) -> None:
    """FR-WO-07, TR-AI-12: feedback is a reference case; nothing is retrained."""
    issue_id = create_fixed_ready_issue(client)
    order_id = client.post("/api/work-orders", json={"issue_id": issue_id}).json()["id"]
    response = client.post(
        f"/api/work-orders/{order_id}/feedback",
        json={
            "confirmed_cause": "NORMAL_WEAR_FOULING",
            "notes": "tubes were fouled",
            "false_alarm": False,
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["confirmed_cause"] == "NORMAL_WEAR_FOULING"
    assert "retrain" in body["usage"]
    assert_error_object(
        client.post(f"/api/work-orders/{order_id}/feedback", json={"confirmed_cause": ""}),
        422,
        "validation_error",
    )
    assert_error_object(
        client.post("/api/work-orders/999/feedback", json={"confirmed_cause": "X"}),
        404,
        "not_found",
    )


# -- recovery (FR-WO-04) ----------------------------------------------------


def feed_baseline(client: TestClient, asset_id: str = "CH-1", days: int | None = None) -> int:
    """Hourly readings for the training period; residuals +-1 kW (sigma ~ 1 kW)."""
    cfg = load_config()
    samples = (days or cfg.chillersense.training_days) * 24
    for index in range(samples):
        residual = 1.0 if index % 2 == 0 else -1.0
        assert (
            post_edge(
                client, "reading_summary", summary(asset_id, at(index), 300.0, residual)
            ).status_code
            == 202
        )
    return samples


def feed_after_fix(
    client: TestClient, start_hour: float, residuals: list[float], asset_id: str = "CH-1"
) -> list[Any]:
    responses = []
    for offset, residual in enumerate(residuals):
        responses.append(
            post_edge(
                client,
                "reading_summary",
                summary(asset_id, at(start_hour + offset), 300.0, residual),
            )
        )
    return responses


def test_fixed_work_order_closes_itself_after_recovery_hours(
    client: TestClient, fake_sim: Any
) -> None:
    """FR-WO-04: FIXED -> (residual in band for recovery_hours) -> CLOSED."""
    cfg = load_config()
    samples = feed_baseline(client)
    issue_id = create_fixed_ready_issue(client)
    order_id = client.post("/api/work-orders", json={"issue_id": issue_id}).json()["id"]

    fixed = client.patch(f"/api/work-orders/{order_id}", json={"state": "FIXED"}).json()
    assert fixed["recovery"]["reason"] == "no_readings_since_fix"
    # The window starts on the sensor clock: the last reading stored before the fix.
    assert fixed["recovery"]["window_start"] == at(samples - 1)
    # Sample stdev of the +-1 kW alternation over 336 readings.
    assert fixed["recovery"]["sigma"] == pytest.approx(1.0, abs=0.01)

    # Hand-closing is refused at every point: recovery is earned, not requested.
    assert_error_object(
        client.patch(f"/api/work-orders/{order_id}", json={"state": "CLOSED"}),
        409,
        "recovery_not_confirmed",
    )

    hours = int(cfg.chillersense.recovery_hours)
    responses = feed_after_fix(client, samples, [0.3] * (hours - 1))
    assert all(response.json()["work_orders_closed"] == [] for response in responses)
    status = client.get(f"/api/work-orders/{order_id}").json()["recovery"]
    assert status["reason"] == "recovery_window_not_elapsed"
    assert status["hours_in_band"] == pytest.approx(hours - 2)

    # The 25th quiet reading completes a 24-hour window.
    closed = feed_after_fix(client, samples + hours, [0.3])[0].json()
    assert closed == {"stored": True, "work_orders_closed": [order_id]}

    order = client.get(f"/api/work-orders/{order_id}").json()
    assert order["state"] == "CLOSED"
    assert order["recovered_at"] == at(samples + hours)
    assert order["recovery"]["confirmed"] is True
    assert order["recovery"]["reason"] == "residual_within_band_for_recovery_hours"
    assert order["recovery"]["window_end"] == at(samples + hours)
    # The record stays frozen after later readings, in band or not.
    feed_after_fix(client, samples + hours + 1, [50.0] * 3)
    assert client.get(f"/api/work-orders/{order_id}").json()["recovery"]["confirmed"] is True
    assert client.get(f"/api/issues/{issue_id}").json()["status"] == "RESOLVED"
    assert client.get("/api/issues").json()["count"] == 0


def test_recovery_needs_the_whole_window_in_band(client: TestClient) -> None:
    """A spike inside the window keeps the order FIXED; it closes once past it."""
    cfg = load_config()
    samples = feed_baseline(client)
    issue_id = create_fixed_ready_issue(client)
    order_id = client.post("/api/work-orders", json={"issue_id": issue_id}).json()["id"]
    client.patch(f"/api/work-orders/{order_id}", json={"state": "FIXED"})

    hours = int(cfg.chillersense.recovery_hours)
    # 10 quiet hours, one spike, then 19 quiet hours: the spike is inside the window.
    feed_after_fix(client, samples, [0.2] * 10 + [9.0] + [0.2] * (hours - 5))
    status = client.get(f"/api/work-orders/{order_id}").json()
    assert status["state"] == "FIXED"
    assert status["recovery"]["reason"] == "residual_outside_band"
    # The run since the spike spans 18 hours between its first and last reading.
    assert status["recovery"]["hours_in_band"] == pytest.approx(hours - 6)

    # Another quiet window after the spike closes it.
    feed_after_fix(client, samples + 10 + 1 + hours - 5, [0.2] * (hours + 1))
    assert client.get(f"/api/work-orders/{order_id}").json()["state"] == "CLOSED"


def test_recovery_fails_safe_without_a_baseline(client: TestClient) -> None:
    """No baseline means no sigma, so no recovery can be confirmed."""
    issue_id = create_fixed_ready_issue(client)
    order_id = client.post("/api/work-orders", json={"issue_id": issue_id}).json()["id"]
    fixed = client.patch(f"/api/work-orders/{order_id}", json={"state": "FIXED"}).json()
    assert fixed["recovery"]["reason"] == "no_baseline"
    feed_after_fix(client, 0, [0.0] * 30)
    assert client.get(f"/api/work-orders/{order_id}").json()["state"] == "FIXED"


def test_untrusted_readings_never_confirm_recovery(client: TestClient) -> None:
    """FR-SD-06: a sensor fault during the window is not a recovery."""
    samples = feed_baseline(client)
    issue_id = create_fixed_ready_issue(client)
    order_id = client.post("/api/work-orders", json={"issue_id": issue_id}).json()["id"]
    client.patch(f"/api/work-orders/{order_id}", json={"state": "FIXED"})

    hours = int(load_config().chillersense.recovery_hours)
    untrusted = [
        summary("CH-1", at(samples + i), 300.0, 0.2, trust={"power_kw": "UNTRUSTED"})
        for i in range(hours + 1)
    ]
    for payload in untrusted:
        assert post_edge(client, "reading_summary", payload).status_code == 202
    order = client.get(f"/api/work-orders/{order_id}").json()
    assert order["state"] == "FIXED"
    assert order["recovery"]["reason"] == "no_readings_since_fix"


# -- persistence (TR-DAT-03, FR-SG-04) ---------------------------------------


def test_state_survives_a_core_restart(
    session_factory: Any, fake_sim: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new process on the same database sees the same doses, issues and orders."""
    first = build_core_app(session_factory, fake_sim, monkeypatch)
    with TestClient(first) as client:
        post_edge(client, "dose_update", {"asset_id": "CH-1", "dose": 77.0})
        issue_id = post_edge(client, "anomaly_candidate", candidate()).json()["issue_id"]
        order_id = client.post("/api/work-orders", json={"issue_id": issue_id}).json()["id"]

    url = str(session_factory.kw["bind"].url)
    second_engine = create_engine(url, future=True)
    second_factory = sessionmaker(
        bind=second_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    second = build_core_app(second_factory, fake_sim, monkeypatch)
    try:
        with TestClient(second) as restarted:
            assert restarted.get("/internal/edge/dose-state").json()["assets"][
                "CH-1"
            ] == pytest.approx(77.0)
            assert restarted.get(f"/api/issues/{issue_id}").json()["status"] == "AWAITING_TRIAL"
            assert restarted.get(f"/api/work-orders/{order_id}").json()["state"] == "OPEN"
    finally:
        second_engine.dispose()


# -- guards (TR-SEC-04, TR-SEC-05) -------------------------------------------


def test_simulator_controls_are_forbidden_outside_demo_mode(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TR-SEC-05: 403 unless DEMO_MODE is true, whatever the simulator would say."""
    # The developer's .env turns demo mode on; the environment variable wins.
    monkeypatch.setenv("DEMO_MODE", "false")
    sim_api.reset_rate_limit()
    assert_error_object(client.get("/api/sim/state"), 403, "forbidden")
    assert_error_object(
        client.post("/api/sim/scenario", json={"name": "drift_after_storm"}), 403, "forbidden"
    )


def test_simulator_controls_in_demo_mode_forward_the_simulator_answer(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMO_MODE", "true")
    sim_api.reset_rate_limit()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"clock": {"day": 3}, "simulated": True})

    monkeypatch.setattr(
        sim_api, "get_http_client", lambda: httpx.Client(transport=httpx.MockTransport(handler))
    )
    response = client.get("/api/sim/state")
    assert response.status_code == 200
    assert response.json()["clock"]["day"] == 3


def test_simulator_controls_are_rate_limited(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TR-SEC-04: the configured limit per window, per caller."""
    monkeypatch.setenv("DEMO_MODE", "true")
    sim_api.reset_rate_limit()
    limit = load_config().api.rate_limit_requests_per_minute
    monkeypatch.setattr(
        sim_api,
        "get_http_client",
        lambda: httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))),
    )
    responses = [client.get("/api/sim/state") for _ in range(limit)]
    assert all(response.status_code == 200 for response in responses)
    blocked = client.get("/api/sim/state")
    assert_error_object(blocked, 429, "rate_limited")
    assert blocked.headers["Retry-After"]


def test_trial_endpoint_refuses_while_the_flag_is_off(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-TR-11 / Phase 3 scope: AWAITING_TRIAL + 409 until TRIAL_ENABLED."""
    monkeypatch.delenv("TRIAL_ENABLED", raising=False)
    issue_id = create_fixed_ready_issue(client)
    body = assert_error_object(client.post(f"/api/issues/{issue_id}/trial"), 409, "trial_disabled")
    assert body["error"]["details"] == {"issue_id": issue_id}
    assert_error_object(client.get("/api/trials/1"), 404, "not_found")

    # With the flag on there is still no orchestrator: say so, never pretend.
    monkeypatch.setenv("TRIAL_ENABLED", "true")
    assert_error_object(client.post(f"/api/issues/{issue_id}/trial"), 501, "not_implemented")
    assert client.get(f"/api/issues/{issue_id}").json()["trials"] == []


def test_trial_endpoint_is_rate_limited(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TRIAL_ENABLED", raising=False)
    issue_id = create_fixed_ready_issue(client)
    trial_rate_limit.reset()
    limit = load_config().api.rate_limit_requests_per_minute
    responses = [client.post(f"/api/issues/{issue_id}/trial") for _ in range(limit)]
    assert all(response.status_code == 409 for response in responses)
    assert_error_object(client.post(f"/api/issues/{issue_id}/trial"), 429, "rate_limited")
    trial_rate_limit.reset()


# -- WebSocket channels (EIR-04, TR-INT-02) ----------------------------------


def test_websocket_channels_carry_versioned_frames(client: TestClient) -> None:
    """Each channel receives its own messages as {"v": 1, "type", "data"}."""
    with (
        client.websocket_connect("/ws/stream") as stream,
        client.websocket_connect("/ws/issues") as issues,
        client.websocket_connect("/ws/network") as network,
    ):
        post_edge(client, "reading_summary", summary("CH-1", at(0), 300.0, 1.0))
        post_edge(client, "anomaly_candidate", candidate())
        post_edge(
            client,
            "link_status",
            {
                "node_id": "node-ch1",
                "state": "UP",
                "signal_dbm": -70.0,
                "latency_ms": 20.0,
                "loss_pct": 0.0,
                "simulated": True,
            },
        )
        post_edge(client, "dose_update", {"asset_id": "CH-1", "dose": 5.0})

        stream_frames = [json.loads(stream.receive_text()) for _ in range(2)]
        issue_frame = json.loads(issues.receive_text())
        network_frame = json.loads(network.receive_text())

    for frame in (*stream_frames, issue_frame, network_frame):
        assert set(frame) == {"v", "type", "data"}
        assert frame["v"] == 1
    assert {frame["type"] for frame in stream_frames} == {"reading_summary", "dose_update"}
    assert issue_frame["type"] == "issue_created" and issue_frame["data"]["asset_id"] == "CH-1"
    assert network_frame["type"] == "link_status" and network_frame["data"]["node_id"] == "node-ch1"
    # FR-NET-08: the simulated label travels with the message.
    assert network_frame["data"]["simulated"] is True
