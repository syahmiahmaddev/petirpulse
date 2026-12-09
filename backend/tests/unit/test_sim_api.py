

def test_fast_forward_on_a_paused_clock_generates_the_skipped_ticks() -> None:
    """The autopilot pauses the clock, then fast-forwards: readings must follow."""
    from fastapi.testclient import TestClient

    from backend.sim.main import app

    with TestClient(app) as client:
        client.post("/reset")
        client.post("/clock", json={"action": "pause"})
        before = client.get("/state").json()["last_tick"]
        client.post("/clock", json={"action": "fast_forward", "days": 2})
        after = client.get("/state").json()["last_tick"]
        assert after - before >= 47  # two days of hourly ticks
