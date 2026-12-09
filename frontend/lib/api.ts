/**
 * Typed REST client (EIR-04, TR-INT-06).
 *
 * One function per endpoint of TDD §7.1. Every call throws `ApiError`, which
 * carries the backend's `{error: {code, message}}` object when the response has
 * one — errors are never swallowed into an empty value, so a page can tell
 * "nothing to show" from "the call failed" (feature-honesty rule).
 *
 * Every response shape here was verified against a running core API; see
 * `lib/types.ts` and docs/DECISIONS.md.
 */

import type {
  ApiErrorBody,
  AssetDetail,
  AssetsResponse,
  IssueDetail,
  IssuesResponse,
  LedgerResponse,
  MaintenanceCreate,
  MaintenanceList,
  MaintenanceRecord,
  NetworkResponse,
  SimClock,
  SimClockRequest,
  SimLinkRequest,
  SimRepairRequest,
  SimRepairResponse,
  SimScenarioRequest,
  SimScenarioResponse,
  SimState,
  StormForecast,
  StormRecommendationsResponse,
  StormTriageResponse,
  StrikeMap,
  SurgeHistoryResponse,
  TimelineResponse,
  Trial,
  TrialStartResult,
  WorkOrder,
  WorkOrderDelivery,
  WorkOrderList,
  WorkOrderState,
} from "./types";

import { apiUrl, isTunnel } from "./endpoints";

/** The configured API URL, for display. Requests use `apiUrl()`, which also
 * works when the page is opened from another device (see endpoints.ts). */
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** An HTTP failure carrying the backend error object when it supplied one. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, signal } = options;
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  // Dev tunnels put a "you are about to visit" page in front of browser
  // requests; this header skips it for API calls.
  if (isTunnel()) headers["X-Tunnel-Skip-AntiPhishing-Page"] = "true";
  const response = await fetch(`${apiUrl()}${path}`, {
    method,
    signal,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  const text = await response.text();
  const parsed: unknown = text ? safeJson(text) : null;

  if (!response.ok) {
    const errorBody = parsed as Partial<ApiErrorBody> | null;
    const code = errorBody?.error?.code ?? `http_${response.status}`;
    const message = errorBody?.error?.message ?? (text || response.statusText);
    throw new ApiError(response.status, code, message);
  }

  return parsed as T;
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    // A non-JSON body on a 2xx is a contract violation; surface it as an error
    // rather than pretending the payload was null.
    throw new ApiError(200, "invalid_json", "response body was not valid JSON");
  }
}

// -- assets ---------------------------------------------------------------

/** TDD 7.1: every configured asset with its status. */
export function getAssets(signal?: AbortSignal): Promise<AssetsResponse> {
  return request<AssetsResponse>("/api/assets", { signal });
}

/** FR-UI-02: one asset with its sensor health and SPD thresholds (D-003). */
export function getAsset(assetId: string, signal?: AbortSignal): Promise<AssetDetail> {
  return request<AssetDetail>(`/api/assets/${encodeURIComponent(assetId)}`, { signal });
}

/** TDD 7.1: actual vs expected, surges and dose history. */
export function getAssetTimeline(
  assetId: string,
  limit?: number,
  signal?: AbortSignal,
): Promise<TimelineResponse> {
  const query = new URLSearchParams();
  if (limit !== undefined) query.set("limit", String(limit));
  const suffix = query.toString() === "" ? "" : `?${query.toString()}`;
  return request<TimelineResponse>(
    `/api/assets/${encodeURIComponent(assetId)}/timeline${suffix}`,
    { signal },
  );
}

// -- issues and trials ----------------------------------------------------

/** FR-RK-05: the ranked list, best score first. */
export function getIssues(signal?: AbortSignal): Promise<IssuesResponse> {
  return request<IssuesResponse>("/api/issues", { signal });
}

/** FR-RK-06: one issue with its evidence, including the residual sigma. */
export function getIssue(issueId: number, signal?: AbortSignal): Promise<IssueDetail> {
  return request<IssueDetail>(`/api/issues/${issueId}`, { signal });
}

/**
 * FR-WO-05: approve, reject or override a verdict with a reason.
 *
 * The backend's `OverrideRequest` takes lowercase actions, so the uppercase
 * vocabulary of the rules is mapped here rather than in the caller.
 */
export function postIssueOverride(
  issueId: number,
  body: { action: "APPROVE" | "REJECT" | "OVERRIDE"; reason: string; new_cause?: string },
): Promise<unknown> {
  const action = body.action.toLowerCase() as "approve" | "reject" | "override";
  return request<unknown>(`/api/issues/${issueId}/override`, {
    method: "POST",
    body: { action, reason: body.reason, new_cause: body.new_cause },
  });
}

/** TDD 7.1: trial arguments and verdict. */
export function getTrial(trialId: number, signal?: AbortSignal): Promise<Trial> {
  return request<Trial>(`/api/trials/${trialId}`, { signal });
}

/**
 * TDD 7.1 / FR-TR-14: run (or re-run) SIDANG MESIN for an issue.
 *
 * Waits for the four agents and the deterministic decision, so it can take
 * several seconds. 409 when `TRIAL_ENABLED` is off or a trial is already
 * running, 503 when no LLM provider is configured; both surface as `ApiError`.
 */
export function postTrial(issueId: number): Promise<TrialStartResult> {
  return request<TrialStartResult>(`/api/issues/${issueId}/trial`, { method: "POST" });
}

// -- work orders ----------------------------------------------------------

/** TDD 7.1: create a work order for an issue. */
export function createWorkOrder(
  issueId: number,
  summary?: { en?: string; ms?: string },
): Promise<WorkOrder> {
  return request<WorkOrder>("/api/work-orders", {
    method: "POST",
    body: { issue_id: issueId, summary_en: summary?.en, summary_ms: summary?.ms },
  });
}

/** TDD 7.1: read one work order. */
export function getWorkOrder(workOrderId: number, signal?: AbortSignal): Promise<WorkOrder> {
  return request<WorkOrder>(`/api/work-orders/${workOrderId}`, { signal });
}

/** TDD 7.1: change state, including FIXED. */
export function patchWorkOrder(
  workOrderId: number,
  state: WorkOrderState,
  note?: string,
): Promise<WorkOrder> {
  return request<WorkOrder>(`/api/work-orders/${workOrderId}`, {
    method: "PATCH",
    body: { state, note },
  });
}

/** TDD 7.1 / FR-WO-07: technician finding (feeds the learning loop). */
export function postWorkOrderFeedback(
  workOrderId: number,
  body: { confirmed_cause: string; notes: string; false_alarm: boolean },
): Promise<unknown> {
  return request<unknown>(`/api/work-orders/${workOrderId}/feedback`, { method: "POST", body });
}

// -- storm (FR-SG-09, FR-STM-01..02) --------------------------------------

export function getStormTriage(signal?: AbortSignal): Promise<StormTriageResponse> {
  return request<StormTriageResponse>("/api/storm/triage", { signal });
}

export function getStormRecommendations(
  signal?: AbortSignal,
): Promise<StormRecommendationsResponse> {
  return request<StormRecommendationsResponse>("/api/storm/recommendations", { signal });
}

/**
 * FR-SG-07 / FR-SG-08: recent surge events, newest first, plus counts per class.
 *
 * `limit` is clamped by the backend to 1..500; the UI default of 50 is the same
 * value the API applies when nothing is passed.
 */
export function getSurgeHistory(
  assetId?: string,
  limit?: number,
  signal?: AbortSignal,
): Promise<SurgeHistoryResponse> {
  const query = new URLSearchParams();
  if (assetId !== undefined && assetId !== "") query.set("asset_id", assetId);
  if (limit !== undefined) query.set("limit", String(limit));
  const suffix = query.toString() === "" ? "" : `?${query.toString()}`;
  return request<SurgeHistoryResponse>(`/api/storm/surges${suffix}`, { signal });
}

// -- technician inspections ---------------------------------------------------

/** Save one inspection; the API compares it with the asset's earlier records. */
export function postMaintenance(
  assetId: string,
  body: MaintenanceCreate,
): Promise<MaintenanceRecord> {
  return request<MaintenanceRecord>(`/api/assets/${encodeURIComponent(assetId)}/maintenance`, {
    method: "POST",
    body,
  });
}

/** One asset's inspection history, newest first. */
/** Fields to correct on a saved inspection; a measurement sent as null is cleared. */
export type MaintenanceUpdate = Partial<
  Pick<MaintenanceRecord, "technician" | "condition" | "action_taken" | "notes" | "vibration_mm_s" | "temp_c" | "current_a">
>;

export function patchMaintenance(recordId: number, body: MaintenanceUpdate): Promise<MaintenanceRecord> {
  return request<MaintenanceRecord>(`/api/maintenance/${recordId}`, { method: "PATCH", body });
}

export function deleteMaintenance(recordId: number): Promise<{ id: number; deleted: true }> {
  return request<{ id: number; deleted: true }>(`/api/maintenance/${recordId}`, { method: "DELETE" });
}

export function getMaintenance(
  assetId: string,
  signal?: AbortSignal,
  limit = 50,
): Promise<MaintenanceList> {
  return request<MaintenanceList>(
    `/api/assets/${encodeURIComponent(assetId)}/maintenance?limit=${limit}`,
    { signal },
  );
}

// -- phone ------------------------------------------------------------------

/** Work orders still to be worked on, newest first. */
export function getWorkOrders(signal?: AbortSignal, active = true): Promise<WorkOrderList> {
  return request<WorkOrderList>(`/api/work-orders?active=${active}`, { signal });
}

/** FR-NET-07: the phone confirms receipt; the first call stamps `sent_at`. */
export function postWorkOrderDelivered(workOrderId: number): Promise<WorkOrderDelivery> {
  return request<WorkOrderDelivery>(`/api/work-orders/${workOrderId}/delivered`, {
    method: "POST",
  });
}

/** FR-STM-03: recent strikes placed around the building. */
export function getStrikeMap(signal?: AbortSignal): Promise<StrikeMap> {
  return request<StrikeMap>("/api/storm/strikes", { signal });
}

// -- ledger ---------------------------------------------------------------

/** FR-SUS-01..03: estimated benefits, every figure labelled and sourced. */
export function getLedger(signal?: AbortSignal): Promise<LedgerResponse> {
  return request<LedgerResponse>("/api/ledger", { signal });
}

// -- network --------------------------------------------------------------

/** TDD 7.1: per-node link health and data counters. */
export function getLinkStatus(signal?: AbortSignal): Promise<NetworkResponse> {
  return request<NetworkResponse>("/api/link-status", { signal });
}

// -- simulator control (demo mode only, TR-SEC-04..05) --------------------

export function getSimState(signal?: AbortSignal): Promise<SimState> {
  return request<SimState>("/api/sim/state", { signal });
}

export function getSimForecast(signal?: AbortSignal): Promise<StormForecast> {
  return request<StormForecast>("/api/sim/forecast", { signal });
}

export function postSimScenario(body: SimScenarioRequest): Promise<SimScenarioResponse> {
  return request<SimScenarioResponse>("/api/sim/scenario", { method: "POST", body });
}

export function postSimClock(body: SimClockRequest): Promise<SimClock> {
  return request<SimClock>("/api/sim/clock", { method: "POST", body });
}

export function postSimLink(body: SimLinkRequest): Promise<SimLinkRequest> {
  return request<SimLinkRequest>("/api/sim/link", { method: "POST", body });
}

export function postSimRepair(body: SimRepairRequest): Promise<SimRepairResponse> {
  return request<SimRepairResponse>("/api/sim/repair", { method: "POST", body });
}

/** `POST /api/demo/technician-seed` (DEMO_MODE): labelled demo jobs for the phone. */
export interface DemoSeedResult {
  work_orders_created: number[];
  inspections_created: number;
  already_seeded: string[];
  demo: true;
}

export function postDemoTechnicianSeed(): Promise<DemoSeedResult> {
  return request<DemoSeedResult>("/api/demo/technician-seed", { method: "POST" });
}

export function postSimReset(): Promise<SimState> {
  return request<SimState>("/api/sim/reset", { method: "POST" });
}
