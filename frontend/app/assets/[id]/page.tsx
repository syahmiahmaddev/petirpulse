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
} from "@/lib/types";
import { useLiveEvents } from "@/lib/useLiveEvents";

const LIGHT: Theme = "light";

/** Readings asked for from the timeline. The API caps this at 2000. */
const TIMELINE_LIMIT = 240;
/** Rows in the surge table. The API caps this at 500. */
const SURGE_LIMIT = 50;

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
  const [surges, setSurges] = useState<{ events: SurgeHistoryEvent[]; counts: Record<SurgeClass, number> } | null>(null);
  const [ownIssues, setOwnIssues] = useState<IssueSummary[]>([]);
  const [workOrders, setWorkOrders] = useState<WorkOrderBrief[]>([]);
  const [sigma, setSigma] = useState<number | null>(null);
  const [kSigma, setKSigma] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [loading, setLoading] = useState(true);
  const [trials, setTrials] = useState<Record<number, Trial>>({});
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
        setNotFound(false);
        setError(null);

        // This asset's open issues, ranked. The detail of each carries the work
        // orders and the edge's training sigma (D-005), which exists nowhere else.
        const mine = issuesResponse.issues.filter(
          (issue) =>
            issue.asset_id === assetId &&
            issue.status !== "RESOLVED" &&
            issue.status !== "REJECTED",
        );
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
  }, [load]);

  // Fetched issues plus any live frame for this asset, ranked.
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
    return [...merged.values()].sort((a, b) => {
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
      const result = await postTrial(issueId);
      setTrials((prev) => ({ ...prev, [issueId]: result }));
    } catch (caught) {
      setTrialErrors((prev) => ({ ...prev, [issueId]: describeError(caught) }));
    } finally {
      setTrialLoading((prev) => ({ ...prev, [issueId]: false }));
    }
  }, []);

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
                              {issue.review_flag ? (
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
                              {issue.recommended_action ?? t("ranked.recommendedAction.pending")}
                            </p>

                            <div className="mt-2 space-y-2">
                              <button
                                type="button"
                                onClick={() => void runTrialForIssue(issue.id)}
                                disabled={trialLoading[issue.id] === true}
                                className="rounded-md border border-border bg-white/[0.03] px-2.5 py-1 text-xs text-slate-200 transition-colors hover:bg-white/[0.06] disabled:cursor-not-allowed disabled:opacity-50"
                              >
                                {trialLoading[issue.id] ? t("common.loading") : "Run AI trial"}
                              </button>

                              {trialErrors[issue.id] ? (
                                <p role="alert" className="text-xs text-rose-200">
                                  {trialErrors[issue.id]}
                                </p>
                              ) : null}

                              {trials[issue.id] ? (
                                <div className="rounded-md border border-border/60 bg-white/[0.02] p-2.5 text-xs text-slate-200">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <span className="font-medium">Disposition: {trials[issue.id].disposition}</span>
                                    {trials[issue.id].cached ? (
                                      <StatusBadge tone="info" label="cached" theme={LIGHT} />
                                    ) : null}
                                    {trials[issue.id].mock ? (
                                      <StatusBadge tone="neutral" label="mock" theme={LIGHT} />
                                    ) : null}
                                    {trials[issue.id].review_flag ? (
                                      <StatusBadge tone="warning" label={t("issue.reviewFlag")} theme={LIGHT} />
                                    ) : null}
                                  </div>
                                  {trials[issue.id].verdict?.needs_human_confirmation ? (
                                    <p className="mt-2 text-amber-200">Needs human confirmation</p>
                                  ) : null}
                                  {trials[issue.id].verdict ? (
                                    <div className="mt-2 space-y-1">
                                      <p>
                                        <span className="text-muted-foreground">Verdict: </span>
                                        {trials[issue.id].verdict!.cause}
                                      </p>
                                      <p>
                                        <span className="text-muted-foreground">Confidence: </span>
                                        {Math.round(trials[issue.id].verdict!.confidence * 100)}%
                                      </p>
                                      <p>
                                        <span className="text-muted-foreground">Priority: </span>
                                        {trials[issue.id].verdict!.priority}
                                      </p>
                                      {(() => {
                                        const tld = trials[issue.id].verdict!.time_left_days as unknown;
                                        if (tld === null || tld === undefined) return null;
                                        const label = Array.isArray(tld)
                                          ? `${tld[0]}–${tld[1]} days`
                                          : `${tld} days`;
                                        return (
                                          <p>
                                            <span className="text-muted-foreground">Time left: </span>
                                            {label}
                                          </p>
                                        );
                                      })()}
                                      <p>{trials[issue.id].verdict!.reason}</p>
                                      {trials[issue.id].verdict!.actions.length > 0 ? (
                                        <ul className="list-disc pl-4">
                                          {trials[issue.id].verdict!.actions.map((action, index) => (
                                            <li key={`${issue.id}-${index}`}>{action}</li>
                                          ))}
                                        </ul>
                                      ) : null}
                                    </div>
                                  ) : (
                                    <p className="mt-2 text-muted-foreground">
                                      {trials[issue.id].error ?? "No verdict returned."}
                                    </p>
                                  )}
                                </div>
                              ) : null}
                            </div>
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
            </StaggerItem>
          </Stagger>
        )}
    </AppShell>
  );
}
