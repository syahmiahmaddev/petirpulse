"use client";

/**
 * "What happens if a thunderstorm hits?" — one button, six observable steps.
 *
 * Starts the storm scenario on the simulator and walks the clock through it,
 * reading the real API before and after each step: the forecast and the
 * precautions it triggers, the strikes near the building, the surges and how
 * the edge classified them, the dose each asset took, the SPD life consumed and
 * the post-storm inspection list. Nothing is scripted on this page: every
 * number is the difference between two API reads, and a step that saw no
 * change says so instead of inventing one.
 */

import { CloudLightning, LoaderCircle, Zap } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";

import StormMap from "@/components/StormMap";
import {
  getAssets,
  getIssues,
  getSimState,
  getStormRecommendations,
  getStormTriage,
  getSurgeHistory,
  postSimClock,
  postSimScenario,
  postTrial,
} from "@/lib/api";
import { t, tKey } from "@/lib/i18n";
import type { AssetSummary, IssueSummary, StormTriageEntry, SurgeHistoryResponse, TrialStartResult } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Minutes before the storm at which the clock stops to show the precautions. */
const PAUSE_BEFORE_MIN = 20;
/** After the last strike: storm-end quiet period plus margin, in minutes. */
const AFTER_STORM_MIN = 150;
const POLL_MS = 1500;
const WAIT_MS = 90_000;
/** A storm that damages CH-1 and PU-1; the damage shows days later. */
const SCENARIO = "storm_damage";
/** Days run after the storm so the damage can build up and be detected. */
const DAMAGE_DAYS = 7;
/** Days the whole run needs: storm lead, storm, damage period, margin. */
const DAYS_NEEDED = 1 + DAMAGE_DAYS + 1;
const ISSUE_WAIT_MS = 180_000;
/** Reads, one poll apart, to wait for the edge to finish an earlier fast-forward. */
const SETTLE_TRIES = 40;

type StepState = "waiting" | "running" | "done";

interface Snapshot {
  assets: AssetSummary[];
  surges: SurgeHistoryResponse;
}

interface Outcome {
  precautions: string[];
  minutesBefore: number | null;
  lightning: number;
  motor: number;
  unknown: number;
  dose: { asset: AssetSummary; before: number; after: number }[];
  spd: { asset: AssetSummary; before: number | null; after: number | null; protects: string[] }[];
  triage: StormTriageEntry[];
  issues: IssueSummary[];
  trial: (TrialStartResult & { asset_id: string }) | null;
  trialError: string | null;
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function snapshot(): Promise<Snapshot> {
  const [assets, surges] = await Promise.all([getAssets(), getSurgeHistory(undefined, 1)]);
  return { assets: assets.assets, surges };
}

const STEPS = ["forecast", "strikes", "surges", "dose", "spd", "triage", "damage"] as const;

export default function ThunderSimulator() {
  const [running, setRunning] = useState(false);
  const [step, setStep] = useState(-1);
  const [outcome, setOutcome] = useState<Partial<Outcome>>({});
  const [error, setError] = useState<string | null>(null);
  const [flash, setFlash] = useState(0);
  const busy = useRef(false);

  const stateOf = (index: number): StepState =>
    index < step ? "done" : index === step ? (running ? "running" : "done") : "waiting";

  async function run() {
    if (busy.current) return;
    busy.current = true;
    setRunning(true);
    setError(null);
    setOutcome({});
    setStep(0);
    try {
      // 0. The baseline must have learned normal behaviour before the storm,
      //    and the run needs room before the simulated month ends.
      await postSimClock({ action: "pause" });
      const sim = await getSimState();
      const training = sim.config.training_days ?? 14;
      if (sim.clock.day + DAYS_NEEDED > sim.clock.of_days) {
        throw new Error(t("thunder.needReset"));
      }
      if (sim.clock.day < training) {
        await postSimClock({ action: "fast_forward", days: training - sim.clock.day + 0.05 });
      }
      // Read "before" once the edge has caught up, so earlier storms are not
      // counted as this one: wait until two reads a moment apart agree.
      let before = await snapshot();
      for (let tries = 0; tries < SETTLE_TRIES; tries += 1) {
        await wait(POLL_MS);
        const again = await snapshot();
        const same =
          JSON.stringify(again.surges.counts) === JSON.stringify(before.surges.counts) &&
          again.assets.every((asset, i) => asset.dose === before.assets[i]?.dose);
        before = again;
        if (same) break;
      }
      const issuesBefore = new Set((await getIssues()).issues.map((issue) => issue.id));

      // 1. Forecast: start the storm, stop the clock shortly before it arrives.
      await postSimScenario({ name: SCENARIO, restart_clock: false });
      const first = await getStormRecommendations();
      const until = first.forecast?.minutes_until ?? null;
      const stormEnd = first.forecast?.next_storm_end ? Date.parse(first.forecast.next_storm_end) : null;
      const stormStart = first.forecast?.next_storm_start ? Date.parse(first.forecast.next_storm_start) : null;
      if (until !== null && until > PAUSE_BEFORE_MIN) {
        await postSimClock({ action: "fast_forward", days: (until - PAUSE_BEFORE_MIN) / 1440 });
      }
      const pre = await getStormRecommendations();
      setOutcome({ precautions: pre.actions, minutesBefore: pre.forecast?.minutes_until ?? null });
      await wait(2200);

      // 2-3. The storm passes: strikes, then surges at the plant.
      setStep(1);
      setFlash((value) => value + 1);
      const stormMinutes =
        stormStart !== null && stormEnd !== null ? Math.max(0, (stormEnd - stormStart) / 60_000) : 0;
      await postSimClock({
        action: "fast_forward",
        days: (PAUSE_BEFORE_MIN + stormMinutes + AFTER_STORM_MIN) / 1440,
      });
      const startedAt = Date.now();
      let triage = await getStormTriage();
      // The edge needs a moment to catch up; wait until this storm is closed.
      // The edge needs a moment to catch up: wait until the storm the core
      // reports reaches this storm's last strike, so every surge is counted.
      const caughtUp = () =>
        triage.storm !== null &&
        stormStart !== null &&
        Date.parse(triage.storm.start) >= stormStart - 60_000 &&
        (stormEnd === null || Date.parse(triage.storm.end) >= stormEnd - 60_000);
      while (Date.now() - startedAt < WAIT_MS && !caughtUp()) {
        await wait(POLL_MS);
        triage = await getStormTriage();
      }
      setStep(2);
      const after = await snapshot();
      const delta = (key: "LIGHTNING_SURGE" | "MOTOR_STARTUP" | "UNKNOWN") =>
        (after.surges.counts[key] ?? 0) - (before.surges.counts[key] ?? 0);
      setOutcome((prev) => ({
        ...prev,
        lightning: delta("LIGHTNING_SURGE"),
        motor: delta("MOTOR_STARTUP"),
        unknown: delta("UNKNOWN"),
      }));
      await wait(1400);

      // 4-5. What the surges did to each asset and its SPD.
      setStep(3);
      const byId = new Map(before.assets.map((asset) => [asset.id, asset]));
      const dose = after.assets
        .filter((asset) => asset.type !== "spd")
        .map((asset) => ({ asset, before: byId.get(asset.id)?.dose ?? 0, after: asset.dose }));
      setOutcome((prev) => ({ ...prev, dose }));
      await wait(1400);
      setStep(4);
      // One row per SPD (several assets can share one), listing who it protects.
      const bySpd = new Map<string, { asset: AssetSummary; before: number | null; after: number | null; protects: string[] }>();
      for (const asset of after.assets) {
        if (asset.type === "spd" || asset.spd_consumed_pct === null || !asset.spd_id) continue;
        const row = bySpd.get(asset.spd_id);
        if (row) row.protects.push(asset.id);
        else
          bySpd.set(asset.spd_id, {
            asset,
            before: byId.get(asset.id)?.spd_consumed_pct ?? null,
            after: asset.spd_consumed_pct,
            protects: [asset.id],
          });
      }
      const spd = [...bySpd.values()];
      setOutcome((prev) => ({ ...prev, spd }));
      await wait(1400);

      // 6. After the storm: who to inspect first.
      setStep(5);
      setOutcome((prev) => ({ ...prev, triage: triage.assets }));
      await wait(1400);

      // 7. Days later the damage shows: the edge raises issues, SIDANG MESIN tries one.
      setStep(6);
      await postSimClock({ action: "fast_forward", days: DAMAGE_DAYS });
      const waitStart = Date.now();
      let fresh: IssueSummary[] = [];
      while (Date.now() - waitStart < ISSUE_WAIT_MS) {
        fresh = (await getIssues()).issues.filter((issue) => !issuesBefore.has(issue.id));
        // Give the edge a little longer once the first issue is in, so both show.
        if (fresh.length >= 2 || (fresh.length === 1 && Date.now() - waitStart > 30_000)) break;
        await wait(POLL_MS * 2);
      }
      setOutcome((prev) => ({ ...prev, issues: fresh }));
      if (fresh.length > 0) {
        const target = [...fresh].sort((a, b) => b.score - a.score)[0];
        try {
          const trial = await postTrial(target.id);
          setOutcome((prev) => ({ ...prev, trial: { ...trial, asset_id: target.asset_id }, trialError: null }));
        } catch (caught) {
          setOutcome((prev) => ({
            ...prev,
            trial: null,
            trialError: caught instanceof Error ? caught.message : String(caught),
          }));
        }
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setRunning(false);
      busy.current = false;
    }
  }

  const maxDose = Math.max(1, ...(outcome.dose ?? []).map((row) => row.after));

  return (
    <section id="thunder" className="panel relative scroll-mt-6 overflow-hidden p-5">
      {flash > 0 ? <div key={flash} aria-hidden="true" className="pp-lightning pointer-events-none absolute inset-0" /> : null}
      <div className="relative flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-2xl">
          <h2 className="flex items-center gap-2 text-xl font-semibold tracking-tight text-white">
            <CloudLightning aria-hidden="true" className="h-5 w-5 text-flash" strokeWidth={1.75} />
            {t("thunder.title")}
          </h2>
          <p className="mt-1 text-sm text-slate-400">{t("thunder.subtitle")}</p>
        </div>
        <button
          type="button"
          onClick={() => void run()}
          disabled={running}
          className="inline-flex items-center gap-2 rounded-xl bg-flash px-4 py-2.5 text-sm font-semibold text-[#05070d] transition-opacity disabled:opacity-60"
        >
          {running ? (
            <LoaderCircle aria-hidden="true" className="h-4 w-4 animate-spin" />
          ) : (
            <Zap aria-hidden="true" className="h-4 w-4" strokeWidth={2} />
          )}
          {running ? t("thunder.running") : step >= 0 ? t("thunder.again") : t("thunder.start")}
        </button>
      </div>

      {error ? (
        <p role="alert" className="relative mt-4 rounded-lg border border-rose-400/30 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">
          {error}
        </p>
      ) : null}

      {step >= 0 ? (
        <ol className="relative mt-5 grid gap-3 lg:grid-cols-2">
          {STEPS.map((key, index) => {
            const state = stateOf(index);
            return (
              <li
                key={key}
                className={cn(
                  "rounded-xl border p-4 transition-colors",
                  state === "waiting" ? "border-border opacity-50" : "border-border bg-black/20",
                  state === "running" && "border-flash/50",
                )}
              >
                <p className="flex items-center gap-2 text-sm font-medium text-white">
                  <span
                    className={cn(
                      "flex h-5 w-5 items-center justify-center rounded-full font-mono text-[11px]",
                      state === "done" ? "bg-emerald-400/20 text-emerald-300" : "bg-white/10 text-slate-300",
                    )}
                  >
                    {index + 1}
                  </span>
                  {t(`thunder.step.${key}` as "thunder.step.forecast")}
                  {state === "running" ? (
                    <LoaderCircle aria-hidden="true" className="h-3.5 w-3.5 animate-spin text-flash" />
                  ) : null}
                </p>
                <p className="mt-1 text-xs text-slate-500">{t(`thunder.why.${key}` as "thunder.why.forecast")}</p>
                {state !== "waiting" ? <StepBody step={key} outcome={outcome} maxDose={maxDose} /> : null}
              </li>
            );
          })}
        </ol>
      ) : null}

      {step >= 1 ? (
        <div className="relative mt-4">
          <StormMap />
        </div>
      ) : null}

    </section>
  );
}

function StepBody({
  step,
  outcome,
  maxDose,
}: {
  step: (typeof STEPS)[number];
  outcome: Partial<Outcome>;
  maxDose: number;
}) {
  const body = "mt-3 text-sm text-slate-200";
  switch (step) {
    case "forecast":
      if (outcome.precautions === undefined) return null;
      return outcome.precautions.length === 0 ? (
        <p className={body}>{t("thunder.noPrecautions")}</p>
      ) : (
        <div className={body}>
          {outcome.minutesBefore !== null && outcome.minutesBefore !== undefined ? (
            <p className="text-xs text-amber-200">
              {t("thunder.minutes", { min: Math.round(outcome.minutesBefore) })}
            </p>
          ) : null}
          <ul className="mt-1.5 space-y-1">
            {outcome.precautions.map((line) => (
              <li key={line} className="flex gap-2">
                <span aria-hidden="true" className="text-flash">
                  •
                </span>
                {line}
              </li>
            ))}
          </ul>
        </div>
      );
    case "strikes":
      return <p className={body}>{t("thunder.strikesBody")}</p>;
    case "surges":
      if (outcome.lightning === undefined) return null;
      return (
        <p className={body}>
          {t("thunder.surgesBody", {
            lightning: outcome.lightning,
            motor: outcome.motor ?? 0,
            unknown: outcome.unknown ?? 0,
          })}
        </p>
      );
    case "dose":
      if (!outcome.dose) return null;
      return (
        <ul className="mt-3 space-y-2">
          {outcome.dose.map(({ asset, before, after }) => (
            <li key={asset.id} className="text-xs">
              <div className="flex justify-between text-slate-300">
                <span className="font-mono">{asset.id}</span>
                <span className="tabular-nums">
                  {before.toFixed(1)} → {after.toFixed(1)}
                  {after > before ? <span className="ml-1 text-flash">+{(after - before).toFixed(1)}</span> : null}
                </span>
              </div>
              <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
                <div className="relative h-full" style={{ width: `${(after / maxDose) * 100}%` }}>
                  <div className="absolute inset-y-0 left-0 rounded-full bg-slate-500" style={{ width: `${after > 0 ? (before / after) * 100 : 0}%` }} />
                  <div className="absolute inset-y-0 right-0 rounded-full bg-flash" style={{ width: `${after > 0 ? ((after - before) / after) * 100 : 0}%` }} />
                </div>
              </div>
            </li>
          ))}
          <li className="text-[11px] text-slate-500">{t("thunder.doseNote")}</li>
        </ul>
      );
    case "spd":
      if (!outcome.spd) return null;
      return outcome.spd.length === 0 ? (
        <p className={body}>{t("thunder.noSpd")}</p>
      ) : (
        <ul className="mt-3 space-y-1 text-xs text-slate-300">
          {outcome.spd.map(({ asset, before, after, protects }) => (
            <li key={asset.spd_id ?? asset.id} className="flex justify-between gap-2">
              <span>
                <span className="font-mono">{asset.spd_id}</span>{" "}
                <span className="text-slate-500">{t("thunder.protects", { assets: protects.join(", ") })}</span>
              </span>
              <span className="tabular-nums">
                {/* The dose model can run past 100%: past that point the SPD is spent. */}
                {before === null ? "—" : `${Math.min(100, before).toFixed(0)}%`} →{" "}
                {after === null ? "—" : `${Math.min(100, after).toFixed(0)}%`}{" "}
                <span
                  className={cn(
                    "ml-1 rounded-full px-1.5",
                    asset.spd_status === "CRITICAL"
                      ? "bg-rose-500/20 text-rose-200"
                      : asset.spd_status === "WARNING"
                        ? "bg-amber-400/20 text-amber-200"
                        : "bg-emerald-400/15 text-emerald-300",
                  )}
                >
                  {asset.spd_status}
                </span>
              </span>
            </li>
          ))}
        </ul>
      );
    case "damage":
      if (!outcome.issues) return null;
      return outcome.issues.length === 0 ? (
        <p className={body}>{t("thunder.noDamage")}</p>
      ) : (
        <div className="mt-3 space-y-3 text-sm">
          <ul className="space-y-1">
            {outcome.issues.map((issue) => (
              <li key={issue.id} className="flex justify-between gap-2">
                <Link href={`/assets/${encodeURIComponent(issue.asset_id)}`} className="text-slate-100 hover:text-white">
                  <span className="font-mono">{issue.asset_id}</span> {t("thunder.issueKind", { kind: tKey(`kind.${issue.kind}`) })}
                </Link>
                <span className="text-xs tabular-nums text-slate-400">
                  {t("thunder.issueScore", { score: issue.score.toFixed(2) })}
                </span>
              </li>
            ))}
          </ul>
          {outcome.trial ? (
            <div className="rounded-lg border border-volt/30 bg-volt/10 p-3">
              <p className="text-slate-100">
                {t("thunder.trialDone", {
                  asset: outcome.trial.asset_id,
                  cause: outcome.trial.verdict ? tKey(`cause.${outcome.trial.verdict.cause}`) : "—",
                  disposition: tKey(`court.disposition.${outcome.trial.disposition}`),
                })}
              </p>
              <Link
                href={`/trials/${outcome.trial.trial_id}`}
                className="mt-2 inline-flex rounded-lg bg-volt px-3 py-1.5 text-xs font-semibold text-[#05070d]"
              >
                {t("thunder.openTrial")}
              </Link>
            </div>
          ) : outcome.trialError ? (
            <p className="text-amber-200">{outcome.trialError}</p>
          ) : null}
        </div>
      );
    case "triage":
      if (!outcome.triage) return null;
      return outcome.triage.length === 0 ? (
        <p className={body}>{t("thunder.noTriage")}</p>
      ) : (
        <ol className="mt-3 space-y-1.5 text-sm">
          {outcome.triage.map((row, index) => (
            <li key={row.asset_id} className="flex items-center justify-between gap-2">
              <Link href={`/assets/${encodeURIComponent(row.asset_id)}`} className="text-slate-100 hover:text-white">
                <span className="mr-2 font-mono text-xs text-slate-500">{index + 1}</span>
                <span className="font-mono">{row.asset_id}</span>
              </Link>
              <span className="text-xs tabular-nums text-slate-400">{t("thunder.stormDose", { dose: row.dose.toFixed(1) })}</span>
            </li>
          ))}
        </ol>
      );
  }
}
