"use client";

/**
 * SIDANG MESIN courtroom (FR-TR-01..15): one persisted trial, replayed.
 *
 * Four columns, in the order the trial ran: the prosecutor, the defence and
 * the sensor witness speak, then the judge decides. On open the statements are
 * revealed in that order, once; "Replay the hearing" plays it again. Nothing
 * here is generated: every word is the stored agent output, and every evidence
 * chip is an id from the stored packet, so selecting a chip shows exactly what
 * the agents were given. An agent that failed shows that it failed.
 */

import { ArrowLeft, Gavel, RotateCcw, Scale, ShieldAlert, ShieldCheck, Swords } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import AppShell, { PageHeader } from "@/components/AppShell";
import { ProvenanceTag } from "@/components/StatusBadge";
import { ApiError, getTrial } from "@/lib/api";
import { t, tKey } from "@/lib/i18n";
import type { Trial } from "@/lib/types";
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
  data: unknown;
}

const STEP_MS = 650;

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

function Column({
  index,
  play,
  icon: Icon,
  name,
  role,
  took,
  tone,
  children,
}: {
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
          <h2 className="text-[15px] font-medium text-white">{name}</h2>
          <p className="text-xs text-slate-500">{role}</p>
        </div>
        {took ? (
          <span className="text-xs tabular-nums text-slate-500">{t("court.took", { s: took })}</span>
        ) : null}
      </header>
      <div className="mt-4 flex-1">{children}</div>
    </section>
  );
}

export default function CourtroomPage() {
  const params = useParams<{ id: string }>();
  const trialId = Number(params.id);
  const [trial, setTrial] = useState<Trial | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [play, setPlay] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    getTrial(trialId, controller.signal)
      .then(setTrial)
      .catch((caught) => {
        if (controller.signal.aborted) return;
        setError(caught instanceof ApiError ? caught.message : String(caught));
      });
    return () => controller.abort();
  }, [trialId]);

  const items = useMemo(() => packetItems(trial?.packet), [trial]);
  const selectedItem = items.find((item) => item.id === selected) ?? null;

  useEffect(() => {
    if (!selected) return;
    document.getElementById(`evidence-${selected}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [selected]);

  const prosecutor = claimsOf(trial?.prosecutor);
  const defence = claimsOf(trial?.defence);
  const witness = trial?.witness as { trust?: string; reasons?: string[]; evidence_ids?: string[] } | null;
  const verdict = trial?.verdict ?? null;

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
            href={`/assets/${encodeURIComponent(String((trial.packet as { asset_id?: string })?.asset_id ?? ""))}`}
            className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-white"
          >
            <ArrowLeft aria-hidden="true" className="h-4 w-4" strokeWidth={1.75} />
            {t("court.back", { asset: String((trial.packet as { asset_id?: string })?.asset_id ?? "") })}
          </Link>
          <PageHeader
            title={t("court.title", { id: trial.trial_id })}
            description={t("court.meta", {
              model: trial.model || "—",
              version: trial.prompt_version,
              tokens: trial.tokens_in + trial.tokens_out,
            })}
            aside={
              <>
                {trial.cached ? <ProvenanceTag kind="cached" /> : null}
                {trial.mock ? <ProvenanceTag kind="mock" /> : null}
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
          >
            <p className="text-sm text-slate-400">
              {t("court.subtitle", {
                issue: trial.issue_id,
                asset: String((trial.packet as { asset_id?: string })?.asset_id ?? ""),
              })}
            </p>
          </PageHeader>

          <div className="grid gap-4 lg:grid-cols-2 2xl:grid-cols-4">
            <Column
              index={0}
              play={play}
              icon={Swords}
              name={t("landing.trial.prosecutor")}
              role={t("court.role.prosecutor")}
              took={seconds(trial.timings, "PROSECUTOR")}
              tone="bg-volt/20 text-volt"
            >
              {renderClaims(prosecutor)}
            </Column>
            <Column
              index={1}
              play={play}
              icon={Scale}
              name={t("landing.trial.defence")}
              role={t("court.role.defence")}
              took={seconds(trial.timings, "DEFENCE")}
              tone="bg-trace/15 text-trace"
            >
              {renderClaims(defence)}
            </Column>
            <Column
              index={2}
              play={play}
              icon={witness?.trust === "TRUSTED" ? ShieldCheck : ShieldAlert}
              name={t("landing.trial.witness")}
              role={t("court.role.witness")}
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
                  <EvidenceChips ids={witness.evidence_ids ?? []} selected={selected} onSelect={setSelected} />
                </div>
              ) : (
                <p className="text-sm text-amber-200">{t("court.noOutput")}</p>
              )}
            </Column>
            <Column
              index={3}
              play={play}
              icon={Gavel}
              name={t("landing.trial.judge")}
              role={t("court.role.judge")}
              took={seconds(trial.timings, "JUDGE")}
              tone="bg-flash text-[#05070d]"
            >
              {verdict ? (
                <div className="space-y-3">
                  <div>
                    <p className="text-xs text-slate-500">{t("court.verdict")}</p>
                    <p className="mt-0.5 text-xl font-semibold tracking-tight text-white">
                      {tKey(`cause.${verdict.cause}`)}
                    </p>
                    <p className="mt-1 text-xs text-slate-400">
                      {t("trial.confidence", { pct: Math.round(verdict.confidence * 100) })},{" "}
                      {tKey(`trial.priority.${verdict.priority}`)}
                      {verdict.time_left_days
                        ? `, ${t("trial.timeLeft", { low: verdict.time_left_days[0], high: verdict.time_left_days[1] })}`
                        : ""}
                    </p>
                  </div>
                  <p className="text-sm leading-relaxed text-slate-200">{verdict.reason}</p>
                  {verdict.actions.length > 0 ? (
                    <ul className="space-y-1 text-sm text-slate-200">
                      {verdict.actions.map((action) => (
                        <li key={action} className="flex gap-2">
                          <span aria-hidden="true" className="text-volt">
                            •
                          </span>
                          {action}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </div>
              ) : (
                <p className="text-sm text-amber-200">{trial.error ? `${t("trial.noVerdict")} (${trial.error})` : t("trial.noVerdict")}</p>
              )}
              <div
                key={`decision-${play}`}
                className="pp-rise mt-4 rounded-xl border border-volt/40 bg-volt/10 p-3"
                style={{ animationDelay: `${4 * STEP_MS}ms` }}
              >
                <p className="text-xs text-slate-400">{t("court.decision")}</p>
                <p className="mt-0.5 flex items-center gap-2 text-[15px] font-semibold text-white">
                  <Gavel aria-hidden="true" className="h-4 w-4 text-volt" strokeWidth={2} />
                  {tKey(`court.disposition.${trial.disposition}`)}
                </p>
              </div>
            </Column>
          </div>

          <section className="panel p-5">
            <h2 className="text-[15px] font-medium text-white">{t("court.packet")}</h2>
            <p className="mt-1 text-xs text-slate-500">{t("court.packetHint")}</p>
            <ol className="mt-4 grid gap-2 md:grid-cols-2">
              {items.map((item) => (
                <li key={item.id} id={`evidence-${item.id}`}>
                  <button
                    type="button"
                    onClick={() => setSelected(selected === item.id ? null : item.id)}
                    className={cn(
                      "w-full rounded-lg border px-3 py-2 text-left transition-colors",
                      selected === item.id
                        ? "border-volt/60 bg-volt/10"
                        : "border-border bg-black/20 hover:border-volt/30",
                    )}
                  >
                    <span className="font-mono text-xs text-volt">{item.id}</span>{" "}
                    <span className="text-xs text-slate-500">{item.section}</span>
                    <p className="mt-0.5 text-sm text-slate-200">{item.summary}</p>
                  </button>
                </li>
              ))}
            </ol>
            {selectedItem ? (
              <pre className="mt-4 max-h-80 overflow-auto rounded-lg border border-border bg-black/40 p-3 font-mono text-[11px] leading-relaxed text-slate-300">
                {JSON.stringify(selectedItem.data, null, 2)}
              </pre>
            ) : null}
          </section>
        </div>
      )}
    </AppShell>
  );
}
