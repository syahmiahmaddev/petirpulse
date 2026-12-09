"""Technician inspection records: saving, comparing and feeding the trial."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from backend.app.config import MaintenanceConfig
from backend.app.services.maintenance import compare


class _Row:
    def __init__(self, **values: Any) -> None:
        self.vibration_mm_s = values.get("vibration_mm_s")
        self.temp_c = values.get("temp_c")
        self.current_a = values.get("current_a")
        self.condition = values.get("condition", "GOOD")


CFG = MaintenanceConfig()


def test_first_record_has_nothing_to_compare() -> None:
    result = compare([], {"vibration_mm_s": 2.0}, "GOOD", CFG)
    assert result["status"] == "FIRST_RECORD"
    assert result["findings"]["vibration_mm_s"]["method"] == "first"


def test_few_records_use_percentage_change() -> None:
    previous = [_Row(vibration_mm_s=2.0)]
    result = compare(previous, {"vibration_mm_s": 3.0}, "GOOD", CFG)
    finding = result["findings"]["vibration_mm_s"]
    assert finding["method"] == "pct_change"
    assert finding["pct_change"] == 50.0
    assert result["status"] == "ANOMALOUS"
    assert result["flagged_fields"] == ["vibration_mm_s"]


def test_enough_records_use_z_score() -> None:
    previous = [_Row(temp_c=value) for value in (40.0, 41.0, 39.5, 40.5)]
    normal = compare(previous, {"temp_c": 40.8}, "GOOD", CFG)
    assert normal["findings"]["temp_c"]["method"] == "z_score"
    assert normal["status"] == "NORMAL"
    hot = compare(previous, {"temp_c": 48.0}, "GOOD", CFG)
    assert hot["findings"]["temp_c"]["z"] >= CFG.z_threshold
    assert hot["status"] == "ANOMALOUS"


def test_worse_condition_is_anomalous_even_with_normal_values() -> None:
    previous = [_Row(vibration_mm_s=2.0, condition="GOOD")]
    result = compare(previous, {"vibration_mm_s": 2.1}, "FAIR", CFG)
    assert result["condition_worsened"] is True
    assert result["status"] == "ANOMALOUS"


def _post(client: TestClient, asset_id: str, **body: Any) -> Any:
    payload = {"technician": "Aiman", "condition": "GOOD", "action_taken": "INSPECTED"}
    payload.update(body)
    return client.post(f"/api/assets/{asset_id}/maintenance", json=payload)


def test_records_are_saved_compared_and_listed(client: TestClient) -> None:
    for value in (2.0, 2.1, 1.9, 2.0):
        assert _post(client, "PU-1", vibration_mm_s=value).status_code == 201
    response = _post(client, "PU-1", vibration_mm_s=6.5, condition="FAIR", notes="noisy bearing")
    assert response.status_code == 201
    body = response.json()
    assert body["comparison"]["status"] == "ANOMALOUS"
    assert body["comparison"]["findings"]["vibration_mm_s"]["method"] == "z_score"
    # No open issue on PU-1, so the anomaly raises an INSPECTION issue.
    assert body["issue_created"] is True
    assert body["issue_id"] is not None

    listed = client.get("/api/assets/PU-1/maintenance").json()
    assert listed["count"] == 5
    assert listed["records"][0]["vibration_mm_s"] == 6.5  # newest first

    issue = client.get(f"/api/issues/{body['issue_id']}").json()
    assert issue["kind"] == "INSPECTION"
    assert issue["status"] == "AWAITING_TRIAL"


def test_record_validation(client: TestClient) -> None:
    assert _post(client, "NOPE", vibration_mm_s=1.0).status_code == 404
    empty = _post(client, "PU-1")
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "empty_record"
    assert _post(client, "PU-1", condition="BROKEN", notes="x").status_code == 422


def test_trial_packet_carries_the_latest_inspections(
    client: TestClient, session_factory: Any
) -> None:
    from backend.app.config import load_config
    from backend.app.models import Issue
    from backend.app.trial.packet import build_packet

    for value in (2.0, 2.2, 2.1, 7.0):
        _post(client, "PU-2", vibration_mm_s=value)
    with session_factory() as session:
        issue = session.query(Issue).filter(Issue.asset_id == "PU-2").first()
        assert issue is not None
        packet = build_packet(issue, session, load_config())
    section = next(item for item in packet.items if item.section == "inspections")
    assert section.data["count"] == 4
    assert section.data["records"][-1]["vibration_mm_s"] == 7.0
    assert section.data["records"][-1]["comparison_status"] == "ANOMALOUS"


def test_work_order_list_and_delivery_receipt(client: TestClient) -> None:
    from backend.tests.core.test_core_api import create_fixed_ready_issue

    issue_id = create_fixed_ready_issue(client)
    order = client.post("/api/work-orders", json={"issue_id": issue_id}).json()
    listed = client.get("/api/work-orders").json()
    assert [row["id"] for row in listed["work_orders"]] == [order["id"]]
    first = client.post(f"/api/work-orders/{order['id']}/delivered").json()
    assert first["sent_at"] is not None
    assert first["delivery_s"] is not None and first["delivery_s"] >= 0
    again = client.post(f"/api/work-orders/{order['id']}/delivered").json()
    assert again["sent_at"] == first["sent_at"]


def test_a_saved_inspection_can_be_corrected_and_is_compared_again(client: TestClient) -> None:
    _post(client, "PU-1", vibration_mm_s=2.0)
    wrong = _post(client, "PU-1", vibration_mm_s=20.0).json()
    assert wrong["comparison"]["status"] == "ANOMALOUS"

    fixed = client.patch(f"/api/maintenance/{wrong['id']}", json={"vibration_mm_s": 2.1, "notes": "typo"})
    assert fixed.status_code == 200, fixed.text
    body = fixed.json()
    assert body["vibration_mm_s"] == 2.1
    assert body["notes"] == "typo"
    assert body["comparison"]["status"] == "NORMAL"


def test_a_saved_inspection_can_be_deleted(client: TestClient) -> None:
    row = _post(client, "CH-1", temp_c=7.0).json()
    assert client.delete(f"/api/maintenance/{row['id']}").status_code == 200
    records = client.get("/api/assets/CH-1/maintenance").json()["records"]
    assert all(record["id"] != row["id"] for record in records)
    assert client.delete(f"/api/maintenance/{row['id']}").status_code == 404
