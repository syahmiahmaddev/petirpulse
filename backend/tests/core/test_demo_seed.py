"""Demo data for the technician phone: labelled, idempotent, kept out of estimates."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.services.demo_seed import load_seed


def test_seed_creates_labelled_work_orders_and_history(client: TestClient) -> None:
    seed = load_seed()
    first = client.post("/api/demo/technician-seed")
    assert first.status_code == 201, first.text
    body = first.json()
    assert len(body["work_orders_created"]) == len(seed["work_orders"])
    assert body["inspections_created"] == len(seed["inspections"])

    orders = client.get("/api/work-orders", params={"active": True}).json()
    rows = orders.get("work_orders", orders) if isinstance(orders, dict) else orders
    demo = [row for row in rows if row.get("demo")]
    assert {row["asset_id"] for row in demo} == {job["asset"] for job in seed["work_orders"]}

    history = client.get("/api/assets/PU-1/maintenance").json()
    records = history.get("records", history) if isinstance(history, dict) else history
    assert records and all(r["notes"].startswith("[Demo]") for r in records)


def test_seeding_twice_adds_nothing(client: TestClient) -> None:
    client.post("/api/demo/technician-seed")
    again = client.post("/api/demo/technician-seed").json()
    assert again["work_orders_created"] == []
    assert again["inspections_created"] == 0


def test_seed_is_refused_outside_demo_mode(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("DEMO_MODE", "false")
    assert client.post("/api/demo/technician-seed").status_code == 403
