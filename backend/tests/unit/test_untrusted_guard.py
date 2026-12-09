"""FR-TR-09 / AT-09: an UNTRUSTED sensor in the packet forces human review."""

from datetime import UTC, datetime

from backend.app.trial.orchestrator import _untrusted_sensor_evidence
from backend.app.trial.packet import EvidenceItem, EvidencePacket


def _packet(trust: str) -> EvidencePacket:
    now = datetime(2026, 1, 20, tzinfo=UTC)
    return EvidencePacket(
        issue_id=1,
        asset_id="PU-1",
        generated_at=now,
        window_start=now,
        window_end=now,
        items=[
            EvidenceItem(id="E1", section="asset", summary="asset"),
            EvidenceItem(
                id="E4",
                section="sensor_health",
                summary="health",
                data={"sensors": [{"sensor_id": "PU-1:power_kw", "trust": trust}]},
            ),
        ],
    )


def test_untrusted_sensor_is_cited() -> None:
    assert _untrusted_sensor_evidence(_packet("UNTRUSTED")) == ["E4"]


def test_trusted_and_suspect_sensors_do_not_force_review() -> None:
    assert _untrusted_sensor_evidence(_packet("TRUSTED")) == []
    assert _untrusted_sensor_evidence(_packet("SUSPECT")) == []
