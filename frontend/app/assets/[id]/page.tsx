"use client";

/**
 * Asset screen (FR-UI-02, FR-SG-08, TDD §8).
 *
 * Layout: the asset name with its status, then two columns — this asset's issues
 * and work orders on the left, its sensor channels with trust and reasons on the
 * right. Below them sit the FR-UI-02 panels: actual vs expected power with the
 * k·sigma band and shaded startup hours, the dose meter, the SPD life bar and the
 * surge history.
 *
 * Live updates come from `/ws/stream` and are merged over the fetched data:
 * `reading_summary` appends to the chart, `dose_update` moves the meter,
 * `sensor_status` overrides a sensor row. That is what makes a scenario started
 * on `/demo` visible here within two seconds without a reload (NFR-PERF-02).
 *
 * Every absence is stated in words. A missing sigma, a missing SPD mapping or a
 * still-training baseline is never rendered as a zero (rule 3, rule 9).
 */

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowLeft } from "lucide-react";

import ActualVsExpectedChart from "@/components/ActualVsExpectedChart";
import DoseMeter from "@/components/DoseMeter";
import InspectionForm from "@/components/inspection/InspectionForm";
import InspectionHistory from "@/components/inspection/InspectionHistory";
import TrialResult from "@/components/TrialResult";
import VerdictReview from "@/components/VerdictReview";
import SensorHealthList from "@/components/SensorHealthList";
import AppShell from "@/components/AppShell";
import { Stagger, StaggerItem } from "@/components/motion";
import SpdLifeBar from "@/components/SpdLifeBar";
import StatusBadge, {
  IssueStatusBadge,
  SpdStatusBadge,
  type Theme,
} from "@/components/StatusBadge";
import SurgeHistory from "@/components/SurgeHistory";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  ApiError,
  getAsset,
  getAssets,
  getAssetTimeline,
  getIssue,
  getIssues,
  getSurgeHistory,
  getMaintenance,
  getTrial,
  postTrial,
} from "@/lib/api";
import { t, tKey } from "@/lib/i18n";
import type {
  AssetDetail,
  AssetsResponse,
  IssueDetail,
  IssueSummary,
  SurgeClass,
  SurgeHistoryEvent,
  TimelineReading,
  TimelineResponse,
  Trial,
  WorkOrderBrief,
  MaintenanceRecord,
} from "@/lib/types";
import { useLiveEvents } from "@/lib/useLiveEvents";

const LIGHT: Theme = "light";

/** Readings asked for from the timeline. The API caps this at 2000. */
const TIMELINE_LIMIT = 240;
/** Rows in the surge table. The API caps this at 500. */
const SURGE_LIMIT = 50;
/** While another run of a trial is in progress: how often to look, and for how long. */
const WAIT_POLL_MS = 4_000;
const WAIT_FOR_RUNNING_MS = 5 * 60_000;

function describeError(error: unknown): string {
  if (error instanceof ApiError) return error.message || `HTTP ${error.status} (${error.code})`;
  if (error instanceof TypeError) return t("error.offline");
  if (error instanceof Error && error.message) return error.message;
  return t("error.generic");
}

function fmtDays(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return t("common.dash");
  return value >= 10 ? value.toFixed(0) : value.toFixed(1);
}

function timeLeftText(issue: IssueSummary): string {
  const { low, high } = issue.time_left_days;
  if (low === null && high === null) return t("ranked.timeLeft.unknown");
  if (low !== null && high !== null) {
    return t("ranked.timeLeft.range", { low: fmtDays(low), high: fmtDays(high) });
  }
  const single = low ?? high;
  return single === null ? t("ranked.timeLeft.unknown") : t("ranked.timeLeft.days", { days: fmtDays(single) });
}

/** `12 Jan 2026` in UTC — the simulator's clock is UTC (TR-DAT-06). */
function fmtDate(value: string | null): string {
  if (value === null) return t("common.dash");
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return t("common.dash");
  return parsed.toISOString().slice(0, 10);
}

function workOrderTone(state: string): "ok" | "warning" | "critical" | "info" | "neutral" {
  if (state === "FIXED" || state === "CLOSED") return "ok";
  if (state === "IN_PROGRESS") return "info";
  if (state === "REJECTED") return "neutral";
  return "warning"; // OPEN
}

export default function AssetPage() {
  const params = useParams<{ id: string }>();
  const assetId = decodeURIComponent(params.id);

  const live = useLiveEvents(["stream", "issues", "network"]);

  const [asset, setAsset] = useState<AssetDetail | null>(null);
  const [allAssets, setAllAssets] = useState<AssetsResponse | null>(null);
  const [timeline, setTimeline] = useState<TimelineResponse | null>(null);
  const [inspections, setInspections] = useState<MaintenanceRecord[]>([]);
  const [surges, setSurges] = useState<{ events: SurgeHistoryEvent[]; counts: Record<SurgeClass, number> } | null>(null);
  const [ownIssues, setOwnIssues] = useState<IssueSummary[]>([]);
  const [workOrders, setWorkOrders] = useState<WorkOrderBrief[]>([]);
  const [sigma, setSigma] = useState<number | null>(null);
  const [kSigma, setKSigma] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [loading, setLoading] = useState(true);
  /** Bumped after a trial so the issue, verdict and work orders reload. */
  const [reloadKey, setReloadKey] = useState(0);
  const [trials, setTrials] = useState<Record<number, Trial>>({});
  // Issues whose trial was already running when we asked: when we started waiting.
  const [waitingFor, setWaitingFor] = useState<Record<number, number>>({});
  const [trialLoading, setTrialLoading] = useState<Record<number, boolean>>({});
  const [trialErrors, setTrialErrors] = useState<Record<number, string>>({});

  const load = useCallback(
    async (signal: AbortSignal) => {
      try {
        const [assetResponse, assetsResponse, timelineResponse, surgeResponse, issuesResponse] =
          await Promise.all([
            getAsset(assetId, signal),
            getAssets(signal),
            getAssetTimeline(assetId, TIMELINE_LIMIT, signal),
            getSurgeHistory(assetId, SURGE_LIMIT, signal),
            getIssues(signal),
          ]);
        setAsset(assetResponse);
        setAllAssets(assetsResponse);
        setTimeline(timelineResponse);
        setSurges(surgeResponse);
        // Inspection history is supplementary: a failure leaves it empty
        // rather than failing the whole page.
        getMaintenance(assetId, signal)
          .then((response) => setInspections(response.records))
          .catch(() => undefined);
        setNotFound(false);
        setError(null);

        // Deduplicate by kind so an asset page never shows two AI trial cards
        // for the same fault kind (keep the newest / highest-id open issue).
        const byKind = new Map<string, IssueSummary>();
        for (const issue of issuesResponse.issues) {
          if (
            issue.asset_id !== assetId ||
            issue.status === "RESOLVED" ||
            issue.status === "REJECTED"
          ) {
            continue;
          }
          const prev = byKind.get(issue.kind);
          if (!prev || issue.id > prev.id) byKind.set(issue.kind, issue);
        }
        const mine = [...byKind.values()];
        setOwnIssues(mine);

        const details = await Promise.all(
          mine.map((issue) =>
            getIssue(issue.id, signal).catch(() => null as IssueDetail | null),
          ),
        );
        const usable = details.filter((detail): detail is IssueDetail => detail !== null);

        setWorkOrders(usable.flatMap((detail) => detail.work_orders ?? []));

        // Reset per-issue trial state so a stale (older) result can never be
        // shown as the current result for this asset.
        setTrials({});
        setTrialErrors({});
        setTrialLoading({});

        // Load only the newest trial for each issue. If it fails or has a null
        // verdict, do not fall back to an older successful trial.
        const latestTrials = await Promise.all(
          usable.map(async (detail) => {
            const ids = detail.trials ?? [];
            if (ids.length === 0) return null;
            const latestId = Math.max(...ids);
            try {
              const trial = await getTrial(latestId, signal);
              return { id: detail.id, trial, error: null as string | null };
            } catch (caught) {
              if (signal.aborted) return null;
              return { id: detail.id, trial: null, error: describeError(caught) };
            }
          }),
        );
        if (signal.aborted) return;
        const nextTrials: Record<number, Trial> = {};
        const nextErrors: Record<number, string> = {};
        for (const entry of latestTrials) {
          if (!entry) continue;
          if (entry.trial) nextTrials[entry.id] = entry.trial;
          else if (entry.error) nextErrors[entry.id] = entry.error;
        }
        setTrials(nextTrials);
        setTrialErrors(nextErrors);

        // D-005: sigma only appears in issue evidence; no issue means no band.
        const withSigma = usable.find(
          (detail) => typeof detail.evidence?.residual_stats?.sigma === "number",
        );
        setSigma(withSigma ? (withSigma.evidence.residual_stats.sigma as number) : null);
        setKSigma(
          withSigma && typeof withSigma.evidence.residual_stats.k_sigma === "number"
            ? withSigma.evidence.residual_stats.k_sigma
            : null,
        );
      } catch (caught) {
        if (signal.aborted) return;
        if (caught instanceof ApiError && caught.status === 404) {
          setNotFound(true);
        } else {
          setError(describeError(caught));
        }
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    },
    [assetId],
  );

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load, reloadKey]);

  // Fetched issues plus any live frame for this asset, deduplicated by kind and ranked.
  const issues = useMemo(() => {
    const merged = new Map<number, IssueSummary>();
    for (const issue of ownIssues) merged.set(issue.id, issue);
    for (const [id, issue] of Object.entries(live.store.issues)) {
      if (issue.asset_id !== assetId) continue;
      if (issue.status === "RESOLVED" || issue.status === "REJECTED") {
        merged.delete(Number(id));
      } else {
        merged.set(Number(id), issue);
      }
    }
    const latestByKind = new Map<string, IssueSummary>();
    for (const issue of merged.values()) {
      const prev = latestByKind.get(issue.kind);
      if (!prev || issue.id > prev.id) latestByKind.set(issue.kind, issue);
    }
    return [...latestByKind.values()].sort((a, b) => {
      if (b.score !== a.score) return b.score - a.score;
      return b.failure_risk - a.failure_risk;
    });
  }, [ownIssues, live.store.issues, assetId]);

  // Fetched readings plus the live tail for this asset, oldest first.
  const readings: TimelineReading[] = useMemo(() => {
    const stored = timeline?.readings ?? [];
    const liveTail = live.store.readingHistory[assetId] ?? [];
    if (liveTail.length === 0) return stored;

    const byTs = new Map<string, TimelineReading>();
    for (const reading of stored) byTs.set(reading.ts, reading);
    for (const summary of liveTail) {
      byTs.set(summary.ts, {
        ts: summary.ts,
        power_kw: summary.power,
        expected_kw: summary.expected,
        residual_kw: summary.residual,
        // The wire carries per-channel trust; the row shows the worst of them.
        trust: (Object.values(summary.trust).sort((a, b) =>
          a === "UNTRUSTED" ? -1 : b === "UNTRUSTED" ? 1 : a === "SUSPECT" ? -1 : 1,
        )[0] ?? "TRUSTED") as TimelineReading["trust"],
        startup_flag: summary.startup_flag,
      });
    }
    return [...byTs.values()].sort(
      (a, b) => new Date(a.ts).getTime() - new Date(b.ts).getTime(),
    );
  }, [timeline, live.store.readingHistory, assetId]);

  // Live dose beats the stored value (FR-SG-04).
  const dose = live.store.dose[assetId]?.dose ?? asset?.dose ?? 0;
  const liveSensors = live.store.sensors;

  // Live surge frames merged over the fetched table, newest first.
  const surgeRows = useMemo(() => {
    const stored = surges?.events ?? [];
    const liveForAsset = live.store.surges.filter((surge) => surge.asset_id === assetId);
    if (liveForAsset.length === 0) return stored;

    const byKey = new Map<string, SurgeHistoryEvent>();
    for (const event of stored) byKey.set(`${event.ts}-${event.asset_id}`, event);
    for (const event of liveForAsset) {
      byKey.set(`${event.ts}-${event.asset_id}`, {
        ts: event.ts,
        asset_id: event.asset_id,
        surge_class: event.surge_class,
        peak_v: event.peak_v,
        rise_us: event.rise_us,
        duration_us: event.duration_us,
        dose_increment: event.dose_increment,
      });
    }
    return [...byKey.values()].sort(
      (a, b) => new Date(b.ts).getTime() - new Date(a.ts).getTime(),
    );
  }, [surges, live.store.surges, assetId]);

  const surgeCounts = useMemo(() => {
    const counts: Record<SurgeClass, number> = { LIGHTNING_SURGE: 0, MOTOR_STARTUP: 0, UNKNOWN: 0 };
    for (const event of surgeRows) counts[event.surge_class] = (counts[event.surge_class] ?? 0) + 1;
    return counts;
  }, [surgeRows]);

  const runTrialForIssue = useCallback(async (issueId: number) => {
    setTrialLoading((prev) => ({ ...prev, [issueId]: true }));
    setTrialErrors((prev) => {
      const next = { ...prev };
      delete next[issueId];
      return next;
    });
    try {
      const started = await postTrial(issueId);
      const result = await getTrial(started.trial_id);
      setTrials((prev) => ({ ...prev, [issueId]: result }));
      // The trial moves the issue on (status, verdict, work order): reload it.
      setReloadKey((key) => key + 1);
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === "trial_in_progress") {
        // Someone (or an earlier click) already started this trial: not an
        // error. Keep showing "running" and pick the result up when it lands.
        setWaitingFor((prev) => ({ ...prev, [issueId]: Date.now() }));
        return;
      }
      setTrialErrors((prev) => ({ ...prev, [issueId]: describeError(caught) }));
      setTrialLoading((prev) => ({ ...prev, [issueId]: false }));
      return;
    }
    setTrialLoading((prev) => ({ ...prev, [issueId]: false }));
  }, []);

  // A trial started elsewhere finishes: the live VerdictReady frame says so.
  const lastVerdict = live.store.lastVerdict;
  useEffect(() => {
    if (!lastVerdict || !(lastVerdict.issue_id in waitingFor)) return;
    const issueId = lastVerdict.issue_id;
    setWaitingFor((prev) => {
      const next = { ...prev };
      delete next[issueId];
      return next;
    });
    setTrialLoading((prev) => ({ ...prev, [issueId]: false }));
    setReloadKey((key) => key + 1);
  }, [lastVerdict, waitingFor]);

  // Fallback when the live feed is down: reload now and then, and stop waiting
  // once the page holds a trial newer than the click (or after a few minutes).
  useEffect(() => {
    const ids = Object.keys(waitingFor).map(Number);
    if (ids.length === 0) return;
    const timer = window.setInterval(() => {
      const now = Date.now();
      setWaitingFor((prev) => {
        const next = { ...prev };
        for (const id of ids) {
          const since = prev[id];
          const trial = trials[id];
          const finished = trial && Date.parse(trial.started_at) >= since - 5_000;
          if (finished || now - since > WAIT_FOR_RUNNING_MS) {
            delete next[id];
            setTrialLoading((loading) => ({ ...loading, [id]: false }));
          }
        }
        return next;
      });
      setReloadKey((key) => key + 1);
    }, WAIT_POLL_MS);
    return () => window.clearInterval(timer);
  }, [waitingFor, trials]);

  return (
    <AppShell
      assets={(allAssets?.assets ?? []).map((entry) => entry.id)}
      channels={{
        stream: live.stream.status,
        issues: live.issues.status,
        network: live.network.status,
      }}
    >
        <Link
          href="/dashboard"
          className="inline-flex w-fit items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-white"
        >
          <ArrowLeft aria-hidden="true" className="h-4 w-4" strokeWidth={1.75} />
          {t("asset.back")}
        </Link>

        {notFound ? (
          <p role="alert" className="mt-6 rounded-xl border border-rose-400/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
            {t("asset.notFound", { asset: assetId })}
          </p>
        ) : loading && asset === null ? (
          <p className="mt-6 text-sm text-muted-foreground">{t("common.loading")}</p>
        ) : (
          <Stagger>
            <StaggerItem>
            <header className="mt-5">
              <div className="flex flex-wrap items-center gap-3">
                <h1 className="font-mono text-[32px] font-semibold tracking-tight text-white">
                  {assetId}
                </h1>
                {asset ? <SpdStatusBadge status={asset.spd_status} theme={LIGHT} /> : null}
                {asset?.type ? (
                  <span className="rounded-md border border-border bg-white/[0.03] px-2 py-0.5 text-sm capitalize text-slate-300">
                    {asset.type}
                  </span>
                ) : null}
              </div>
              <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm text-muted-foreground">
                {asset?.rated_kw != null ? (
                  <span>{t("asset.rated", { kw: asset.rated_kw })}</span>
                ) : null}
                {asset?.criticality != null ? (
                  <span>{t("asset.criticality", { value: asset.criticality.toFixed(2) })}</span>
                ) : null}
                {asset?.age_years != null ? (
                  <span>{t("asset.age", { years: asset.age_years })}</span>
                ) : null}
              </div>
              <p className="mt-1.5 text-xs text-slate-500">{t("app.simulatedNotice")}</p>
            </header>
            </StaggerItem>

            {error !== null ? (
              <p
                role="alert"
                className="mt-6 rounded-xl border border-rose-400/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
              >
                {error}
              </p>
            ) : null}

            {/* Two columns: issues and work orders left, sensor channels right. */}
            <StaggerItem delay={60} className="mt-8 grid gap-4 lg:grid-cols-2">
              <div className="space-y-4">
                <Card>
                  <CardHeader>
                    <CardTitle>{t("asset.issues.title")}</CardTitle>
                  </CardHeader>
                  <CardContent>
                    {issues.length === 0 ? (
                      <p className="text-sm text-muted-foreground">{t("asset.issues.empty")}</p>
                    ) : (
                      <ul className="divide-y divide-border/60">
                        {issues.map((issue) => (
                          <li key={issue.id} className="py-3.5 first:pt-0 last:pb-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-medium text-foreground">
                                {tKey(`kind.${issue.kind}`)}
                              </span>
                              <IssueStatusBadge status={issue.status} theme={LIGHT} />
                              {issue.review_flag && issue.status !== "HUMAN_REVIEW" ? (
                                <StatusBadge
                                  tone="warning"
                                  label={t("issue.reviewFlag")}
                                  theme={LIGHT}
                                />
                              ) : null}
                              <span className="ml-auto font-mono text-xs tabular-nums text-muted-foreground">
                                {t("table.score", { score: issue.score.toFixed(2) })}
                              </span>
                            </div>
                            <p className="mt-1 text-xs text-muted-foreground">
                              {t("ranked.timeLeft")}: {timeLeftText(issue)}
                            </p>
                            <p className="mt-0.5 text-xs text-muted-foreground">
                              {t("ranked.recommendedAction")}:{" "}
                              {issue.recommended_action ??
                                (issue.trial_id
                                  ? t("ranked.recommendedAction.none")
                                  : t("ranked.recommendedAction.pending"))}
                            </p>

                            <TrialResult
                              trial={trials[issue.id]}
                              loading={trialLoading[issue.id] === true || live.store.trialsRunning[issue.id] === true}
                              error={trialErrors[issue.id]}
                              onRun={() => void runTrialForIssue(issue.id)}
                              theme={LIGHT}
                            />
                            {trials[issue.id]?.verdict ? (
                              <div className="mt-3">
                                <VerdictReview
                                  issueId={issue.id}
                                  currentCause={trials[issue.id]!.verdict!.cause}
                                  onSaved={() => setReloadKey((key) => key + 1)}
                                />
                              </div>
                            ) : null}
                          </li>
                        ))}
                      </ul>
                    )}
                  </CardContent>
                </Card>

                <Card>
                  <CardHeader>
                    <CardTitle>{t("asset.workOrders.title")}</CardTitle>
                  </CardHeader>
                  <CardContent>
                    {workOrders.length === 0 ? (
                      <p className="text-sm text-muted-foreground">
                        {t("asset.workOrders.empty")}
                      </p>
                    ) : (
                      <ul className="divide-y divide-border/60">
                        {workOrders.map((order) => (
                          <li key={order.id} className="py-3.5 first:pt-0 last:pb-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-medium text-foreground">
                                {t("workOrder.number", { id: order.id })}
                              </span>
                              <StatusBadge
                                tone={workOrderTone(order.state)}
                                label={tKey(`workOrder.state.${order.state}`)}
                                theme={LIGHT}
                              />
                            </div>
                            <p className="mt-1 text-xs text-muted-foreground">
                              {fmtDate(order.created_at)}
                              {order.fixed_at ? ` → ${fmtDate(order.fixed_at)}` : ""}
                            </p>
                          </li>
                        ))}
                      </ul>
                    )}
                  </CardContent>
                </Card>

                {/* SurgeDose sits beside the sensors, above the fold: during a
                    storm demo it is the first thing that moves. */}
                <DoseMeter
                  assetId={assetId}
                  dose={dose}
                  unit={t("dose.unit")}
                  max={Math.max(dose * 1.5, 40)}
                  theme={LIGHT}
                />

                {asset?.spd_id &&
                asset.spd_consumed_pct !== null &&
                asset.spd_consumed_pct !== undefined ? (
                  <SpdLifeBar
                    spdId={asset.spd_id}
                    consumedPct={asset.spd_consumed_pct}
                    warningPct={asset.spd_warning_pct}
                    criticalPct={asset.spd_critical_pct}
                    theme={LIGHT}
                  />
                ) : (
                  <Card>
                    <CardHeader>
                      <CardTitle>
                        {t("spd.remainingLife", { spdId: asset?.spd_id ?? "SPD" })}
                      </CardTitle>
                    </CardHeader>
                    <CardContent>
                      <p className="text-sm text-muted-foreground">
                        {asset?.spd_id ? t("spd.consumedUnknown") : t("spd.notConfigured")}
                      </p>
                    </CardContent>
                  </Card>
                )}
              </div>

              <SensorHealthList
                assetId={assetId}
                sensors={asset?.sensors ?? []}
                reading={live.store.readings[assetId] ?? null}
                live={liveSensors}
                theme={LIGHT}
                title={t("asset.sensors.channels")}
              />
            </StaggerItem>

            {/* FR-UI-02 panels. */}
            <StaggerItem delay={120} className="mt-4 space-y-4">
              <ActualVsExpectedChart
                readings={readings}
                sigma={sigma}
                kSigma={kSigma}
                theme={LIGHT}
              />

              <SurgeHistory events={surgeRows} counts={surgeCounts} theme={LIGHT} />

              <InspectionHistory records={inspections} onChanged={() => setReloadKey((key) => key + 1)}>
                <div className="border-t border-border pt-4">
                  <p className="mb-3 text-sm font-medium text-white">{t("phone.logStandalone")}</p>
                  <InspectionForm
                    assetIds={[assetId]}
                    defaultAsset={assetId}
                    onSaved={() => setReloadKey((key) => key + 1)}
                  />
                </div>
              </InspectionHistory>
            </StaggerItem>
          </Stagger>
        )}
    </AppShell>
  );
}
