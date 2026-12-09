"use client";

/**
 * SIDANG MESIN trial result (FR-TR-01..15, FR-UI-03): one persisted trial.
 *
 * Eight sections, in the order a reader needs them: the asset, the verdict,
 * the evidence, the three agents' statements, the judge's decision and the
 * recommended actions. Nothing here is generated: every word is the stored
 * agent output, every evidence fact is read from the stored packet, and the
 * asset card is fetched live by the trial's own asset id, so a trial can never
 * show another asset's data. An agent that failed shows that it failed.
 */

import {
  ArrowLeft,
  CircleAlert,
  ClipboardCheck,
  Gavel,
  RotateCcw,
  Scale,
  ShieldAlert,
  ShieldCheck,
  Swords,
  Wrench,
} from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import AppShell, { PageHeader } from "@/components/AppShell";
import { ProvenanceTag } from "@/components/StatusBadge";
import { RULES_FALLBACK } from "@/components/TrialResult";
import { ApiError, getAsset, getIssue, getTrial } from "@/lib/api";
import { t, tKey } from "@/lib/i18n";
import type { AssetDetail, IssueDetail, Trial } from "@/lib/types";
import { cn } from "@/lib/utils";

interface Claim {
  text: string;
  evidence_ids: string[];
  strength: number;
}

interface PacketItem {
  id: string;
  section: string;
  summary: string;
  source?: string;
  data: Record<string, unknown>;
}

interface WitnessOut {
  trust?: string;
  reasons?: string[];
  evidence_ids?: string[];
  missing?: string[];
}

const STEP_MS = 650;

// -- reading the stored packet -------------------------------------------------

function claimsOf(value: unknown): Claim[] | null {
  if (!value || typeof value !== "object") return null;
  const claims = (value as { claims?: unknown }).claims;
  return Array.isArray(claims) ? (claims as Claim[]) : null;
}

function packetItems(packet: unknown): PacketItem[] {
  if (!packet || typeof packet !== "object") return [];
  const items = (packet as { items?: unknown }).items;
  return Array.isArray(items) ? (items as PacketItem[]) : [];
}

function seconds(timings: unknown, role: string): string | null {
  const agents = (timings as { agents?: Record<string, { duration_ms?: number }> } | null)?.agents;
  const ms = agents?.[role]?.duration_ms;
  return typeof ms === "number" ? (ms / 1000).toFixed(1) : null;
}

const num = (value: unknown, digits = 1): string | null =>
  typeof value === "number" && Number.isFinite(value) ? value.toFixed(digits) : null;

const arr = (value: unknown): Record<string, unknown>[] =>
  Array.isArray(value) ? (value as Record<string, unknown>[]) : [];

const strs = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];

function shortDate(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? null
    : date.toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

/** Plain facts for one evidence item, read from its stored data. Missing values are left out. */
function factsOf(item: PacketItem): string[] {
  const d = item.data ?? {};
  const out: (string | null)[] = [];
  switch (item.section) {
    case "issue": {
      const left = Array.isArray(d.time_left_days) ? (d.time_left_days as number[]) : null;
      out.push(
        typeof d.kind === "string" ? t("tr.fact.kind", { kind: tKey(`kind.${d.kind}`) }) : null,
        num(d.failure_risk, 2) !== null
          ? t("tr.fact.risk", { pct: Math.round((d.failure_risk as number) * 100) })
          : null,
        num(d.excess_kw) !== null ? t("tr.fact.excess", { kw: num(d.excess_kw) as string }) : null,
        left ? t("trial.timeLeft", { low: left[0], high: left[1] }) : t("tr.fact.noTimeLeft"),
      );
      break;
    }
    case "asset":
      out.push(
        typeof d.type === "string" ? t("tr.fact.type", { type: d.type }) : null,
        num(d.age_years, 0) !== null ? t("tr.fact.age", { years: num(d.age_years, 0) as string }) : null,
        num(d.criticality, 2) !== null ? t("tr.fact.criticality", { value: num(d.criticality, 2) as string }) : null,
        num(d.rated_kw, 0) !== null ? t("tr.fact.rated", { kw: num(d.rated_kw, 0) as string }) : null,
      );
      break;
    case "window": {
      const start = shortDate(d.start);
      const end = shortDate(d.end);
      out.push(start && end ? t("tr.fact.window", { start, end }) : null);
      out.push(
        num(d.startup_hours_excluded, 0) !== null
          ? t("tr.fact.startup", { hours: num(d.startup_hours_excluded, 0) as string })
          : null,
      );
      break;
    }
    case "residuals": {
      const s = (d.summary ?? {}) as Record<string, unknown>;
      const latest = arr(d.latest);
      const last = latest[latest.length - 1];
      out.push(t("tr.fact.readings", { count: Number(s.count ?? 0) }));
      if (num(s.mean, 2) !== null) out.push(t("tr.fact.residualMean", { kw: num(s.mean, 2) as string, max: num(s.max, 2) ?? "?" }));
      if (last && num(last.power_kw) !== null)
        out.push(
          t("tr.fact.latest", {
            kw: num(last.power_kw) as string,
            expected: num(last.expected_kw) ?? "?",
            trust: String(last.trust ?? "?"),
          }),
        );
      break;
    }
    case "surge": {
      const events = arr(d.events);
      const lightning = events.filter((e) => e.surge_class === "LIGHTNING_SURGE").length;
      const motor = events.filter((e) => e.surge_class === "MOTOR_STARTUP").length;
      out.push(t("tr.fact.surges", { total: events.length, lightning, motor }));
      if (num(d.asset_dose, 2) !== null) out.push(t("tr.fact.dose", { dose: num(d.asset_dose, 2) as string }));
      if (num(d.spd_consumed_pct, 0) !== null) out.push(t("tr.fact.spd", { pct: num(d.spd_consumed_pct, 0) as string }));
      break;
    }
    case "sensor_health": {
      const sensors = arr(d.sensors);
      if (sensors.length === 0) out.push(t("tr.fact.noSensorFault"));
      for (const sensor of sensors.slice(0, 4))
        out.push(`${String(sensor.sensor_id)}: ${String(sensor.trust)}`);
      break;
    }
    case "context":
      out.push(
        num(d.mean_power_kw) !== null
          ? t("tr.fact.meanPower", { kw: num(d.mean_power_kw) as string, max: num(d.max_power_kw) ?? "?" })
          : null,
        d.weather_available === false ? t("tr.fact.noWeather") : null,
      );
      break;
    case "history": {
      const trials = arr(d.earlier_trials);
      out.push(t("tr.fact.workOrders", { count: arr(d.work_orders).length }));
      out.push(
        trials.length === 0
          ? t("tr.fact.noEarlierTrials")
          : t("tr.fact.earlierTrials", {
              count: trials.length,
              cause: tKey(`cause.${String(trials[0].cause ?? "")}`),
              disposition: tKey(`court.disposition.${String(trials[0].disposition ?? "")}`),
            }),
      );
      break;
    }
    case "inspections": {
      const records = arr(d.records);
      const last = records[records.length - 1];
      if (!last) {
        out.push(t("tr.fact.noInspections"));
        break;
      }
      out.push(t("tr.fact.inspections", { count: records.length }));
      out.push(
        t("tr.fact.lastInspection", {
          when: shortDate(last.recorded_at) ?? "?",
          condition: String(last.condition ?? "?"),
          status: String(last.comparison_status ?? "?"),
        }),
      );
      const flagged = strs(last.flagged_fields);
      if (flagged.length > 0) out.push(t("tr.fact.flagged", { fields: flagged.join(", ") }));
      break;
    }
    case "references":
      out.push(t("tr.fact.references", { count: arr(d.cases).length }));
      break;
    case "coverage":
      out.push(d.sufficient === false ? t("tr.fact.thin") : t("tr.fact.enough"));
      break;
  }
  return out.filter((line): line is string => Boolean(line));
}

/** Why the deterministic rules landed on this disposition, from stored facts only. */
function dispositionReasons(trial: Trial, coverage: PacketItem | undefined, witness: WitnessOut | null): string[] {
  const reasons: string[] = [];
  const verdict = trial.verdict;
  if (!verdict) {
    reasons.push(t("tr.why.noVerdict"));
    return reasons;
  }
  if (witness?.trust === "UNTRUSTED") reasons.push(t("tr.why.untrusted"));
  if (!witness) reasons.push(t("tr.why.noWitness"));
  if (coverage?.data?.sufficient === false) reasons.push(t("tr.why.thin"));
  if (verdict.needs_human_confirmation) reasons.push(t("tr.why.judgeAsked"));
  if (trial.review_flag) reasons.push(t("tr.why.wideRange"));
  if (trial.disposition === "MONITOR") {
    reasons.push(
      verdict.cause === "LIGHTNING_DAMAGE" || verdict.cause === "NORMAL_WEAR_FOULING"
        ? t("tr.why.lowConfidence")
        : t("tr.why.noRepair", { cause: tKey(`cause.${verdict.cause}`) }),
    );
  }
  if (trial.disposition === "WORK_ORDER") reasons.push(t("tr.why.workOrder", { cause: tKey(`cause.${verdict.cause}`) }));
  return reasons;
}

// -- small presentational pieces ----------------------------------------------

function EvidenceChips({
  ids,
  selected,
  onSelect,
}: {
  ids: string[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  if (ids.length === 0) return null;
  return (
    <div className="mt-2 flex flex-wrap gap-1.5">
      {ids.map((id) => (
        <button
          key={id}
          type="button"
          onClick={() => onSelect(id)}
          aria-pressed={selected === id}
          className={cn(
            "rounded-md border px-1.5 py-0.5 font-mono text-[11px] transition-colors",
            selected === id
              ? "border-volt bg-volt/25 text-white"
              : "border-border bg-white/[0.04] text-slate-300 hover:border-volt/50",
          )}
        >
          {id}
        </button>
      ))}
    </div>
  );
}

function SectionTitle({ n, children, hint }: { n: number; children: React.ReactNode; hint?: string }) {
  return (
    <div className="mb-3">
      <h2 className="flex items-baseline gap-2 text-[15px] font-medium text-white">
        <span className="font-mono text-xs text-slate-500">{n}</span>
        {children}
      </h2>
      {hint ? <p className="mt-0.5 text-xs text-slate-500">{hint}</p> : null}
    </div>
  );
}

function Fact({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="mt-0.5 break-words text-sm text-slate-100">{value}</dd>
    </div>
  );
}

const SOURCE_TONE: Record<string, string> = {
  sensor_automatic: "border-trace/40 text-trace",
  sensor_doctor: "border-trace/40 text-trace",
  technician_reported: "border-amber-400/40 text-amber-200",
  derived: "border-slate-500/50 text-slate-300",
};

function SourceTag({ source }: { source?: string }) {
  if (!source) return null;
  return (
    <span
      className={cn(
        "rounded-full border px-2 py-px text-[11px]",
        SOURCE_TONE[source] ?? "border-border text-slate-400",
      )}
    >
      {tKey(`tr.source.${source}`)}
    </span>
  );
}

function AgentPanel({
  n,
  index,
  play,
  icon: Icon,
  name,
  role,
  took,
  tone,
  children,
}: {
  n: number;
  index: number;
  play: number;
  icon: typeof Gavel;
  name: string;
  role: string;
  took: string | null;
  tone: string;
  children: React.ReactNode;
}) {
  return (
    <section
      key={`${play}-${index}`}
      className="panel pp-rise flex flex-col p-4"
      style={{ animationDelay: `${index * STEP_MS}ms` }}
    >
      <header className="flex items-start gap-3">
        <span className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-full", tone)}>
          <Icon aria-hidden="true" className="h-[18px] w-[18px]" strokeWidth={1.75} />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-[15px] font-medium text-white">
            <span className="mr-1.5 font-mono text-xs text-slate-500">{n}</span>
            {name}
          </h2>
          <p className="text-xs text-slate-500">{role}</p>
        </div>
        {took ? <span className="text-xs tabular-nums text-slate-500">{t("court.took", { s: took })}</span> : null}
      </header>
      <div className="mt-4 flex-1">{children}</div>
    </section>
  );
}

// -- page ----------------------------------------------------------------------

export default function TrialPage() {
  const params = useParams<{ id: string }>();
  const trialId = Number(params.id);
  const [trial, setTrial] = useState<Trial | null>(null);
  const [asset, setAsset] = useState<AssetDetail | null>(null);
  const [issue, setIssue] = useState<IssueDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [play, setPlay] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setTrial(null);
    setAsset(null);
    setIssue(null);
    getTrial(trialId, controller.signal)
      .then(async (loaded) => {
        setTrial(loaded);
        const assetId = (loaded.packet as { asset_id?: string } | null)?.asset_id;
        // The trial's own asset and issue, by id: never whichever asset was open before.
        const [assetRow, issueRow] = await Promise.all([
          assetId ? getAsset(assetId, controller.signal).catch(() => null) : Promise.resolve(null),
          getIssue(loaded.issue_id, controller.signal).catch(() => null),
        ]);
        if (controller.signal.aborted) return;
        setAsset(assetRow);
        setIssue(issueRow);
      })
      .catch((caught) => {
        if (controller.signal.aborted) return;
        setError(caught instanceof ApiError ? caught.message : String(caught));
      });
    return () => controller.abort();
  }, [trialId]);

  const items = useMemo(() => packetItems(trial?.packet), [trial]);
  const selectedItem = items.find((item) => item.id === selected) ?? null;
  const coverage = items.find((item) => item.section === "coverage");
  const evidenceItems = items.filter((item) => item.section !== "coverage");

  useEffect(() => {
    if (!selected) return;
    document.getElementById(`evidence-${selected}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [selected]);

  const assetId = String((trial?.packet as { asset_id?: string } | null)?.asset_id ?? "");
  const prosecutor = claimsOf(trial?.prosecutor);
  const defence = claimsOf(trial?.defence);
  const witness = (trial?.witness ?? null) as WitnessOut | null;
  const verdict = trial?.verdict ?? null;
  const needsPerson = trial ? trial.disposition === "HUMAN_REVIEW" || Boolean(verdict?.needs_human_confirmation) : false;
  const stillNeeded = Array.from(new Set([...(verdict?.missing_evidence ?? []), ...strs(witness?.missing)]));

  const renderClaims = (claims: Claim[] | null) =>
    claims === null ? (
      <p className="text-sm text-amber-200">{t("court.noOutput")}</p>
    ) : (
      <ol className="space-y-3">
        {claims.map((claim, index) => (
          <li key={`${index}-${claim.text}`} className="rounded-lg border border-border bg-black/20 p-3">
            <p className="text-sm leading-relaxed text-slate-100">{claim.text}</p>
            <div className="mt-2 flex items-center gap-2">
              <div className="h-1 flex-1 overflow-hidden rounded-full bg-white/[0.06]">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-volt to-trace"
                  style={{ width: `${Math.round(claim.strength * 100)}%` }}
                />
              </div>
              <span className="text-[11px] tabular-nums text-slate-500">
                {t("court.strength", { pct: Math.round(claim.strength * 100) })}
              </span>
            </div>
            <EvidenceChips ids={claim.evidence_ids} selected={selected} onSelect={setSelected} />
          </li>
        ))}
      </ol>
    );

  return (
    <AppShell>
      {error ? (
        <p role="alert" className="rounded-xl border border-rose-400/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
          {error}
        </p>
      ) : !trial ? (
        <p className="text-sm text-muted-foreground">{t("court.loading")}</p>
      ) : (
        <div className="space-y-6">
          <Link
            href={`/assets/${encodeURIComponent(assetId)}`}
            className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-white"
          >
            <ArrowLeft aria-hidden="true" className="h-4 w-4" strokeWidth={1.75} />
            {t("court.back", { asset: assetId })}
          </Link>
          <PageHeader
            title={t("tr.title", { asset: assetId, id: trial.trial_id })}
            description={t("court.meta", {
              model: trial.model || "—",
              version: trial.prompt_version,
              tokens: trial.tokens_in + trial.tokens_out,
            })}
            aside={
              <>
                {trial.cached ? <ProvenanceTag kind="cached" /> : null}
                {trial.mock ? <ProvenanceTag kind="mock" /> : null}
                {trial.model === RULES_FALLBACK ? (
                  <span className="rounded-full border border-amber-400/40 bg-amber-400/10 px-2.5 py-0.5 text-xs text-amber-200">
                    {t("trial.rulesTag")}
                  </span>
                ) : null}
                <button
                  type="button"
                  onClick={() => setPlay((value) => value + 1)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-border px-3 py-1 text-xs text-slate-200 hover:border-volt/40 hover:text-white"
                >
                  <RotateCcw aria-hidden="true" className="h-3.5 w-3.5" strokeWidth={1.75} />
                  {t("court.replay")}
                </button>
              </>
            }
          />

          {/* 1 + 2: who is on trial, and the outcome. */}
          <div className="grid gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
            <section className="panel p-5">
              <SectionTitle n={1} hint={t("tr.asset.hint")}>
                {t("tr.asset.title")}
              </SectionTitle>
              <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
                <Fact label={t("tr.asset.id")} value={<span className="font-mono">{assetId}</span>} />
                <Fact label={t("tr.asset.name")} value={asset ? `${asset.name} (${asset.type})` : "—"} />
                <Fact
                  label={t("tr.asset.condition")}
                  value={
                    asset
                      ? t("tr.asset.conditionValue", {
                          trust: tKey(`status.${asset.trust.toLowerCase()}`),
                          spd: asset.spd_status,
                        })
                      : "—"
                  }
                />
                <Fact
                  label={t("tr.asset.issue")}
                  value={
                    issue
                      ? `#${issue.id} ${tKey(`kind.${issue.kind}`)}, ${tKey(`issue.status.${issue.status}`)}`
                      : `#${trial.issue_id}`
                  }
                />
                <Fact label={t("tr.asset.trial")} value={`#${trial.trial_id}`} />
                <Fact label={t("tr.asset.when")} value={shortDate(trial.started_at) ?? "—"} />
              </dl>
            </section>

            <section className="panel p-5">
              <SectionTitle n={2}>{t("tr.verdict.title")}</SectionTitle>
              {verdict ? (
                <div className="space-y-4">
                  <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                    <p className="text-2xl font-semibold tracking-tight text-white">{tKey(`cause.${verdict.cause}`)}</p>
                    <p className="text-sm text-slate-400">{t("tr.verdict.possible")}</p>
                  </div>
                  <dl className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
                    <Fact
                      label={t("tr.verdict.confidence")}
                      value={
                        <span className="flex items-center gap-2">
                          <span className="tabular-nums">{Math.round(verdict.confidence * 100)}%</span>
                          <span className="h-1 w-12 overflow-hidden rounded-full bg-white/[0.08]" aria-hidden="true">
                            <span
                              className="block h-full rounded-full bg-volt"
                              style={{ width: `${Math.round(verdict.confidence * 100)}%` }}
                            />
                          </span>
                        </span>
                      }
                    />
                    <Fact label={t("tr.verdict.priority")} value={tKey(`trial.priority.${verdict.priority}`)} />
                    <Fact label={t("tr.verdict.disposition")} value={tKey(`court.disposition.${trial.disposition}`)} />
                    <Fact
                      label={t("tr.verdict.timeLeft")}
                      value={
                        verdict.time_left_days
                          ? t("trial.timeLeft", { low: verdict.time_left_days[0], high: verdict.time_left_days[1] })
                          : t("tr.fact.noTimeLeft")
                      }
                    />
                  </dl>
                  {trial.model === RULES_FALLBACK ? (
                    <p className="rounded-lg border border-amber-400/30 bg-amber-400/10 px-3 py-2 text-sm text-amber-100">
                      {t("trial.rulesNote")} {trial.error ? `(${trial.error.slice(0, 240)})` : null}
                    </p>
                  ) : null}
                  {needsPerson ? (
                    <p className="flex items-center gap-2 rounded-lg border border-amber-400/30 bg-amber-400/10 px-3 py-2 text-sm text-amber-100">
                      <CircleAlert aria-hidden="true" className="h-4 w-4 shrink-0" strokeWidth={2} />
                      {t("tr.verdict.needsPerson")}
                    </p>
                  ) : null}
                </div>
              ) : (
                <p className="text-sm text-amber-200">
                  {trial.error ? `${t("trial.noVerdict")} (${trial.error})` : t("trial.noVerdict")}
                </p>
              )}
            </section>
          </div>

          {/* 3: the evidence, with where each item comes from. */}
          <section className="panel p-5">
            <SectionTitle n={3} hint={t("tr.evidence.hint")}>
              {t("court.evidence")}
            </SectionTitle>
            <ol className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
              {evidenceItems.map((item) => {
                const facts = factsOf(item);
                return (
                  <li key={item.id} id={`evidence-${item.id}`}>
                    <button
                      type="button"
                      onClick={() => setSelected(selected === item.id ? null : item.id)}
                      aria-expanded={selected === item.id}
                      className={cn(
                        "h-full w-full rounded-lg border px-3 py-2.5 text-left transition-colors",
                        selected === item.id ? "border-volt/60 bg-volt/10" : "border-border bg-black/20 hover:border-volt/30",
                      )}
                    >
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-xs text-volt">{item.id}</span>
                        <span className="text-sm text-slate-100">{tKey(`tr.section.${item.section}`)}</span>
                        <span className="ml-auto">
                          <SourceTag source={item.source} />
                        </span>
                      </span>
                      <ul className="mt-1.5 space-y-0.5 text-xs leading-relaxed text-slate-400">
                        {(facts.length > 0 ? facts : [item.summary]).map((fact) => (
                          <li key={fact}>{fact}</li>
                        ))}
                      </ul>
                    </button>
                  </li>
                );
              })}
            </ol>
            {selectedItem ? (
              <pre className="mt-4 max-h-80 overflow-auto rounded-lg border border-border bg-black/40 p-3 font-mono text-[11px] leading-relaxed text-slate-300">
                {JSON.stringify(selectedItem.data, null, 2)}
              </pre>
            ) : null}

            {coverage ? (
              <div className="mt-5 grid gap-4 border-t border-border pt-4 md:grid-cols-3">
                {(
                  [
                    ["tr.coverage.available", strs(coverage.data.available), "text-emerald-300"],
                    ["tr.coverage.missing", strs(coverage.data.missing), "text-amber-200"],
                    ["tr.coverage.assumptions", strs(coverage.data.assumptions), "text-slate-300"],
                  ] as const
                ).map(([key, lines, tone]) => (
                  <div key={key}>
                    <h3 className={cn("text-sm", tone)}>{t(key)}</h3>
                    <ul className="mt-1.5 space-y-1 text-xs leading-relaxed text-slate-400">
                      {lines.length === 0 ? <li>{t("tr.coverage.none")}</li> : lines.map((line) => <li key={line}>{line}</li>)}
                    </ul>
                  </div>
                ))}
              </div>
            ) : null}
          </section>

          {/* 4-6: the three statements, in the order they were heard. */}
          <div className="grid gap-4 lg:grid-cols-3">
            <AgentPanel
              n={4}
              index={0}
              play={play}
              icon={Swords}
              name={t("landing.trial.prosecutor")}
              role={t("tr.role.prosecutor")}
              took={seconds(trial.timings, "PROSECUTOR")}
              tone="bg-volt/20 text-volt"
            >
              {renderClaims(prosecutor)}
            </AgentPanel>
            <AgentPanel
              n={5}
              index={1}
              play={play}
              icon={Scale}
              name={t("landing.trial.defence")}
              role={t("tr.role.defence")}
              took={seconds(trial.timings, "DEFENCE")}
              tone="bg-trace/15 text-trace"
            >
              {renderClaims(defence)}
            </AgentPanel>
            <AgentPanel
              n={6}
              index={2}
              play={play}
              icon={witness?.trust === "TRUSTED" ? ShieldCheck : ShieldAlert}
              name={t("landing.trial.witness")}
              role={t("tr.role.witness")}
              took={seconds(trial.timings, "WITNESS")}
              tone="bg-white/10 text-slate-200"
            >
              {witness && witness.trust ? (
                <div className="space-y-3">
                  <p
                    className={cn(
                      "inline-flex rounded-full border px-2.5 py-0.5 text-sm",
                      witness.trust === "TRUSTED"
                        ? "border-emerald-400/30 bg-emerald-400/10 text-emerald-300"
                        : witness.trust === "SUSPECT"
                          ? "border-amber-400/30 bg-amber-400/10 text-amber-200"
                          : "border-rose-400/30 bg-rose-500/10 text-rose-200",
                    )}
                  >
                    {t("court.trust", { trust: tKey(`status.${witness.trust.toLowerCase()}`) })}
                  </p>
                  <ul className="space-y-1.5 text-sm text-slate-200">
                    {(witness.reasons ?? []).map((reason) => (
                      <li key={reason}>{reason}</li>
                    ))}
                  </ul>
                  {strs(witness.missing).length > 0 ? (
                    <div>
                      <p className="text-xs text-slate-500">{t("tr.witness.missing")}</p>
                      <ul className="mt-1 space-y-1 text-xs text-amber-100/90">
                        {strs(witness.missing).map((line) => (
                          <li key={line}>{line}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  <EvidenceChips ids={witness.evidence_ids ?? []} selected={selected} onSelect={setSelected} />
                </div>
              ) : (
                <p className="text-sm text-amber-200">{t("court.noOutput")}</p>
              )}
            </AgentPanel>
          </div>

          {/* 7 + 8: the judge's decision, then what to do. */}
          <div className="grid gap-4 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
            <section
              key={`judge-${play}`}
              className="panel pp-rise border-volt/40 p-5"
              style={{ animationDelay: `${3 * STEP_MS}ms` }}
            >
              <SectionTitle n={7}>
                <span className="inline-flex items-center gap-2">
                  <Gavel aria-hidden="true" className="h-4 w-4 text-volt" strokeWidth={2} />
                  {t("tr.judge.title")}
                </span>
              </SectionTitle>
              {verdict ? (
                <div className="space-y-4">
                  <div>
                    <p className="text-xs text-slate-500">{t("tr.judge.why")}</p>
                    <p className="mt-1 text-sm leading-relaxed text-slate-100">{verdict.reason}</p>
                  </div>
                  <div>
                    <p className="text-xs text-slate-500">{t("tr.judge.rules")}</p>
                    <ul className="mt-1 space-y-1 text-sm text-slate-200">
                      {dispositionReasons(trial, coverage, witness).map((line) => (
                        <li key={line} className="flex gap-2">
                          <span aria-hidden="true" className="text-volt">
                            •
                          </span>
                          {line}
                        </li>
                      ))}
                    </ul>
                  </div>
                  <dl className="grid gap-3 sm:grid-cols-2">
                    <Fact label={t("tr.judge.decision")} value={tKey(`court.disposition.${trial.disposition}`)} />
                    <Fact
                      label={t("tr.judge.human")}
                      value={needsPerson ? t("tr.judge.humanYes") : t("tr.judge.humanNo")}
                    />
                  </dl>
                </div>
              ) : (
                <p className="text-sm text-amber-200">{t("tr.why.noVerdict")}</p>
              )}
              <div className="mt-4">
                <p className="text-xs text-slate-500">{t("tr.judge.needed")}</p>
                {stillNeeded.length === 0 ? (
                  <p className="mt-1 text-sm text-slate-300">{t("tr.judge.neededNone")}</p>
                ) : (
                  <ul className="mt-1 space-y-1 text-sm text-amber-100/90">
                    {stillNeeded.map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                )}
              </div>
            </section>

            <section className="panel p-5">
              <SectionTitle n={8}>
                <span className="inline-flex items-center gap-2">
                  <Wrench aria-hidden="true" className="h-4 w-4 text-slate-300" strokeWidth={1.75} />
                  {t("tr.actions.title")}
                </span>
              </SectionTitle>
              {verdict && verdict.actions.length > 0 ? (
                <ul className="space-y-2">
                  {verdict.actions.map((action) => (
                    <li key={action} className="flex gap-2.5 text-sm leading-relaxed text-slate-100">
                      <ClipboardCheck aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-volt" strokeWidth={1.75} />
                      {action}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-slate-400">{t("tr.actions.none")}</p>
              )}
              {trial.mock ? <p className="mt-4 text-xs text-slate-500">{t("tr.actions.mock")}</p> : null}
            </section>
          </div>
        </div>
      )}
    </AppShell>
  );
}
