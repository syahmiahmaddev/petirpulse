"""Learning loop (F-13, FR-LRN-01 to FR-LRN-03, TDD 4.7, TR-AI-12).

Technician feedback becomes a reference case with a summary of its features:
asset type, confirmed cause, residual level, dose fraction, sensor status and
outcome (false alarm or not). Similarity is a nearest-neighbour lookup on those
features (default k = 3 from config). Retrieved cases are placed in the
evidence packet ``references`` section.

No model is ever retrained (FR-LRN-03, TR-AI-12). Feedback becomes reference
cases only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import AppConfig
from backend.app.models import (
    Asset,
    DoseState,
    Feedback,
    Issue,
    WorkOrder,
)
from backend.app.repositories.evidence import EvidenceRepository


@dataclass(frozen=True)
class ReferenceCase:
    """One technician-confirmed reference case, sanitised for the packet.

    Contains no ground truth, scenario names, tenant names or personal data.
    """

    case_id: int
    asset_type: str
    confirmed_cause: str
    residual_level: float
    dose_fraction: float
    sensor_status: str
    outcome: str
    distance: float

    def as_packet_item(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "asset_type": self.asset_type,
            "confirmed_cause": self.confirmed_cause,
            "residual_level": self.residual_level,
            "dose_fraction": self.dose_fraction,
            "sensor_status": self.sensor_status,
            "outcome": self.outcome,
        }


class LearningLoop:
    """Nearest-neighbour retrieval over technician-confirmed cases."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def _feedback_rows(self) -> list[tuple[Feedback, WorkOrder, Issue]]:
        """Load every feedback record joined to its work order and issue."""
        stmt = (
            select(Feedback, WorkOrder, Issue)
            .join(WorkOrder, Feedback.work_order_id == WorkOrder.id)
            .join(Issue, WorkOrder.issue_id == Issue.id)
            .order_by(Feedback.id.asc())
        )
        return list(self.session.execute(stmt).all())

    def _asset_type(self, asset_id: str) -> str:
        asset = self.session.get(Asset, asset_id)
        return asset.type if asset is not None else "unknown"

    def _dose_fraction(self, asset_id: str) -> float:
        dose = self.session.get(DoseState, asset_id)
        if dose is None or dose.spd_consumed_pct is None:
            return 0.0
        return round(max(0.0, dose.spd_consumed_pct) / 100.0, 4)

    def _sensor_status(self, asset_id: str) -> str:
        sensors = EvidenceRepository(self.session).sensors(asset_id)
        if not sensors:
            return "UNKNOWN"
        worst = {"UNTRUSTED", "SUSPECT", "TRUSTED"}
        for sensor in sensors:
            if sensor.trust in worst:
                return sensor.trust
        return "TRUSTED"

    def _residual_level(self, issue: Issue) -> float:
        """Normalised residual severity (0 to 1) from the issue's excess_kw."""
        asset = self.session.get(Asset, issue.asset_id)
        rated = asset.rated_kw if asset is not None and asset.rated_kw else 1.0
        return round(min(1.0, max(0.0, issue.excess_kw / rated)), 4) if rated else 0.0

    def features_for_issue(self, issue: Issue) -> dict[str, Any]:
        """Compute the feature vector for a live issue (FR-LRN-02 lookup key)."""
        return {
            "asset_type": self._asset_type(issue.asset_id),
            "residual_level": self._residual_level(issue),
            "dose_fraction": self._dose_fraction(issue.asset_id),
            "sensor_status": self._sensor_status(issue.asset_id),
        }

    def _case_features(self, feedback: Feedback, issue: Issue) -> dict[str, Any]:
        stored = feedback.features_json or {}
        return {
            "asset_type": stored.get("asset_type") or self._asset_type(issue.asset_id),
            "residual_level": float(stored.get("residual_level", 0.0) or 0.0),
            "dose_fraction": float(stored.get("dose_fraction", 0.0) or 0.0),
            "sensor_status": stored.get("sensor_status") or "UNKNOWN",
        }

    def _distance(self, target: dict[str, Any], candidate: dict[str, Any]) -> float:
        """Weighted Euclidean distance over normalised features.

        Categorical features (asset_type, sensor_status) contribute 0 when equal
        and 1 when different. Numeric features are already 0..1.
        """
        type_term = 0.0 if target["asset_type"] == candidate["asset_type"] else 1.0
        sensor_term = 0.0 if target["sensor_status"] == candidate["sensor_status"] else 1.0
        residual_term = abs(target["residual_level"] - candidate["residual_level"])
        dose_term = abs(target["dose_fraction"] - candidate["dose_fraction"])
        # Residual level and dose fraction are the strongest similarity signals;
        # asset type and sensor status are secondary.
        return round(
            (0.4 * residual_term + 0.3 * dose_term + 0.2 * type_term + 0.1 * sensor_term),
            4,
        )

    def retrieve(self, issue: Issue, cfg: AppConfig) -> list[ReferenceCase]:
        """Return the top-k similar reference cases for ``issue`` (FR-LRN-02).

        With no stored feedback the list is empty, which keeps the packet honest.
        """
        rows = self._feedback_rows()
        if not rows:
            return []
        target = self.features_for_issue(issue)
        k = max(1, cfg.trial.reference_cases_k)
        scored: list[ReferenceCase] = []
        for feedback, work_order, case_issue in rows:
            if (case_issue.evidence_json or {}).get("demo_seed"):
                continue  # demo jobs never become reference cases
            features = self._case_features(feedback, case_issue)
            distance = self._distance(target, features)
            outcome = "false_alarm" if feedback.false_alarm else "confirmed"
            scored.append(
                ReferenceCase(
                    case_id=feedback.id,
                    asset_type=features["asset_type"],
                    confirmed_cause=feedback.confirmed_cause,
                    residual_level=features["residual_level"],
                    dose_fraction=features["dose_fraction"],
                    sensor_status=features["sensor_status"],
                    outcome=outcome,
                    distance=distance,
                )
            )
        scored.sort(key=lambda case: (case.distance, case.case_id))
        return scored[:k]


def reference_cases_for_packet(
    issue: Issue, session: Session, cfg: AppConfig
) -> list[dict[str, Any]]:
    """Build the ``references`` list for the evidence packet (TDD 5.1).

    The packet only sees sanitised case summaries, never ground truth or
    personal data (TR-SEC-08).
    """
    cases = LearningLoop(session).retrieve(issue, cfg)
    return [case.as_packet_item() for case in cases]
