"""Storm mode and post-storm triage (F-11, F-15, FR-SG-09, FR-STM-01, FR-STM-02, TDD 4.9).

Post-storm triage: a storm ends when no strikes occur for
``surge.storm_end_quiet_minutes``. Assets are then ranked by the dose they
absorbed during that last storm (sum of ``dose_increment`` on surge events
inside the storm window).

Storm mode: when a thunderstorm is forecast within
``storm_mode.forecast_lead_minutes``, a small rule table recommends switching
servers to UPS, preparing generators and checking every SPD at or above the
configured warning threshold (named from current SPD status).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import AppConfig, load_config
from backend.app.models import Asset, DoseState, StrikeModel, SurgeEventModel


@dataclass(frozen=True)
class StormTriageItem:
    """One asset in the post-storm inspection list."""

    asset_id: str
    asset_type: str
    dose_absorbed: float
    spd_consumed_pct: float | None
    rank: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "asset_type": self.asset_type,
            "dose_absorbed": self.dose_absorbed,
            "spd_consumed_pct": self.spd_consumed_pct,
            "rank": self.rank,
        }


class StormTriage:
    """Compute the post-storm inspection ranking from operational data."""

    def __init__(self, session: Session, cfg: AppConfig | None = None) -> None:
        self.session = session
        self.cfg = cfg or load_config()

    @property
    def quiet_minutes(self) -> int:
        return int(self.cfg.surge.storm_end_quiet_minutes)

    def _strikes(self) -> list[StrikeModel]:
        stmt = select(StrikeModel).order_by(StrikeModel.ts.asc())
        return list(self.session.scalars(stmt))

    def _clusters(self) -> list[tuple[datetime, datetime]]:
        """Group strikes into storms separated by more than the quiet window."""
        strikes = self._strikes()
        if not strikes:
            return []
        clusters: list[list[StrikeModel]] = [[strikes[0]]]
        for strike in strikes[1:]:
            if strike.ts - clusters[-1][-1].ts <= timedelta(minutes=self.quiet_minutes):
                clusters[-1].append(strike)
            else:
                clusters.append([strike])
        return [(cluster[0].ts, cluster[-1].ts) for cluster in clusters]

    def last_storm_window(self) -> tuple[datetime, datetime] | None:
        """Return (start, end) of the most recent storm, or None."""
        clusters = self._clusters()
        if not clusters:
            return None
        return clusters[-1]

    def triage(self) -> list[StormTriageItem]:
        """Rank assets by dose absorbed during the last storm (FR-SG-09)."""
        window = self.last_storm_window()
        if window is None:
            return []
        start, end = window
        stmt = (
            select(SurgeEventModel)
            .where(SurgeEventModel.ts >= start, SurgeEventModel.ts <= end)
            .order_by(SurgeEventModel.ts.asc())
        )
        events = list(self.session.scalars(stmt))

        dose_by_asset: dict[str, float] = {}
        for event in events:
            dose_by_asset[event.asset_id] = dose_by_asset.get(event.asset_id, 0.0) + float(
                event.dose_increment or 0.0
            )

        items: list[StormTriageItem] = []
        for asset_id, dose in sorted(dose_by_asset.items(), key=lambda kv: (-kv[1], kv[0])):
            if dose <= 0:
                continue
            asset = self.session.get(Asset, asset_id)
            dose_state = self.session.get(DoseState, asset_id)
            items.append(
                StormTriageItem(
                    asset_id=asset_id,
                    asset_type=asset.type if asset is not None else "unknown",
                    dose_absorbed=round(dose, 6),
                    spd_consumed_pct=(
                        dose_state.spd_consumed_pct if dose_state is not None else None
                    ),
                    rank=len(items) + 1,
                )
            )
        return items


def post_storm_triage(session: Session, cfg: AppConfig | None = None) -> list[StormTriageItem]:
    """Convenience wrapper used by tests and the API."""
    return StormTriage(session, cfg).triage()


def storm_triage(session: Session, cfg: AppConfig | None = None) -> list[StormTriageItem]:
    """Alias for ``post_storm_triage``."""
    return post_storm_triage(session, cfg)


class StormMode:
    """Storm-mode precautions based on a forecast and current SPD status."""

    def __init__(self, session: Session, cfg: AppConfig | None = None) -> None:
        self.session = session
        self.cfg = cfg or load_config()

    @property
    def lead_minutes(self) -> int:
        return int(self.cfg.storm_mode.forecast_lead_minutes)

    @property
    def warning_threshold(self) -> float:
        return float(self.cfg.surge.spd_warning_pct)

    def is_forecast(self, minutes_to_storm: int | None) -> bool:
        if minutes_to_storm is None:
            return True
        return int(minutes_to_storm) <= self.lead_minutes

    def recommendations(self, minutes_to_storm: int | None = 0) -> list[str]:
        """Return the rule-table precautions (FR-STM-01, FR-STM-02)."""
        if not self.is_forecast(minutes_to_storm):
            return []

        recs: list[str] = ["Switch servers to UPS", "Prepare generators"]

        stmt = select(DoseState)
        for state in self.session.scalars(stmt):
            pct = state.spd_consumed_pct
            if pct is None or pct < self.warning_threshold:
                continue
            recs.append(f"Check {state.asset_id} (SPD at {pct:.0f}% consumed)")

        seen: set[str] = set()
        unique: list[str] = []
        for item in recs:
            if item in seen:
                continue
            seen.add(item)
            unique.append(item)
        return unique


def storm_mode_recommendations(
    session: Session,
    cfg: AppConfig | None = None,
    minutes_to_storm: int | None = 0,
) -> list[str]:
    """Convenience wrapper used by tests and the API."""
    return StormMode(session, cfg).recommendations(minutes_to_storm)


def recommendations(
    session: Session,
    cfg: AppConfig | None = None,
    minutes_to_storm: int | None = 0,
) -> list[str]:
    """Alias for ``storm_mode_recommendations``."""
    return storm_mode_recommendations(session, cfg, minutes_to_storm)
