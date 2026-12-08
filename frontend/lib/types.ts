/**
 * Wire types for PetirPulse (EIR-04, TR-INT-03).
 *
 * Hand-written mirrors of `shared/schemas/messages_v1.py` plus the REST shapes
 * the routers return. They are deliberately structural, not generated: the
 * shared module is Pydantic, and a generator would drag a Python build step
 * into the frontend for eight small types.
 *
 * Anything marked TODO is not served by the backend yet — the type exists so
 * the UI can be written against the agreed shape, but it must not be trusted
 * until the endpoint lands.
 */

/** Envelope wrapping every websocket frame from the simulator and core API. */
export interface Envelope<T> {
  v: 1;
  type: string;
  data: T;
}

// -- shared unions (mirror the Literal aliases in messages_v1.py) -----------

export type TrustStatus = "TRUSTED" | "SUSPECT" | "UNTRUSTED";
export type SurgeClass = "LIGHTNING_SURGE" | "MOTOR_STARTUP" | "UNKNOWN";
export type AnomalyKind = "DRIFT" | "VIBRATION" | "SURGE" | "SENSOR" | "LINK";
export type LinkState = "UP" | "DEGRADED" | "DOWN";
export type TrafficLane = "MACHINE" | "TENANT";

// -- simulator -> edge -> core messages (v1) --------------------------------

export interface RawReading {
  schema_version: "1";
  asset_id: string;
  node_id: string;
  ts: string;
  source_ts: string;
  power_kw?: number | null;
  current_a?: number | null;
  voltage_v?: number | null;
  vibration_mm_s?: number | null;
  temp_c?: number | null;
  outdoor_temp_c?: number | null;
  occupancy?: number | null;
  startup_flag: boolean;
}

export interface RawSurgeEvent {
  schema_version: "1";
  event_id: string;
  asset_id: string;
  ts: string;
  peak_v: number;
  rise_us: number;
  duration_us: number;
  energy_j: number;
  start_cmd: boolean;
}

export interface Strike {
  schema_version: "1";
  strike_id: string;
  ts: string;
  lat: number;
  lon: number;
  strength_ka: number;
  distance_km: number;
}

export interface NodeHeartbeat {
  schema_version: "1";
  node_id: string;
  ts: string;
  signal_dbm: number;
  latency_ms: number;
  loss_pct: number;
  state: LinkState;
  simulated: boolean;
}

export interface ReadingSummary {
  schema_version: "1";
  asset_id: string;
  ts: string;
  source_ts: string;
  power: number;
  expected?: number | null;
  residual?: number | null;
  startup_flag: boolean;
  trust: Record<string, TrustStatus>;
}

export interface SurgeEventRecord {
  schema_version: "1";
  event_id: string;
  asset_id: string;
  ts: string;
  peak_v: number;
  rise_us: number;
  duration_us: number;
  energy_j: number;
  start_cmd: boolean;
  /** Serialised as "class" on the wire; renamed here because `class` is reserved. */
  surge_class: SurgeClass;
  dose_increment: number;
}

export interface DoseUpdate {
  schema_version: "1";
  asset_id: string;
  dose: number;
  spd_consumed_pct?: number | null;
}

export interface AnomalyCandidate {
  schema_version: "1";
  asset_id: string;
  kind: AnomalyKind;
  window_start: string;
  window_end: string;
  excess_kw: number;
  residual_stats: Record<string, unknown>;
  trend: number;
  time_left_low?: number | null;
  time_left_high?: number | null;
}

export interface SensorStatus {
  schema_version: "1";
  sensor_id: string;
  node_id: string;
  trust: TrustStatus;
  reasons: string[];
}

export interface LinkStatus {
  schema_version: "1";
  node_id: string;
  state: LinkState;
  signal_dbm: number;
  latency_ms: number;
  loss_pct: number;
  simulated: boolean;
}

export interface ByteCounter {
  schema_version: "1";
  ts: string;
  raw_bytes: number;
  summary_bytes: number;
  lane: TrafficLane;
}

/** Every message kind that can appear in an `Envelope.type`. */
export type MessageKind =
  | "RawReading"
  | "RawSurgeEvent"
  | "Strike"
  | "NodeHeartbeat"
  | "ReadingSummary"
  | "SurgeEventRecord"
  | "DoseUpdate"
  | "AnomalyCandidate"
  | "SensorStatus"
  | "LinkStatus"
  | "ByteCounter";

export interface MessagePayloads {
  RawReading: RawReading;
  RawSurgeEvent: RawSurgeEvent;
  Strike: Strike;
  NodeHeartbeat: NodeHeartbeat;
  ReadingSummary: ReadingSummary;
  SurgeEventRecord: SurgeEventRecord;
  DoseUpdate: DoseUpdate;
  AnomalyCandidate: AnomalyCandidate;
  SensorStatus: SensorStatus;
  LinkStatus: LinkStatus;
  ByteCounter: ByteCounter;
}

/** Envelope narrowed by its `type` — handy for exhaustive switches. */
export type TypedEnvelope<K extends MessageKind = MessageKind> = {
  [P in K]: { v: 1; type: P; data: MessagePayloads[P] };
}[K];

// -- REST: assets ----------------------------------------------------------

export interface Asset {
  id: string;
  name: string;
  type: string;
  parent_id: string | null;
  criticality: number;
  age_years: number;
  spd_id: string | null;
  rated_kw: number | null;
}

export interface AssetDose {
  asset_id: string;
  dose: number;
  spd_consumed_pct: number | null;
  updated_at: string;
  /** True when the number came from the simulator rather than a live edge. */
  simulated?: boolean;
}

export interface AssetDetail extends Asset {
  sensors: SensorStatus[];
  dose: AssetDose | null;
  link: LinkStatus | null;
}

// -- REST: issues and trials ----------------------------------------------

export type IssueStatus =
  | "AWAITING_TRIAL"
  | "IN_TRIAL"
  | "TRIAGED"
  | "ACTIONED"
  | "DISMISSED";

export interface Issue {
  id: number;
  asset_id: string;
  kind: AnomalyKind;
  failure_risk: number;
  tenant_impact: number;
  energy_waste: number;
  score: number;
  excess_kw: number;
  time_left_low: number | null;
  time_left_high: number | null;
  status: IssueStatus;
  review_flag: boolean;
  created_at: string;
  updated_at: string;
}

export interface Trial {
  id: number;
  issue_id: number;
  /** TODO: confirm with backend owner — agent output shape is not finalised. */
  agents: Record<string, unknown>;
  confidence: number;
  recommendation: string | null;
  prompt_version: string;
  created_at: string;
}

export interface WorkOrder {
  id: number;
  issue_id: number;
  asset_id: string;
  title: string;
  /** TODO: confirm with backend owner — status vocabulary not agreed yet. */
  status: string;
  assigned_to: string | null;
  created_at: string;
  closed_at: string | null;
}

// -- REST: storm (FR-SG-09, FR-STM-01..02) --------------------------------

export interface StormWindow {
  start: string;
  end: string;
}

export interface StormTriageEntry {
  asset_id: string;
  dose: number;
}

export interface StormTriageResponse {
  window: StormWindow | null;
  storm: StormWindow | null;
  assets: StormTriageEntry[];
}

export interface StormForecast {
  next_storm_start: string | null;
  next_storm_end: string | null;
  minutes_until: number | null;
  simulated: true;
}

export interface StormRecommendationsResponse {
  forecast_unavailable: boolean;
  actions: string[];
  forecast: StormForecast | null;
}

/** One row of the surge history table (FR-SG-07, FR-SG-08). */
export interface SurgeHistoryEvent {
  /** ISO 8601 with a UTC offset — always aware, never a bare local time. */
  ts: string;
  asset_id: string;
  surge_class: SurgeClass;
  peak_v: number;
  rise_us: number;
  duration_us: number;
  dose_increment: number;
}

/**
 * `GET /api/storm/surges`.
 *
 * `events` is capped by `limit`; `counts` always covers the whole filtered set,
 * so the two are deliberately not the same population.
 */
export interface SurgeHistoryResponse {
  events: SurgeHistoryEvent[];
  counts: Record<SurgeClass, number>;
}

// -- REST: ledger ----------------------------------------------------------

export interface LedgerEntry {
  ts: string;
  asset_id: string;
  kwh_saved: number;
  co2_kg_saved: number;
  /** TODO: confirm with backend owner — MYR conversion needs a tariff config. */
  myr_saved: number | null;
  source: "MEASURED" | "MODELLED";
}

export interface LedgerSummary {
  total_kwh_saved: number;
  total_co2_kg_saved: number;
  total_myr_saved: number | null;
  grid_emission_factor_kg_per_kwh: number | null;
  emission_factor_source: string | null;
  entries: LedgerEntry[];
}

// -- REST: network ---------------------------------------------------------

export interface NetworkNode {
  node_id: string;
  state: LinkState;
  signal_dbm: number;
  latency_ms: number;
  loss_pct: number;
  last_seen: string | null;
  simulated: boolean;
}

export interface NetworkResponse {
  nodes: NetworkNode[];
}

// -- REST: simulator control (TR-SEC-04..05) ------------------------------

export interface SimState {
  clock: {
    now: string;
    speed: number;
    playing: boolean;
    day: number;
    of_days: number;
    progress_pct: number;
  };
  scenario: string | null;
  links: Record<string, LinkState>;
  faults: string[];
}

export interface SimClockRequest {
  action: "play" | "pause" | "speed" | "fast_forward" | "reset";
  speed?: number;
  days?: number;
}

export interface SimScenarioRequest {
  name: string;
  restart_clock?: boolean;
}

export interface SimLinkRequest {
  node_id: string;
  state: LinkState;
}

export interface SimRepairRequest {
  asset_id: string;
}

/** `POST /api/sim/scenario` — the simulator echoes the scenario it switched to. */
export interface SimScenarioResponse {
  started: string;
}

/** `POST /api/sim/repair` — the asset whose dose was reset. */
export interface SimRepairResponse {
  asset_id: string;
}

/** Every error body the API emits: `{"error": {"code", "message"}}`. */
export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
  };
}
