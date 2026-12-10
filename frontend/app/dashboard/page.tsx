"use client";

/**
 * Home: the ranked assets table and the summary strip (FR-UI-01, FR-RK-06,
 * FR-RK-07).
 *
 * Data comes from three real sources and nothing is invented:
 *
 * - `GET /api/assets` — the configured assets, their SPD status and their open
 *   issue / work-order counts.
 * - `GET /api/issues` — the ranked issues, with the ranking weights from config.
 * - `/ws/stream` + `/ws/issues` — merged into a client store, so a scenario
 *   started on `/demo` shows up here without a reload (NFR-PERF-02).
 *
 * Two values are deliberately *not* shown rather than guessed:
 *
 * - **Sensor trust** is per channel and exists only in `reading_summary` frames,
 *   so until the first frame arrives the cell says "Not known yet" instead of
 *   borrowing the asset-level value from REST, which is derived from the latest
 *   *stored* summary and can lag the live stream.
 * - **Untrusted sensors** is counted from those same frames, so the card shows
 *   "Waiting for live readings" rather than a zero that would read as "all
 *   sensors healthy" (rule 3, rule 9).
 *
 * The recent-work-orders panel is omitted entirely when no work order exists,
 * rather than drawn as an empty shell.
 *
 * A failed fetch is stated, never hidden: an empty table because the API is down
 * must not look like an empty table because the plant is healthy.
 */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Boxes, ClipboardList, CloudLightning, Cpu, Search, TriangleAlert, UserCheck } from "lucide-react";

import ActiveIssues from "@/components/ActiveIssues";
import RecentWorkOrders, { type RecentWorkOrderRow } from "@/components/RecentWorkOrders";
import AppShell, { PageHeader } from "@/components/AppShell";
import PhoneQr from "@/components/PhoneQr";
import { Stagger, StaggerItem } from "@/components/motion";
import StatusBadge, {
  IssueStatusBadge,
  ProvenanceTag,
  SpdStatusBadge,
  type Theme,
} from "@/components/StatusBadge";
import StatusDonut, { type DonutSegment } from "@/components/StatusDonut";
import SummaryCard, { type SummaryTone } from "@/components/SummaryCard";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ApiError, getAssets, getIssue, getIssues } from "@/lib/api";
import { t, tKey } from "@/lib/i18n";
import type {
  AssetSummary,
  AssetsResponse,
  IssueDetail,
  IssueSummary,
  IssuesResponse,
  RankingWeights,
  ReadingSummary,
  SpdStatus,
} from "@/lib/types";
import { useLiveEvents } from "@/lib/useLiveEvents";

/** The card-based badge style; the colours themselves come from the dark tokens. */
const LIGHT: Theme = "light";

/** Until the first response arrives there are no weights to explain a position. */
const NO_WEIGHTS: RankingWeights = { failure_risk: 0, tenant_impact: 0, energy_waste: 0 };

/**
 * How many issues to open for their work orders.
 *
 * There is no work-order list endpoint, so the panel is built from
 * `GET /api/issues/{id}`. Capped so the home page cannot fan out without bound.
 */
const WORK_ORDER_ISSUE_CAP = 10;

function describeError(error: unknown): string {
  if (error instanceof ApiError) return error.message || `HTTP ${error.status} (${error.code})`;
  if (error instanceof TypeError) return t("error.offline");
  if (error instanceof Error && error.message) return error.message;
  return t("error.generic");
}

/** FR-RK-05: by score, then by failure risk. Mirrors `sort_ranked` in the backend. */
function sortRanked(issues: IssueSummary[]): IssueSummary[] {
  return [...issues].sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    return b.failure_risk - a.failure_risk;
  });
}

/** Worst trust across a reading's channels; `null` when nothing is known yet. */
function worstTrust(reading: ReadingSummary | undefined): string | null {
  if (reading === undefined) return null;
  const values = Object.values(reading.trust ?? {});
  if (values.length === 0) return null;
  if (values.includes("UNTRUSTED")) return "UNTRUSTED";
  if (values.includes("SUSPECT")) return "SUSPECT";
  return "TRUSTED";
}

interface Row {
  asset: AssetSummary;
  /** Highest-scoring open issue for this asset, if any. */
  mainIssue: IssueSummary | null;
  /** Worst live per-channel trust, or `null` while no frame has arrived. */
  trust: string | null;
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

/**
 * The one-line explanation of a position (NFR-USA-01).
 *
 * Built from the score components and the configured weights, naming the largest
 * contributor and its share, so it is arithmetic the operator can check.
 */
function whyRanked(issue: IssueSummary, weights: RankingWeights): string | null {
  const parts: { label: string; contribution: number }[] = [
    { label: t("ranked.component.failureRisk"), contribution: issue.failure_risk * weights.failure_risk },
    { label: t("ranked.component.tenantImpact"), contribution: issue.tenant_impact * weights.tenant_impact },
    { label: t("ranked.component.energyWaste"), contribution: issue.energy_waste * weights.energy_waste },
  ];
  const total = parts.reduce((sum, part) => sum + part.contribution, 0);
  if (!(total > 0)) return null;
  const top = parts.reduce((best, part) => (part.contribution > best.contribution ? part : best));
  return t("ranked.why.lead", { component: top.label, pct: Math.round((top.contribution / total) * 100) });
}

/** Status order for the donut, most urgent first. */
const STATUS_ORDER: { key: SpdStatus; tone: DonutSegment["tone"]; label: string }[] = [
  { key: "CRITICAL", tone: "critical", label: t("status.critical") },
  { key: "WARNING", tone: "warning", label: t("status.warning") },
  { key: "OK", tone: "ok", label: t("status.ok") },
  { key: "UNKNOWN", tone: "neutral", label: t("status.unknown") },
];

export default function HomePage() {
  const router = useRouter();
  const live = useLiveEvents();

  const [assets, setAssets] = useState<AssetsResponse | null>(null);
  const [issues, setIssues] = useState<IssuesResponse | null>(null);
  const [workOrders, setWorkOrders] = useState<RecentWorkOrderRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState("");

  const load = useCallback(async (signal: AbortSignal) => {
    try {
      const [assetsResponse, issuesResponse] = await Promise.all([getAssets(signal), getIssues(signal)]);
      setAssets(assetsResponse);
      setIssues(issuesResponse);
      setError(null);

      // Work orders live on the issue detail. Open the highest-ranked few and
      // collect whatever they carry; a failure here must not blank the page.
      const open = sortRanked(
        issuesResponse.issues.filter(
          (issue) => issue.status !== "RESOLVED" && issue.status !== "REJECTED",
        ),
      ).slice(0, WORK_ORDER_ISSUE_CAP);

      const details = await Promise.all(
        open.map((issue) => getIssue(issue.id, signal).catch(() => null as IssueDetail | null)),
      );
      const rows: RecentWorkOrderRow[] = [];
      for (const detail of details) {
        if (detail === null) continue;
        for (const order of detail.work_orders ?? []) {
          rows.push({
            id: order.id,
            assetId: detail.asset_id,
            state: order.state,
            createdAt: order.created_at,
          });
        }
      }
      rows.sort((a, b) => (b.createdAt ?? "").localeCompare(a.createdAt ?? ""));
      setWorkOrders(rows);
    } catch (caught) {
      if (signal.aborted) return;
      setError(describeError(caught));
    } finally {
      if (!signal.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  /** Fetched rows, overridden by any live frame for the same issue id (FR-RK-07),
   * deduplicated by (asset_id, kind) so only the newest open issue per fault shows. */
  const openIssues = useMemo(() => {
    const merged = new Map<number, IssueSummary>();
    for (const issue of issues?.issues ?? []) merged.set(issue.id, issue);
    for (const [id, issue] of Object.entries(live.store.issues)) merged.set(Number(id), issue);
    const latestByAssetKind = new Map<string, IssueSummary>();
    for (const issue of merged.values()) {
      if (issue.status === "RESOLVED" || issue.status === "REJECTED") continue;
      const key = `${issue.asset_id}:${issue.kind}`;
      const prev = latestByAssetKind.get(key);
      if (!prev || issue.id > prev.id) latestByAssetKind.set(key, issue);
    }
    return sortRanked([...latestByAssetKind.values()]);
  }, [issues, live.store.issues]);

  const weights = issues?.weights ?? NO_WEIGHTS;

  const rows: Row[] = useMemo(() => {
    const list = assets?.assets ?? [];
    const byAsset = new Map<string, IssueSummary>();
    for (const issue of openIssues) {
      if (!byAsset.has(issue.asset_id)) byAsset.set(issue.asset_id, issue);
    }
    return list
      .map((asset) => ({
        asset,
        mainIssue: byAsset.get(asset.id) ?? null,
        trust: worstTrust(live.store.readings[asset.id]),
      }))
      .sort((a, b) => {
        // Ranked by the asset's own top issue, then by failure risk (FR-RK-05).
        const scoreA = a.mainIssue?.score ?? -1;
        const scoreB = b.mainIssue?.score ?? -1;
        if (scoreB !== scoreA) return scoreB - scoreA;
        const riskA = a.mainIssue?.failure_risk ?? -1;
        const riskB = b.mainIssue?.failure_risk ?? -1;
        if (riskB !== riskA) return riskB - riskA;
        return a.asset.id.localeCompare(b.asset.id);
      });
  }, [assets, openIssues, live.store.readings]);

  /**
   * Untrusted channel count across every asset that has reported a reading.
   *
   * `null` means "no reading has arrived at all" and renders the pending label.
   * Once readings flow the count is complete for every asset that *has* sensor
   * channels: an SPD asset (`type === "spd"`) carries no meters, so it never
   * sends a `reading_summary` and must not hold the card in its pending state
   * forever.
   */
  const untrustedSensors = useMemo(() => {
    const list = assets?.assets ?? [];
    let count = 0;
    let anyReading = false;
    for (const asset of list) {
      const reading = live.store.readings[asset.id];
      if (reading === undefined) continue;
      anyReading = true;
      for (const value of Object.values(reading.trust ?? {})) {
        if (value === "UNTRUSTED") count += 1;
      }
    }
    return anyReading ? count : null;
  }, [assets, live.store.readings]);

  const assetsWithIssues = useMemo(
    () => rows.filter((row) => row.mainIssue !== null).length,
    [rows],
  );
  const openWorkOrders = useMemo(
    () => (assets?.assets ?? []).reduce((sum, asset) => sum + (asset.open_work_orders ?? 0), 0),
    [assets],
  );

  const donutSegments: DonutSegment[] = useMemo(() => {
    const list = assets?.assets ?? [];
    const counts = new Map<string, number>();
    for (const asset of list) {
      counts.set(asset.spd_status, (counts.get(asset.spd_status) ?? 0) + 1);
    }
    return STATUS_ORDER.map((entry) => ({
      key: entry.key,
      label: entry.label,
      tone: entry.tone,
      count: counts.get(entry.key) ?? 0,
    }));
  }, [assets]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (needle === "") return rows;
    return rows.filter((row) => {
      const haystack = [
        row.asset.id,
        row.asset.type,
        row.mainIssue ? tKey(`kind.${row.mainIssue.kind}`) : "",
        row.mainIssue?.kind ?? "",
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(needle);
    });
  }, [rows, query]);

  // Icon colour follows the value, so a zero reads as healthy and a non-zero
  // as something to look at. Total assets is not a health signal, so it is blue.
  const issueTone: SummaryTone = assetsWithIssues > 0 ? "warning" : "ok";
  const sensorTone: SummaryTone =
    untrustedSensors === null ? "neutral" : untrustedSensors > 0 ? "critical" : "ok";
  const workOrderTone: SummaryTone = openWorkOrders > 0 ? "warning" : "ok";

  return (
    <AppShell
      assets={(assets?.assets ?? []).map((asset) => asset.id)}
      channels={{
        stream: live.stream.status,
        issues: live.issues.status,
        network: live.network.status,
      }}
    >
      <Stagger>
        <StaggerItem>
          <PageHeader
            title={t("ranked.title")}
            description={t("ranked.subtitle")}
            aside={
              <>
                <Link
                  href="/demo#thunder"
                  className="inline-flex items-center gap-1.5 rounded-full border border-flash/40 px-3 py-1 text-xs text-slate-100 transition-colors hover:border-flash hover:text-white"
                >
                  <CloudLightning aria-hidden="true" className="h-3.5 w-3.5" strokeWidth={1.75} />
                  {t("ranked.simulateStorm")}
                </Link>
                <PhoneQr />
                <ProvenanceTag kind="simulated" theme={LIGHT} />
              </>
            }
          />
        </StaggerItem>

        {error !== null ? (
          <p
            role="alert"
            className="mt-6 rounded-xl border border-rose-400/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
          >
            {error}
          </p>
        ) : null}

        {/* Summary strip. Every figure is real; two of them wait for the stream. */}
        <StaggerItem delay={60} className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
          <SummaryCard
            label={t("summary.totalAssets")}
            value={assets === null ? null : String(assets.assets.length)}
            tone="info"
            icon={Boxes}
          />
          <SummaryCard
            label={t("summary.assetsWithIssues")}
            value={assets === null ? null : String(assetsWithIssues)}
            tone={issueTone}
            icon={TriangleAlert}
          />
          <SummaryCard
            label={t("summary.untrustedSensors")}
            value={untrustedSensors === null ? null : String(untrustedSensors)}
            pendingLabel={t("summary.awaitingStream")}
            tone={sensorTone}
            icon={Cpu}
          />
          <SummaryCard
            label={t("summary.openWorkOrders")}
            value={assets === null ? null : String(openWorkOrders)}
            tone={workOrderTone}
            icon={ClipboardList}
          />
          <SummaryCard
            label={t("summary.overrideRate")}
            value={
              issues === null || issues.override_rate.rate === null
                ? null
                : `${Math.round(issues.override_rate.rate * 100)}%`
            }
            pendingLabel={issues === null ? undefined : t("summary.noVerdicts")}
            tone="info"
            icon={UserCheck}
          />
        </StaggerItem>

        {/* Donut, with active issues beside it. The grid only splits when there
            is something to sit on the right; otherwise the donut keeps full width. */}
        {assets !== null && assets.assets.length > 0 ? (
          <StaggerItem
            delay={120}
            className={`mt-4 grid gap-4 ${openIssues.length > 0 ? "lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]" : ""}`}
          >
            <StatusDonut segments={donutSegments} totalLabel={t("donut.total")} />
            <ActiveIssues issues={openIssues} />
          </StaggerItem>
        ) : null}

        {workOrders.length > 0 ? (
          <div className="mt-4">
            <RecentWorkOrders orders={workOrders} />
          </div>
        ) : null}

        <StaggerItem delay={180}>
        <Card className="mt-4">
          <CardHeader className="border-b border-border/60">
            <CardTitle>{t("ranked.title")}</CardTitle>
            <label className="relative block w-full sm:w-72">
              <span className="sr-only">{t("table.search")}</span>
              <Search
                aria-hidden="true"
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
                strokeWidth={1.75}
              />
              <Input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={t("table.searchPlaceholder")}
                className="pl-9"
              />
            </label>
          </CardHeader>

          {loading && assets === null ? (
            <p className="px-5 py-8 text-sm text-muted-foreground">{t("common.loading")}</p>
          ) : rows.length === 0 ? (
            <p className="px-5 py-8 text-sm text-muted-foreground">{t("table.noAssets")}</p>
          ) : filtered.length === 0 ? (
            <p className="px-5 py-8 text-sm text-muted-foreground">{t("table.noMatch")}</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("table.col.rank")}</TableHead>
                  <TableHead>{t("table.col.asset")}</TableHead>
                  <TableHead>{t("table.col.status")}</TableHead>
                  <TableHead>{t("table.col.mainIssue")}</TableHead>
                  <TableHead>{t("table.col.sensorTrust")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filtered.map((row, index) => {
                  const href = `/assets/${encodeURIComponent(row.asset.id)}`;
                  const why = row.mainIssue ? whyRanked(row.mainIssue, weights) : null;
                  return (
                    <TableRow
                      key={row.asset.id}
                      onClick={() => router.push(href)}
                      className="cursor-pointer"
                    >
                      <TableCell className="whitespace-nowrap font-mono text-xs tabular-nums text-muted-foreground">
                        {index + 1}
                      </TableCell>
                      <TableCell>
                        <Link
                          href={href}
                          onClick={(event) => event.stopPropagation()}
                          className="font-medium text-foreground underline-offset-4 hover:underline"
                        >
                          {row.asset.id}
                        </Link>
                        <p className="mt-0.5 text-xs text-muted-foreground">{row.asset.type}</p>
                      </TableCell>
                      <TableCell className="whitespace-nowrap">
                        <SpdStatusBadge status={row.asset.spd_status} theme={LIGHT} />
                      </TableCell>
                      <TableCell>
                        {row.mainIssue ? (
                          <>
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-medium text-foreground">
                                {tKey(`kind.${row.mainIssue.kind}`)}
                              </span>
                              <IssueStatusBadge status={row.mainIssue.status} theme={LIGHT} />
                              <span className="text-xs text-muted-foreground">
                                {timeLeftText(row.mainIssue)}
                              </span>
                            </div>
                            <p className="mt-1 text-xs text-muted-foreground">
                              {t("table.score", { score: row.mainIssue.score.toFixed(2) })}
                              {why ? ` · ${why}` : ""}
                            </p>
                          </>
                        ) : (
                          <span className="text-sm text-muted-foreground">{t("table.noIssue")}</span>
                        )}
                      </TableCell>
                      <TableCell className="whitespace-nowrap">
                        {row.asset.type === "spd" ? (
                          /* An SPD carries no meters, so it has no sensor
                             channels at all: leave the value out rather than
                             show a trust this asset does not have. */
                          <span className="text-sm text-muted-foreground">{t("common.dash")}</span>
                        ) : row.trust === null ? (
                          <StatusBadge
                            tone="neutral"
                            label={t("table.trustPending")}
                            theme={LIGHT}
                          />
                        ) : (
                          <StatusBadge
                            tone={
                              row.trust === "TRUSTED"
                                ? "ok"
                                : row.trust === "SUSPECT"
                                  ? "warning"
                                  : "critical"
                            }
                            label={tKey(`status.${row.trust.toLowerCase()}`)}
                            theme={LIGHT}
                          />
                        )}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          )}
        </Card>
        </StaggerItem>
      </Stagger>
    </AppShell>
  );
}
