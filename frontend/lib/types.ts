
/**
 * Wire types for PetirPulse (EIR-04, TR-INT-03).
 *
 * Hand-written mirrors of `shared/schemas/messages_v1.py` plus the REST shapes the
 * routers actually return. They are deliberately structural, not generated: the
 * shared module is Pydantic, and a generator would drag a Python build step into
 * the frontend for a dozen small types.
 *
 * Every shape here was checked against a running core API and against captured
 * WebSocket frames. Where the backend and an earlier draft disagreed, the backend
 * wins — see docs/DECISIONS.md D-006 for the snake_case event types.
 */

// -- shared unions (mirror the Literal aliases in messages_v1.py) -----------

export type TrustStatus = "TRUSTED" | "SUSPECT" | "UNTRUSTED";
export type SurgeClass = "LIGHTNING_SURGE" | "MOTOR_STARTUP" | "UNKNOWN";
export type AnomalyKind = "DRIFT" | "VIBRATION" | "SURGE" | "SENSOR" | "LINK";
export type LinkState = "UP" | "DEGRADED" | "DOWN";
export type TrafficLane = "MACHINE" | "TENANT";

/** Fixed work-order vocabulary (AI_CODING_RULES §1). */
export type WorkOrderState = "OPEN" | "IN_PROGRESS" | "FIXED" | "CLOSED" | "REJECTED";

/** Fixed verdict causes (AI_CODING_RULES §1). */
export type VerdictCause =
  | "LIGHTNING_DAMAGE"
  | "NORMAL_WEAR_FOULING"
  | "NORMAL_LOAD"
  | "SENSOR_FAULT"
  | "LINK_DOWN";

/** Fixed dispositions (AI_CODING_RULES §1). */
export type Disposition = "WORK_ORDER" | "MONITOR" | "HUMAN_REVIEW";

/**
 * Issue statuses the backend actually uses.
 *
 * `AWAITING_TRIAL` is the only open status until Phase 6; `RESOLVED` and
 * `REJECTED` are the closed ones (`repositories/ops.py`).
 */
export type IssueStatus =
  | "AWAITING_TRIAL"
  | "WORK_ORDER"
  | "MONITOR"
  | "HUMAN_REVIEW"
  | "RESOLVED"
  | "REJECTED";

/** SPD status computed by the backend from the configured thresholds. */
export type SpdStatus = "OK" | "WARNING" | "CRITICAL" | "UNKNOWN";

// -- WebSocket envelope -----------------------------------------------------

/** Envelope wrapping every WebSocket frame from the core API. */
export interface Envelope<T> {
  v: 1;
  type: string;
  data: T;
}

// -- edge -> core payloads (v1) ---------------------------------------------

export interface ReadingSummary {
  schema_version: "1";
  asset_id: string;
  ts: string;
  source_ts: string;
  power: number;
  expected: number | null;
  residual: number | null;
  startup_flag: boolean;
  /** Per-channel trust; the reading's overall trust is the worst of these. */
  trust: Record<string, TrustStatus>;
}

/**
 * A classified surge as it arrives on `/ws/stream`.
 *
 * `surge_class` is serialised as `class` on the wire (`by_alias=True` in
 * `services/ingest.py`) because `class` is a reserved word in TypeScript; the
 * reader in `useLiveEvents.ts` renames it.
 */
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
  surge_class: SurgeClass;
  dose_increment: number;
}

export interface DoseUpdate {
  schema_version: "1";
  asset_id: string;
  dose: number;
  spd_consumed_pct: number | null;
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

/**
 * Every frame type the core API publishes, keyed by its wire `type`.
 *
 * These are snake_case because that is what `services/ingest.py` and
 * `services/work_orders.py` publish (D-006).
 */
export interface MessagePayloads {
  reading_summary: ReadingSummary;
  surge_event: SurgeEventRecord;
  dose_update: DoseUpdate;
  sensor_status: SensorStatus;
  issue_created: IssueSummary;
  issue_updated: IssueSummary;
  work_order_created: WorkOrder;
  work_order_updated: WorkOrder;
  link_status: LinkStatus;
  byte_counter: ByteCounter;
  work_order_delivered: WorkOrderDelivery;
  maintenance_recorded: MaintenanceRecord;
  TrialStarted: TrialStartedEvent;
  VerdictReady: VerdictReadyEvent;
}

export type MessageKind = keyof MessagePayloads;

/** `/ws/issues` `TrialStarted`: a trial began for an issue. */
export interface TrialStartedEvent {
  issue_id: number;
  asset_id: string;
  trial_id?: number | null;
}

/** `/ws/issues` `VerdictReady`: a trial finished. */
export interface VerdictReadyEvent {
  issue_id: number;
  asset_id: string;
  trial_id: number;
  disposition: Disposition;
  review_flag: boolean;
  cached: boolean;
  mock: boolean;
  verdict: Verdict | null;
  work_order_id: number | null;
}

/** Envelope narrowed by its `type` — handy for exhaustive switches. */
export type TypedEnvelope<K extends MessageKind = MessageKind> = {
  [P in K]: { v: 1; type: P; data: MessagePayloads[P] };
}[K];

// -- REST: assets ----------------------------------------------------------

/** One row of `GET /api/assets`. */
export interface AssetSummary {
  id: string;
  name: string;
  type: string;
  rated_kw: number | null;
  criticality: number | null;
  age_years: number | null;
  spd_id: string | null;
  trust: TrustStatus;
  dose: number;
  /** Always the modelling-assumption disclaimer; never a validated law. */
  dose_model: string;
  spd_consumed_pct: number | null;
  spd_status: SpdStatus;
  open_issues: number;
  open_work_orders: number;
}

export interface AssetsResponse {
  assets: AssetSummary[];
}

/** One sensor row of `GET /api/assets/{id}` (D-003). */
export interface AssetSensor {
  sensor_id: string;
  type: string;
  node_id: string;
  trust: TrustStatus;
  reasons: string[];
  range: { min: number; max: number };
}

/** `GET /api/assets/{id}` — the asset plus its sensor health (FR-UI-02). */
export interface AssetDetail extends AssetSummary {
  /** Configured thresholds, so the UI never hard-codes them (D-004, TR-ARC-06). */
  spd_warning_pct: number;
  spd_critical_pct: number;
  sensors: AssetSensor[];
}

/** One reading of `GET /api/assets/{id}/timeline`. */
export interface TimelineReading {
  ts: string;
  power_kw: number;
  expected_kw: number | null;
  residual_kw: number | null;
  /** Worst trust across the reading's channels, as stored. */
  trust: TrustStatus;
  startup_flag: boolean;
}

/** One surge of `GET /api/assets/{id}/timeline` (a reduced row). */
export interface TimelineSurge {
  ts: string;
  surge_class: SurgeClass;
  peak_v: number;
  dose_increment: number;
}

export interface TimelineResponse {
  asset_id: string;
  /** Oldest first — the router reverses the descending query. */
  readings: TimelineReading[];
  /** Newest first. */
  surges: TimelineSurge[];
  dose: {
    dose: number;
    updated_at: string | null;
    dose_model: string;
  };
}

// -- REST: issues ----------------------------------------------------------

/** Predicted time to failure, in days. Either bound may be absent. */
export interface TimeLeftDays {
  low: number | null;
  high: number | null;
}

/**
 * One row of the ranked list (FR-RK-06), as `services/issues.py::summary` builds it.
 *
 * `verdict` and `recommended_action` are `null` until Phase 6 runs a trial; the UI
 * must show "awaiting trial" rather than an empty badge.
 */
export interface IssueSummary {
  id: number;
  asset_id: string;
  kind: AnomalyKind;
  status: IssueStatus;
  score: number;
  failure_risk: number;
  tenant_impact: number;
  energy_waste: number;
  excess_kw: number;
  time_left_days: TimeLeftDays;
  review_flag: boolean;
  verdict: Verdict | null;
  /** The latest trial's disposition, or null before any trial. */
  disposition?: Disposition | null;
  trial_id?: number | null;
  /** True when the verdict came from the offline cache (FR-TR-11). */
  cached?: boolean;
  /** True when the verdict came from the mock LLM provider. */
  mock?: boolean;
  recommended_action: string | null;
  created_at: string;
  updated_at: string;
}

/**
 * A verdict as stored on an issue summary.
 *
 * Phase 6 produces these; the shape is mirrored from the issue summary response.
 */
export interface Verdict {
  cause: VerdictCause;
  confidence: number;
  priority: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
  reason: string;
  actions: string[];
  /** `[low, high]` days, or null when the judge gave no range. */
  time_left_days: [number, number] | null;
  needs_human_confirmation: boolean;
  /** Further inspection or information the judge says would settle the case. */
  missing_evidence?: string[];
}

/** `POST /api/issues/{id}/trial`: the outcome of one SIDANG MESIN run. */
export interface TrialStartResult {
  trial_id: number;
  issue_id: number;
  disposition: Disposition;
  review_flag: boolean;
  cached: boolean;
  mock: boolean;
  verdict: Verdict | null;
  work_order_id: number | null;
  ticket_ids: number[];
  error: string | null;
}

export interface OverrideRate {
  overrides: number;
  verdicts: number;
  /** `null` — not 0 — while no verdict exists: an unmeasured rate is not zero. */
  rate: number | null;
}

/** The three terms of the priority score, as configured (FR-RK-04, TR-ARC-06). */
export interface RankingWeights {
  failure_risk: number;
  tenant_impact: number;
  energy_waste: number;
}

export interface IssuesResponse {
  issues: IssueSummary[];
  count: number;
  override_rate: OverrideRate;
  /** From config, so the UI never hard-codes a weight (rule 6). */
  weights: RankingWeights;
}

/** `evidence.residual_stats` — the only place the edge's training sigma appears. */
export interface ResidualStats {
  sigma?: number;
  k_sigma?: number;
  drift_days?: number;
  daily_mean_residuals_kw?: number[];
  threshold_kw?: number;
}

export interface IssueEvidence {
  window_start: string | null;
  window_end: string | null;
  trend_kw_per_day: number;
  residual_stats: ResidualStats;
  ranking: {
    residual_severity: number;
    dose_fraction: number;
    trend_slope: number;
  };
}

export interface WorkOrderBrief {
  id: number;
  state: WorkOrderState;
  created_at: string | null;
  fixed_at: string | null;
  recovered_at: string | null;
}

export interface OverrideBrief {
  id: number;
  action: string;
  new_cause: string | null;
  reason: string;
  ts: string | null;
}

/** `GET /api/issues/{id}` — the ranked row plus its evidence. */
export interface IssueDetail extends IssueSummary {
  asset_type: string | null;
  rated_kw: number | null;
  criticality: number | null;
  evidence: IssueEvidence;
  work_orders: WorkOrderBrief[];
  overrides: OverrideBrief[];
  trials: number[];
  override_rate: OverrideRate;
}

// -- REST: work orders -----------------------------------------------------

/** `WorkOrderService.to_dict`. */
export interface WorkOrder {
  id: number;
  issue_id: number;
  asset_id: string | null;
  state: WorkOrderState;
  created_at: string | null;
  sent_at: string | null;
  fixed_at: string | null;
  recovered_at: string | null;
  summary_en: string | null;
  summary_ms: string | null;
  recovery: unknown;
  /** Made by the demo seed (DEMO_MODE), not by a trial; shown with a label. */
  demo?: boolean;
}

// -- REST: storm -----------------------------------------------------------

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

export interface LedgerEmissionFactor {
  kg_per_kwh: number | null;
  source: string | null;
  year: number | null;
  configured: boolean;
  /** `"emission factor not configured"` while the factor is unset (TR-SUS-03). */
  message: string | null;
}

export interface LedgerMetric {
  metric: string;
  title: string;
  value: number | null;
  unit: string;
  label: string;
  available: boolean;
  message: string | null;
  assumptions: Record<string, unknown>;
}

/**
 * `GET /api/ledger`.
 *
 * Every figure carries `label: "estimate"` and an assumptions object (FR-SUS-01..08).
 */
export interface LedgerResponse {
  available: boolean;
  reason: string | null;
  metrics: LedgerMetric[];
  label: string;
  emission_factor: LedgerEmissionFactor;
}

// -- REST: maintenance (technician inspections) ----------------------------

export type InspectionCondition = "GOOD" | "FAIR" | "POOR";
export type InspectionAction = "INSPECTED" | "CLEANED" | "ADJUSTED" | "REPAIRED" | "REPLACED_PART";
export type InspectionField = "vibration_mm_s" | "temp_c" | "current_a";

export interface InspectionFinding {
  value: number;
  history: number;
  method: "first" | "pct_change" | "z_score";
  mean: number | null;
  std: number | null;
  z: number | null;
  previous: number | null;
  pct_change: number | null;
  flagged: boolean;
}

export interface InspectionComparison {
  status: "FIRST_RECORD" | "NORMAL" | "ANOMALOUS";
  flagged_fields: InspectionField[];
  previous_condition: InspectionCondition | null;
  condition_worsened: boolean;
  severity: number;
  findings: Partial<Record<InspectionField, InspectionFinding>>;
  records_compared: number;
  thresholds: { z: number; pct_change: number; min_history_for_z: number };
}

export interface MaintenanceRecord {
  id: number;
  asset_id: string;
  work_order_id: number | null;
  issue_id: number | null;
  technician: string;
  vibration_mm_s: number | null;
  temp_c: number | null;
  current_a: number | null;
  condition: InspectionCondition;
  action_taken: InspectionAction;
  notes: string;
  comparison: InspectionComparison;
  recorded_at: string;
  /** Only on the POST response and the live frame. */
  issue_created?: boolean;
}

export interface MaintenanceCreate {
  technician: string;
  condition: InspectionCondition;
  action_taken: InspectionAction;
  notes?: string;
  vibration_mm_s?: number | null;
  temp_c?: number | null;
  current_a?: number | null;
  work_order_id?: number | null;
}

export interface MaintenanceList {
  records: MaintenanceRecord[];
  count: number;
}

// -- REST: work orders (phone) ---------------------------------------------

export interface WorkOrderList {
  work_orders: WorkOrder[];
  count: number;
}

/** `POST /api/work-orders/{id}/delivered` and the `work_order_delivered` frame. */
export interface WorkOrderDelivery extends WorkOrder {
  delivery_s: number | null;
  delivery_target_s: number;
}

// -- REST: storm map ---------------------------------------------------------

export interface StrikePoint {
  ts: string;
  lat: number;
  lon: number;
  distance_km: number;
  strength_ka: number;
  east_km: number;
  north_km: number;
}

export interface StrikeMap {
  site: { lat: number; lon: number };
  correlation_radius_km: number;
  strikes: StrikePoint[];
  count: number;
  simulated: boolean;
}

// -- REST: network ---------------------------------------------------------

export interface NetworkNode {
  node_id: string;
  state: LinkState;
  signal_dbm: number;
  latency_ms: number;
  loss_pct: number;
  ts: string | null;
  /** FR-NET-08: every simulated 5G element is labelled. */
  simulated: boolean;
}

export interface ByteCounters {
  raw_bytes: number;
  summary_bytes: number;
  reduction_pct: number | null;
  lane: TrafficLane;
  ts: string | null;
  raw_counter_source: string;
  simulated: boolean;
}

export interface NetworkLaneCounter {
  lane: TrafficLane;
  raw_bytes: number;
  summary_bytes: number;
  reduction_pct: number | null;
  ts: string | null;
  simulated: boolean;
}

export interface ConnectivityTicket {
  id: number;
  asset_id: string;
  kind: string;
  reason: string;
  status: string;
  created_at: string | null;
}

export interface NetworkResponse {
  nodes: NetworkNode[];
  bytes: ByteCounters;
  lanes?: Record<TrafficLane, NetworkLaneCounter>;
  connectivity_tickets?: ConnectivityTicket[];
  configured_nodes: string[];
}

// -- REST: simulator control (demo mode only, TR-SEC-04..05) ---------------

export interface SimClock {
  now: string;
  speed_hours_per_second: number;
  playing: boolean;
  day: number;
  of_days: number;
  progress_pct: number;
  /** Echoed back by `POST /api/sim/clock` only. */
  action?: string;
}

export interface SimScenarioState {
  active: boolean;
  name: string | null;
  covers: string[];
  started_at: string | null;
}

export interface SimLinkState {
  state: LinkState;
  simulated: boolean;
}

/** `GET /api/sim/state`. */
export interface SimState {
  clock: SimClock;
  scenario: SimScenarioState;
  links: Record<string, SimLinkState>;
  raw_bytes: number;
  raw_samples: number;
  messages_sent: number;
  repairs: unknown[];
  last_tick: number;
  config: {
    seed: number;
    days: number;
    interval_minutes: number;
    power_factor: number;
    /** The edge's baseline training period; faults should start after it. */
    training_days?: number;
  };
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

/** `POST /api/sim/scenario` — the simulator echoes what it switched to. */
export interface SimScenarioResponse {
  started: string;
  covers: string[];
  clock: SimClock;
}

export interface SimLinkRequest {
  node_id: string;
  state: LinkState;
}

export interface SimRepairRequest {
  asset_id: string;
}

/** `POST /api/sim/repair`. */
export interface SimRepairResponse {
  asset_id: string;
  repair_ts: string;
  faults_removed: unknown[];
}

// -- REST: trials (Phase 6) ------------------------------------------------

/** The verdict stored on a trial; the same shape as `Verdict`. */
export type TrialVerdict = Verdict;

export interface Trial {
  trial_id: number;
  issue_id: number;
  disposition: Disposition;
  review_flag: boolean;
  cached: boolean;
  mock: boolean;
  model: string;
  prompt_version: string;
  tokens_in: number;
  tokens_out: number;
  started_at: string;
  finished_at: string | null;
  packet: unknown;
  prosecutor: unknown;
  defence: unknown;
  witness: unknown;
  verdict: TrialVerdict | null;
  timings: unknown;
  error: string | null;
}

// -- errors ----------------------------------------------------------------

/** Every error body the API emits: `{"error": {"code", "message", "details"}}`. */
export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    details?: unknown;
  };
}
