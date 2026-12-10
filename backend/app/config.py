"""Typed configuration loader for PetirPulse (config/config.yaml + environment variables, TR-ARC-06)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "config.yaml"


class SimulationConfig(BaseModel):
    seed: int = 42
    days: int = 30
    interval_minutes: int = 60
    default_speed_hours_per_second: float = 1.0
    # How often a meter would be read if every raw sample went upstream. The
    # simulator generates one reading per interval; the raw-byte counter counts
    # interval_minutes * 60 / raw_sample_period_s samples for it, which is what
    # the edge's one summary per interval replaces.
    raw_sample_period_s: float = 10.0


class AssetConfig(BaseModel):
    type: str
    rated_kw: float | None = None
    criticality: float | None = None
    age_years: float | None = None
    spd: str | None = None
    exposure_weight: float | None = None
    capacity: float | None = None


class SensorDoctorConfig(BaseModel):
    flatline_samples: int = 6
    flatline_tolerance: float = 0.001
    gap_multiplier: float = 2.0
    mismatch_tolerance: float = 0.15
    power_factor: float = 0.9
    ranges: dict[str, tuple[float, float]] = Field(default_factory=dict)
    # proposed: soft flags (missing value, power mismatch) repeated this many
    # samples in a row make a sensor UNTRUSTED (TDD 4.2 "repeated soft flags").
    soft_flag_repeat_limit: int = 2


class ChillerSenseConfig(BaseModel):
    training_days: int = 14
    k_sigma: float = 2.0
    drift_days: int = 3
    vibration_cycles: int = 3
    failure_threshold_excess_pct: float = 20.0
    prediction_interval: float = 0.8
    recovery_hours: int = 24
    # proposed: Ridge regularisation strength for the baseline regression (FR-CS-01)
    ridge_alpha: float = 1.0
    # proposed: one pump operating cycle, the window the vibration slope is taken over
    vibration_window_hours: int = 24


class SurgeConfig(BaseModel):
    correlation_window_s: float = 5.0
    correlation_radius_km: float = 5.0
    lightning_min_peak_v: float = 1500.0
    lightning_max_rise_us: float = 20.0
    startup_max_peak_v: float = 800.0
    startup_min_duration_us: float = 100000.0
    ref_v: float = 1000.0
    exponent_p: float = 2.0
    duration_factor_ref_us: float = 50.0
    spd_warning_pct: float = 70.0
    spd_critical_pct: float = 85.0
    storm_end_quiet_minutes: int = 60


class RankingConfig(BaseModel):
    weights: dict[str, float] = Field(
        default_factory=lambda: {"failure_risk": 0.5, "tenant_impact": 0.3, "energy_waste": 0.2}
    )
    failure_risk_blend: dict[str, float] = Field(
        default_factory=lambda: {"residual_severity": 0.5, "dose_fraction": 0.3, "trend_slope": 0.2}
    )


class TrialConfig(BaseModel):
    per_call_timeout_s: float = 20.0
    retries_per_call: int = 1
    min_confidence: float = 0.60
    max_range_ratio: float = 1.0
    missing_agent_confidence_cap: float = 0.5
    # Below this many baseline-scored readings, and with no technician
    # inspection, the evidence is too thin for an automatic decision: the trial
    # goes to HUMAN_REVIEW whatever the Judge says.
    min_evidence_readings: int = 24
    # When neither the AI judge nor the cache gives a verdict, show one from
    # fixed rules over the packet, labelled, always sent to a person.
    rules_fallback: bool = False
    temperature: float = 0.1
    max_trials_per_hour: int = 30
    reference_cases_k: int = 3
    prompt_version: str = "v1"
    # Feature flag: the LLM trial arrives in Phase 6. While false the trial
    # endpoint answers 409 and new issues stay AWAITING_TRIAL (TR-AI-04).
    enabled: bool = False


class LLMConfig(BaseModel):
    provider: str = "openai_compatible"
    base_url_env: str = "LLM_BASE_URL"
    api_key_env: str = "LLM_API_KEY"
    model_env: str = "LLM_MODEL"
    # Sent as ``reasoning_effort`` to reasoning models; empty to leave it out.
    reasoning_effort: str | None = None
    # Provider token limit per minute; calls are paced to stay under it.
    tokens_per_minute: int | None = None
    # Output tokens assumed per call when estimating a request before sending it.
    output_token_reserve: int = 800


class LedgerConfig(BaseModel):
    grid_emission_factor_kg_per_kwh: float | None = None
    emission_factor_source: str | None = None
    emission_factor_year: int | None = None
    undetected_failure_assumption: str = "fault discovered at projected failure date"


class MaintenanceConfig(BaseModel):
    """Technician inspection records and their comparison with earlier ones."""

    # |z| at or above this, against earlier records, marks a value anomalous.
    z_threshold: float = 3.0
    # With too few earlier records for a z-score, a change of this many percent
    # against the previous record marks the value anomalous.
    pct_change_threshold: float = 30.0
    # Earlier records needed before the z-score is used.
    min_history_for_z: int = 3
    # Records included in the trial evidence packet.
    packet_records: int = 5
    # Raise an INSPECTION issue when a record is anomalous and the asset has no
    # open issue, so SIDANG MESIN can try it.
    raise_issue_on_anomaly: bool = True


class StormModeConfig(BaseModel):
    forecast_lead_minutes: int = 30
    # The building, for the storm map. Synthetic, matching the simulator's
    # proposed site; replace with the real site when there is one.
    site_lat: float = 3.1390
    site_lon: float = 101.6869


class NetworkConfig(BaseModel):
    link_update_seconds: int = 5
    phone_delivery_target_s: int = 10
    nodes: list[str] = Field(
        default_factory=lambda: ["node-ch1", "node-pu1", "node-pu2", "node-sb1"]
    )


class APIConfig(BaseModel):
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    demo_mode_env: str = "DEMO_MODE"
    # TR-SEC-04: requests allowed per window per caller on protected endpoints
    rate_limit_requests_per_minute: int = 30
    rate_limit_window_s: float = 60.0


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = ""
    llm_provider: str = "openai_compatible"
    # Pacing limit for the chosen provider plan; empty or 0 = no pacing.
    llm_tokens_per_minute: str | None = None
    demo_mode: bool = True
    core_api_url: str = "http://localhost:8000"
    edge_url: str = "http://localhost:8001"
    sim_url: str = "http://localhost:8002"
    database_url: str = f"sqlite:///{REPO_ROOT / 'data' / 'petirpulse.db'}"


class AppConfig(BaseModel):
    simulation: SimulationConfig = Field(default_factory=SimulationConfig)
    assets: dict[str, AssetConfig] = Field(default_factory=dict)
    sensor_doctor: SensorDoctorConfig = Field(default_factory=SensorDoctorConfig)
    chillersense: ChillerSenseConfig = Field(default_factory=ChillerSenseConfig)
    surge: SurgeConfig = Field(default_factory=SurgeConfig)
    ranking: RankingConfig = Field(default_factory=RankingConfig)
    trial: TrialConfig = Field(default_factory=TrialConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    ledger: LedgerConfig = Field(default_factory=LedgerConfig)
    maintenance: MaintenanceConfig = Field(default_factory=MaintenanceConfig)
    storm_mode: StormModeConfig = Field(default_factory=StormModeConfig)
    network: NetworkConfig = Field(default_factory=NetworkConfig)
    api: APIConfig = Field(default_factory=APIConfig)
    env: EnvSettings = Field(default_factory=EnvSettings)

    @property
    def demo_mode(self) -> bool:
        raw = os.getenv(self.api.demo_mode_env)
        if raw is not None:
            return raw.strip().lower() in {"1", "true", "yes", "on"}
        return self.env.demo_mode

    @property
    def trial_enabled(self) -> bool:
        """TRIAL_ENABLED env var wins over ``trial.enabled`` in config.yaml."""
        raw = os.getenv("TRIAL_ENABLED")
        if raw is not None:
            return raw.strip().lower() in {"1", "true", "yes", "on"}
        return self.trial.enabled


@lru_cache(maxsize=1)
def load_config(config_path: Path | None = None) -> AppConfig:
    path = config_path or Path(os.getenv("PETIRPULSE_CONFIG", str(DEFAULT_CONFIG_PATH)))
    raw: dict[str, Any] = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}
    return AppConfig(**raw, env=EnvSettings())
