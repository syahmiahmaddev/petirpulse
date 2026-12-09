"""Hourly reading generator for CH-1, PU-1, PU-2 and SB-1 (FR-SIM-01, FR-SIM-02).

Design notes
------------
* One :class:`numpy.random.Generator`, seeded from ``simulation.seed`` through
  deterministic named sub-streams, is the only random source (FR-SIM-06,
  TR-DAT-02). Nothing here calls ``random`` or ``numpy.random.*`` directly.
* Everything the static environment decides (context, base load, noise, strike
  list, surge shapes) is precomputed into immutable numpy arrays when the
  generator is built. Faults, repairs, warm waves and link-downs are applied per
  sample as time-window lookups, so starting a scenario never shifts later noise
  (FR-SIM-05, FR-SIM-10).
* Current is the line current of a three-phase system:
  ``I = P * 1000 / (sqrt(3) * U_line * pf)`` where ``U_line`` is the line-to-line
  voltage. SB-1 (switchboard, no rotating load) publishes the same three-phase
  relation on its bus so SensorDoctor's power/current/voltage consistency check
  holds. ``power_factor = 0.9`` is a modelling assumption, not a validated
  engineering value (config proposal in the Phase 1 report).
* Nothing in an emitted message says *why* a signal changed: scenario names and
  fault details never leave this process (TR-ARC-04, EIR-08).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

from backend.app.config import load_config

# ---------------------------------------------------------------------------
# Tuning numbers with no home in config/config.yaml yet.
# Every entry below is a proposal for the config owner (TR-ARC-06).
# ---------------------------------------------------------------------------
SIM_DEFAULTS: dict[str, Any] = {
    # Context weather: sub-tropical office building, outdoor air temperature.
    "outdoor_mean_c": 27.5,  # proposed: annual mean outdoor air temperature
    "outdoor_diurnal_amplitude_c": 4.5,  # proposed: half of the day/night swing
    "outdoor_peak_hour": 15.0,  # proposed: daily cycle peaks mid-afternoon
    "outdoor_warm_wave_c": 7.0,  # proposed: warm wave used by hot_afternoon
    "indoor_rise_c": 3.0,  # proposed: CH-1 space temperature above outdoor air
    "day_to_day_sigma_c": 0.8,  # proposed: weather persistence noise
    # Occupancy as a fraction of design occupancy.
    "occupancy_weekday_day": 0.85,  # proposed: weekday 08:00-18:00 office load
    "occupancy_weekday_evening": 0.12,  # proposed
    "occupancy_weekend_day": 0.10,  # proposed
    "occupancy_weekend_evening": 0.05,  # proposed
    # Load model: power follows occupancy, then outdoor temperature.
    "power_track_ratio": 0.7,  # proposed: share of load driven by occupancy
    "power_follow_delay_hours": 1.0,  # proposed: thermal mass lag of the building
    "power_base_fraction": 0.15,  # proposed: always-on base load of rated_kw
    "power_occupancy_gain": 1.0,  # proposed: full-occupancy load multiplier
    "power_temp_gain_per_c": 0.03,  # proposed: extra chiller load per degree
    "power_noise_sigma": 0.02,  # proposed: relative noise, fraction of power
    "power_max_fraction": 1.15,  # proposed: short-term overload is realistic
    "power_quantum_kw": 0.001,  # proposed: raw gateway resolution
    # Electrical model.
    "nominal_voltage_v": 400.0,  # proposed: 3-phase 230/400 V 50 Hz supply
    "voltage_noise_v": 2.5,  # proposed
    "voltage_sag_v": 6.0,  # proposed: dip in the hour a surge fires
    # Mechanical signatures.
    "vibration_base_mm_s": 1.6,  # proposed: healthy pump rms vibration
    "vibration_load_gain": 1.4,  # proposed
    "vibration_age_gain_per_year": 0.04,  # proposed: slow wear with age
    "vibration_noise_mm_s": 0.12,  # proposed
    # Startup behaviour.
    "startup_probability": 0.06,  # proposed: share of hours with a start command
    # Lightning and surge shape. Thresholds come from config surge.
    "storms_per_month": 3.5,  # proposed: tropical thunderstorm season
    "storm_duration_hours": 2.5,  # proposed: mean storm length
    "strikes_per_storm_lambda": 4.0,  # proposed: mean Poisson strikes per storm
    "building_lat": 3.1390,  # proposed: synthetic building, no real address
    "building_lon": 101.6869,  # proposed: synthetic building, no real address
    "strike_radius_km": 8.0,  # proposed: storm cell footprint (>= config radius)
    "strike_strength_ka_min": 10.0,  # proposed
    "strike_strength_ka_max": 120.0,  # proposed
    "direct_hit_probability": 0.25,  # proposed: strike within the surge radius
    # Strikes that come with a scenario's lightning surges (storm demo, AT-05).
    "scenario_strike_distance_km": 1.5,  # proposed: inside the correlation radius
    "scenario_strike_lead_s": 1.0,  # proposed: the strike precedes its surge
    "scenario_strike_strength_ka": 60.0,  # proposed: mid-range strike
    "surge_assets_per_strike": 2,  # proposed: assets sharing one SPD
    "surge_offset_floor_s": 0.2,  # proposed: inside surge.correlation_window_s
    "surge_offset_ceiling_share": 0.8,  # proposed: share of correlation_window_s
    "lightning_peak_v_min": 1600.0,  # proposed: > surge.lightning_min_peak_v
    "lightning_peak_v_max": 4200.0,  # proposed
    "lightning_rise_us_min": 2.0,  # proposed
    "lightning_rise_us_max": 16.0,  # proposed: < surge.lightning_max_rise_us
    "lightning_duration_us_min": 40.0,  # proposed
    "lightning_duration_us_max": 120.0,  # proposed
    "lightning_energy_j": 320.0,  # proposed: base energy per event
    "startup_peak_v_min": 320.0,  # proposed: < surge.startup_max_peak_v
    "startup_peak_v_max": 680.0,  # proposed
    "startup_rise_us_min": 60.0,  # proposed: slow rise
    "startup_rise_us_max": 300.0,  # proposed
    "startup_duration_us_min": 120000.0,  # proposed: > startup_min_duration_us
    "startup_duration_us_max": 260000.0,  # proposed
    "startup_energy_j": 45.0,  # proposed
    # Network link model, sent as NodeHeartbeat (FR-NET-04, FR-NET-06).
    "link_signal_base_dbm": -78.0,  # proposed
    "link_signal_sigma_dbm": 1.5,  # proposed
    "link_latency_base_ms": 28.0,  # proposed
    "link_latency_sigma_ms": 4.0,  # proposed
    "link_loss_base_pct": 0.2,  # proposed
    "link_loss_sigma_pct": 0.15,  # proposed
    "link_degraded_signal_dbm": -95.0,  # proposed
    "link_degraded_latency_ms": 110.0,  # proposed
    "link_degraded_loss_pct": 6.0,  # proposed
    "link_down_signal_dbm": -120.0,  # proposed
    "link_down_sample_sigma_share": 0.1,  # proposed: variation while down
}

_TWO_PI = 2.0 * math.pi


# ---------------------------------------------------------------------------
# Config snapshot
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AssetModel:
    """Static electrical and mechanical description of one simulated asset."""

    asset_id: str
    node_id: str
    kind: str
    rated_kw: float
    criticality: float
    age_years: float
    exposure_weight: float
    base_kw: float  # always-on design load
    tag: int  # stable per-asset index


@dataclass(frozen=True)
class SimConfig:
    """The subset of ``config/config.yaml`` the simulator needs (TR-ARC-06)."""

    seed: int
    days: int
    interval_minutes: int
    default_speed_hours_per_second: float
    power_factor: float
    voltage_v: float
    surge: dict[str, float]
    network_nodes: tuple[str, ...]
    link_update_seconds: int
    flatline_tolerance: float
    tz: str = "Asia/Kuala_Lumpur"
    # The edge's baseline training period (chillersense.training_days). The
    # simulator does not use it; /state reports it so the demo console can start
    # a fault after the baseline has learned normal behaviour.
    training_days: int = 14
    # Raw samples one generated reading stands for (see simulation.raw_sample_period_s).
    raw_samples_per_reading: int = 1

    @classmethod
    def from_app_config(cls, cfg: Any) -> SimConfig:
        return cls(
            seed=int(cfg.simulation.seed),
            days=int(cfg.simulation.days),
            interval_minutes=int(cfg.simulation.interval_minutes),
            default_speed_hours_per_second=float(cfg.simulation.default_speed_hours_per_second),
            power_factor=float(cfg.sensor_doctor.power_factor),
            voltage_v=float(SIM_DEFAULTS["nominal_voltage_v"]),
            surge={
                "correlation_window_s": float(cfg.surge.correlation_window_s),
                "correlation_radius_km": float(cfg.surge.correlation_radius_km),
                "lightning_min_peak_v": float(cfg.surge.lightning_min_peak_v),
                "lightning_max_rise_us": float(cfg.surge.lightning_max_rise_us),
                "startup_max_peak_v": float(cfg.surge.startup_max_peak_v),
                "startup_min_duration_us": float(cfg.surge.startup_min_duration_us),
                "ref_v": float(cfg.surge.ref_v),
                "exponent_p": float(cfg.surge.exponent_p),
                "duration_factor_ref_us": float(cfg.surge.duration_factor_ref_us),
            },
            network_nodes=tuple(cfg.network.nodes),
            link_update_seconds=max(1, int(cfg.network.link_update_seconds)),
            flatline_tolerance=float(cfg.sensor_doctor.flatline_tolerance),
            training_days=int(cfg.chillersense.training_days),
            raw_samples_per_reading=max(
                1,
                round(cfg.simulation.interval_minutes * 60 / cfg.simulation.raw_sample_period_s),
            ),
        )

    @property
    def dt_hours(self) -> float:
        return self.interval_minutes / 60.0

    @property
    def sample_count(self) -> int:
        """Samples per channel for the configured duration."""
        return round(self.days * 24 * 60 / self.interval_minutes)


def sub_stream(root_seed: int, name: str) -> np.random.Generator:
    """Deterministic named child stream: same (seed, name) gives the same numbers.

    Using named streams keeps the generator stable when a predictor needs to add
    a draw: earlier streams are unaffected (FR-SIM-06).
    """
    key = sum((i + 1) * ord(ch) for i, ch in enumerate(name))
    return np.random.default_rng(
        np.random.SeedSequence(entropy=int(root_seed), spawn_key=(int(key),))
    )


# ---------------------------------------------------------------------------
# Record types (generator internal; serialised by backend.sim.streamer)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StrikeRecord:
    """One lightning strike (FR-SIM-03)."""

    strike_id: str
    ts: datetime
    lat: float
    lon: float
    strength_ka: float
    distance_km: float


@dataclass(frozen=True)
class SurgeRecord:
    """One surge event on one asset (FR-SIM-04)."""

    event_id: str
    asset_id: str
    ts: datetime
    peak_v: float
    rise_us: float
    duration_us: float
    energy_j: float
    start_cmd: bool
    strike_id: str | None = None  # internal correlation only, never serialised


@dataclass(frozen=True)
class ReadingArrays:
    """Base (fault-free) signals for one asset, indexed by sample."""

    power_kw: np.ndarray
    voltage_v: np.ndarray
    vibration_mm_s: np.ndarray
    temp_c: np.ndarray
    startup: np.ndarray


# ---------------------------------------------------------------------------
# Generator
# ---------------------------------------------------------------------------


class Generator:
    """Deterministic baseline signals plus the strike and surge catalogue."""

    def __init__(
        self,
        config: SimConfig,
        *,
        start_ts: datetime | None = None,
        root_seed: int | None = None,
        app_config: Any | None = None,
    ) -> None:
        self.config = config
        self.app_config = app_config if app_config is not None else load_config()
        self.root_seed = int(config.seed if root_seed is None else root_seed)
        self.start_ts = start_ts or datetime(2026, 1, 5, 0, 0, tzinfo=UTC)  # a Monday
        self.n = config.sample_count
        self.timestamps = [
            self.start_ts + timedelta(minutes=config.interval_minutes * i) for i in range(self.n)
        ]
        self.assets = self._build_assets()
        self.node_assets: dict[str, list[str]] = {node: [] for node in config.network_nodes}
        for asset in self.assets.values():
            self.node_assets.setdefault(asset.node_id, []).append(asset.asset_id)
        self._build_context()
        self._build_readings()
        self._build_surges()
        self._build_links()

    # -- construction --------------------------------------------------------

    def _build_assets(self) -> dict[str, AssetModel]:
        cfg = self.app_config
        declared = [
            (asset_id, asset)
            for asset_id, asset in cfg.assets.items()
            if asset.type in {"chiller", "pump", "switchboard"}
        ]
        kinds = [asset.type for _, asset in declared]
        node_by_kind: dict[str, str] = {}
        for node, kind in zip(cfg.network.nodes, kinds, strict=False):
            node_by_kind.setdefault(kind, node)

        plant_kw = sum(float(a.rated_kw or 0.0) for _, a in declared)
        network_nodes = set(cfg.network.nodes)
        assets: dict[str, AssetModel] = {}
        for index, (asset_id, asset) in enumerate(declared):
            rated = float(asset.rated_kw or 0.0)
            if asset.type == "switchboard":
                # SB-1 meters the whole plant.
                rated = rated or plant_kw or 500.0
                base_kw = plant_kw * float(SIM_DEFAULTS["power_base_fraction"])
            else:
                base_kw = rated * float(SIM_DEFAULTS["power_base_fraction"])
            # One node per asset: node-<asset id> when configured (PU-2 -> node-pu2),
            # otherwise the first node of that kind (CH-1/SB-1 share node-ch1/node-sb1).
            own_node = f"node-{asset_id.lower().replace('-', '')}"
            node_id = own_node if own_node in network_nodes else node_by_kind.get(asset.type)
            assets[asset_id] = AssetModel(
                asset_id=asset_id,
                node_id=node_id or own_node,
                kind=asset.type,
                rated_kw=rated,
                criticality=float(asset.criticality or 0.5),
                age_years=float(asset.age_years or 0.0),
                exposure_weight=float(asset.exposure_weight or 1.0),
                base_kw=base_kw,
                tag=index,
            )
        return assets

    def _build_context(self) -> None:
        """Outdoor temperature, occupancy and hour of day for the whole run (FR-SIM-02)."""
        rng = sub_stream(self.root_seed, "context")
        hours = np.arange(self.n, dtype=float) * self.config.dt_hours
        absolute_hour = self.start_ts.hour + hours
        hour_of_day = np.mod(absolute_hour, 24.0)
        day_index = np.floor(absolute_hour / 24.0).astype(int)
        weekday = (self.start_ts.weekday() + day_index) % 7  # 0 = Monday

        day_noise = rng.normal(
            0.0, SIM_DEFAULTS["day_to_day_sigma_c"], size=int(day_index.max()) + 2
        )
        cycle = np.cos(_TWO_PI * (hour_of_day - SIM_DEFAULTS["outdoor_peak_hour"]) / 24.0)
        weather = (
            SIM_DEFAULTS["outdoor_mean_c"]
            + SIM_DEFAULTS["outdoor_diurnal_amplitude_c"] * cycle
            + day_noise[day_index]
        )

        is_weekday = weekday < 5
        is_day = (hour_of_day >= 8.0) & (hour_of_day < 18.0)
        occupancy = np.where(
            is_day,
            np.where(
                is_weekday,
                SIM_DEFAULTS["occupancy_weekday_day"],
                SIM_DEFAULTS["occupancy_weekend_day"],
            ),
            np.where(
                is_weekday,
                SIM_DEFAULTS["occupancy_weekday_evening"],
                SIM_DEFAULTS["occupancy_weekend_evening"],
            ),
        ) * (1.0 + rng.normal(0.0, 0.05, size=self.n))

        self.outdoor_temp_c = weather.astype(float)
        self.occupancy = np.clip(occupancy, 0.0, 1.0).astype(float)
        self.hour_of_day = hour_of_day.astype(float)
        self.weekday = weekday
        self._load_proxy = self._build_load_proxy()

    def _build_load_proxy(self) -> np.ndarray:
        """Normalised building load: follows lagged occupancy, then temperature."""
        lag = round(SIM_DEFAULTS["power_follow_delay_hours"] / self.config.dt_hours)
        occupancy = self.occupancy
        if lag > 0:
            head = np.repeat(occupancy[:1], lag)
            occupancy = np.concatenate([head, occupancy])[: self.n]
        temp_norm = (self.outdoor_temp_c - SIM_DEFAULTS["outdoor_mean_c"]) / max(
            SIM_DEFAULTS["outdoor_diurnal_amplitude_c"], 1e-6
        )
        return (
            SIM_DEFAULTS["power_track_ratio"] * occupancy
            + SIM_DEFAULTS["power_temp_gain_per_c"] * temp_norm
        )

    def _power_model(self, asset: AssetModel, load: np.ndarray) -> np.ndarray:
        """Design power before noise: follows load and outdoor temperature (FR-SIM-01)."""
        if asset.kind == "switchboard":
            return asset.base_kw * (1.0 + 0.9 * load) + asset.rated_kw * 0.25 * np.clip(
                load, 0.0, 1.0
            )
        gain = SIM_DEFAULTS["power_occupancy_gain"]
        warm = (self.outdoor_temp_c - SIM_DEFAULTS["outdoor_mean_c"]) * SIM_DEFAULTS[
            "power_temp_gain_per_c"
        ]
        if asset.kind == "chiller":
            return asset.base_kw + asset.rated_kw * (
                0.55 * gain * np.clip(load, 0.0, 1.6) + warm / 10.0
            )
        return asset.base_kw + asset.rated_kw * 0.45 * gain * np.clip(load + 0.25, 0.0, 1.3)

    def _build_readings(self) -> None:
        """Base signals per asset (FR-SIM-01). Always fault free."""
        self.readings: dict[str, ReadingArrays] = {}
        load = self._load_proxy
        for asset in self.assets.values():
            rng = sub_stream(self.root_seed, f"readings:{asset.asset_id}")
            aging = 1.0 + SIM_DEFAULTS["vibration_age_gain_per_year"] * asset.age_years
            design = self._power_model(asset, load)
            power = np.clip(
                design * (1.0 + rng.normal(0.0, SIM_DEFAULTS["power_noise_sigma"], self.n)),
                0.05,
                asset.rated_kw * SIM_DEFAULTS["power_max_fraction"],
            )
            voltage = self.config.voltage_v + rng.normal(
                0.0, SIM_DEFAULTS["voltage_noise_v"], self.n
            )

            if asset.kind == "pump":
                vibration = SIM_DEFAULTS["vibration_base_mm_s"] * aging * (
                    1.0 + SIM_DEFAULTS["vibration_load_gain"] * np.clip(load, 0.0, 1.0)
                ) + rng.normal(0.0, SIM_DEFAULTS["vibration_noise_mm_s"], self.n)
            elif asset.kind == "chiller":
                vibration = SIM_DEFAULTS["vibration_base_mm_s"] * 0.8 * aging + rng.normal(
                    0.0, SIM_DEFAULTS["vibration_noise_mm_s"], self.n
                )
            else:
                vibration = np.zeros(self.n)

            if asset.kind == "chiller":
                temp = (
                    self.outdoor_temp_c
                    + SIM_DEFAULTS["indoor_rise_c"]
                    + rng.normal(0.0, 0.25, self.n)
                )
            elif asset.kind == "pump":
                temp = (
                    self.outdoor_temp_c * 0.6
                    + 6.0
                    + 4.0 * np.clip(load, 0.0, 1.0)
                    + rng.normal(0.0, 0.3, self.n)
                )
            else:
                temp = self.outdoor_temp_c * 0.5 + 8.0 + rng.normal(0.0, 0.3, self.n)

            startup = np.zeros(self.n, dtype=bool)
            if asset.kind in {"pump", "chiller"}:
                start_rng = sub_stream(self.root_seed, f"startup:{asset.asset_id}")
                startup = start_rng.random(self.n) < SIM_DEFAULTS["startup_probability"]
                startup &= self.occupancy > 0.2  # no start command in the night

            self.readings[asset.asset_id] = ReadingArrays(
                power_kw=power.astype(float),
                voltage_v=voltage.astype(float),
                vibration_mm_s=vibration.astype(float),
                temp_c=temp.astype(float),
                startup=startup,
            )

    def _build_surges(self) -> None:
        """Storms, strikes and their surge events (FR-SIM-03, FR-SIM-04)."""
        rng = sub_stream(self.root_seed, "storms")
        d = SIM_DEFAULTS
        radius = self.config.surge["correlation_radius_km"]
        last_ts = self.timestamps[-1]
        storms: list[tuple[float, float]] = []
        # The first storm is always the afternoon of simulated day 2, so every
        # acceptance scenario and the live demo can rely on one (FR-SIM-06).
        cursor = 24.0 - float(rng.uniform(12.0, 17.0))
        storms.append(
            (24.0 + float(rng.uniform(0.0, 1.0)), 24.0 + float(rng.uniform(0.0, 1.0)) + 2.0)
        )
        cursor = storms[0][1]
        storm_days = max(1.0, self.config.days * d["storms_per_month"] / 30.0 - 1.0)
        for _ in range(int(rng.poisson(storm_days))):
            # Afternoon/evening convective storms, at least one day apart.
            start = cursor + float(rng.uniform(0.2, 1.0)) * 24.0 + float(rng.uniform(12.0, 17.0))
            length = min(8.0, max(0.5, float(rng.exponential(d["storm_duration_hours"]))))
            storms.append((start, start + length))
            cursor = start + length
        self.storms = [
            (self.start_ts + timedelta(hours=a), self.start_ts + timedelta(hours=b))
            for a, b in storms
        ]

        strikes: list[StrikeRecord] = []
        surges: list[SurgeRecord] = []
        index = 0
        for storm_start, storm_end in storms:
            for _ in range(int(rng.poisson(d["strikes_per_storm_lambda"]))):
                offset = float(rng.uniform(0.0, max(storm_end - storm_start, 0.1)))
                ts = self.start_ts + timedelta(hours=storm_start + offset)
                if ts >= last_ts:
                    continue
                if rng.random() < d["direct_hit_probability"]:
                    distance = 0.2 + float(rng.uniform(0.0, radius * 0.8))
                else:
                    distance = radius + float(rng.uniform(0.5, d["strike_radius_km"] - radius))
                angle = float(rng.uniform(0.0, _TWO_PI))
                strike = StrikeRecord(
                    strike_id=f"STK-{index:04d}",
                    ts=ts,
                    lat=round(d["building_lat"] + distance * math.cos(angle) / 111.0, 5),
                    lon=round(d["building_lon"] + distance * math.sin(angle) / 111.0, 5),
                    strength_ka=round(
                        float(
                            rng.uniform(d["strike_strength_ka_min"], d["strike_strength_ka_max"])
                        ),
                        1,
                    ),
                    distance_km=round(distance, 3),
                )
                strikes.append(strike)
                index += 1
                if distance > radius:
                    continue
                candidates = [a for a in self.assets.values() if a.kind != "switchboard"]
                count = min(d["surge_assets_per_strike"], len(candidates))
                for pick in rng.choice(len(candidates), size=count, replace=False):
                    surges.append(self._lightning_surge(rng, candidates[int(pick)], strike))

        for asset in self.assets.values():
            for sample in np.nonzero(self.readings[asset.asset_id].startup)[0]:
                surges.append(self._startup_surge(rng, asset, self.timestamps[int(sample)]))

        strikes.sort(key=lambda s: s.ts)
        surges.sort(key=lambda s: s.ts)
        self.strikes = strikes
        self.surges = surges

    def _lightning_surge(
        self, rng: np.random.Generator, asset: AssetModel, strike: StrikeRecord
    ) -> SurgeRecord:
        """Fast rise, high peak, inside the strike correlation window."""
        d = SIM_DEFAULTS
        offset = float(
            rng.uniform(
                d["surge_offset_floor_s"],
                self.config.surge["correlation_window_s"] * d["surge_offset_ceiling_share"],
            )
        )
        peak = float(rng.uniform(d["lightning_peak_v_min"], d["lightning_peak_v_max"]))
        return SurgeRecord(
            event_id=f"SRG-{strike.strike_id}-{asset.asset_id}",
            asset_id=asset.asset_id,
            ts=strike.ts + timedelta(seconds=offset),
            peak_v=round(peak, 1),
            rise_us=round(
                float(rng.uniform(d["lightning_rise_us_min"], d["lightning_rise_us_max"])), 2
            ),
            duration_us=round(
                float(rng.uniform(d["lightning_duration_us_min"], d["lightning_duration_us_max"])),
                2,
            ),
            energy_j=round(
                d["lightning_energy_j"] * asset.exposure_weight * rng.uniform(0.6, 1.6), 2
            ),
            start_cmd=False,
            strike_id=strike.strike_id,
        )

    def _startup_surge(
        self, rng: np.random.Generator, asset: AssetModel, ts: datetime
    ) -> SurgeRecord:
        """Low peak, long duration, a coincident start command (FR-SG-01)."""
        d = SIM_DEFAULTS
        return SurgeRecord(
            event_id=f"SRG-START-{asset.asset_id}-{ts.strftime('%Y%m%dT%H%M')}",
            asset_id=asset.asset_id,
            ts=ts,
            peak_v=round(float(rng.uniform(d["startup_peak_v_min"], d["startup_peak_v_max"])), 1),
            rise_us=round(
                float(rng.uniform(d["startup_rise_us_min"], d["startup_rise_us_max"])), 2
            ),
            duration_us=round(
                float(rng.uniform(d["startup_duration_us_min"], d["startup_duration_us_max"])), 2
            ),
            energy_j=float(d["startup_energy_j"]),
            start_cmd=True,
            strike_id=None,
        )

    def _build_links(self) -> None:
        """Per-node link baselines (FR-NET-04, FR-NET-06)."""
        rng = sub_stream(self.root_seed, "links")
        d = SIM_DEFAULTS
        self.link_signal: dict[str, float] = {}
        self.link_latency: dict[str, float] = {}
        self.link_loss: dict[str, float] = {}
        for node in self.config.network_nodes:
            self.link_signal[node] = float(
                rng.normal(d["link_signal_base_dbm"], d["link_signal_sigma_dbm"])
            )
            self.link_latency[node] = float(
                max(1.0, rng.normal(d["link_latency_base_ms"], d["link_latency_sigma_ms"]))
            )
            self.link_loss[node] = float(
                max(0.0, rng.normal(d["link_loss_base_pct"], d["link_loss_sigma_pct"]))
            )

    # -- helpers -------------------------------------------------------------

    def current_a(self, power_kw: float, voltage_v: float) -> float:
        """Three-phase line current from power, line-to-line voltage and power factor."""
        denominator = math.sqrt(3.0) * max(voltage_v, 1.0) * self.config.power_factor
        return round(max(power_kw, 0.0) * 1000.0 / denominator, 2)

    def sample_index(self, ts: datetime) -> int:
        """Index of the hourly sample slot that contains ``ts``."""
        delta = (ts - self.start_ts).total_seconds() / (self.config.interval_minutes * 60.0)
        return math.floor(delta)

    def ts_at(self, index: int) -> datetime:
        return self.timestamps[min(max(index, 0), self.n - 1)]


__all__ = [
    "SIM_DEFAULTS",
    "AssetModel",
    "Generator",
    "ReadingArrays",
    "SimConfig",
    "StrikeRecord",
    "SurgeRecord",
    "sub_stream",
]
