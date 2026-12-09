"use client";

/**
 * Autopilot: the whole demo story, played by the app with captions.
 *
 * It uses the same endpoints the buttons use, in the order of the challenge's
 * sample demo: a healthy baseline, a damaging storm, gradual wear, the issue
 * ranked, SIDANG MESIN, the work order on the phone, and the ledger. Each step
 * waits for the real result (the issue really has to be raised by the edge;
 * the trial really runs), so it can be trusted as a live demo or recorded as
 * the backup video. Stop ends it between steps.
 */

import { CirclePlay, LoaderCircle, Square } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";

import {
  ApiError,
  getIssues,
  getLedger,
  getSimState,
  postSimClock,
  postSimScenario,
  postTrial,
} from "@/lib/api";
import { t, type MessageKey } from "@/lib/i18n";
import type { IssueSummary } from "@/lib/types";
import { cn } from "@/lib/utils";

const SCENARIO = "drift_after_storm";
const FOCUS_ASSET = "CH-1";
const FOCUS_GRACE_MS = 45_000;
const READ_MS = 2600;
const POLL_MS = 2000;
// The edge processes a fast-forward's backlog at its own pace (a few minutes
// for three weeks of readings on a laptop), so the wait is generous.
const ISSUE_TIMEOUT_MS = 360_000;
// Days of wear after the storm; `scripts/evaluate_detection.py --wear-days`
// reproduces a run of this length offline.
const WEAR_DAYS = 7;

const STEPS: MessageKey[] = [
  "auto.step.1",
  "auto.step.2",
  "auto.step.3",
  "auto.step.4",
  "auto.step.5",
  "auto.step.6",
  "auto.step.7",
];

class Stopped extends Error {}

export default function Autopilot() {
  const [step, setStep] = useState(-1);
  const [running, setRunning] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [trialId, setTrialId] = useState<number | null>(null);
  const stop = useRef(false);

  const wait = (ms: number) =>
    new Promise<void>((resolve, reject) => {
      const started = Date.now();
      const tick = () => {
        if (stop.current) return reject(new Stopped());
        if (Date.now() - started >= ms) return resolve();
        setTimeout(tick, 100);
      };
      tick();
    });

  const show = async (index: number) => {
    if (stop.current) throw new Stopped();
    setStep(index);
    await wait(READ_MS);
  };

  const run = async () => {
    stop.current = false;
    setRunning(true);
    setDone(false);
    setError(null);
    setNote(null);
    setTrialId(null);
    try {
      // 1. Baseline. The clock is paused for the whole run and moved only by
      // fast-forwards, so every step generates exactly the same readings each
      // time: the scenario starts on the first tick after training, the same
      // tick `scripts/_replay.py` uses, so a run is reproducible offline.
      await show(0);
      await postSimClock({ action: "pause" });
      const state = await getSimState();
      const training = state.config.training_days ?? 0;
      const perDay = (24 * 60) / state.config.interval_minutes;
      const startDay = (Math.floor(training * perDay) + 1) / perDay;
      if (state.clock.day < startDay) {
        await postSimClock({ action: "fast_forward", days: startDay - state.clock.day });
      }
      const before = new Set((await getIssues()).issues.map((issue) => issue.id));

      // 2. The storm, then 3. the wear that follows it.
      await show(1);
      await postSimScenario({ name: SCENARIO, restart_clock: false });
      await wait(READ_MS);
      await show(2);
      await postSimClock({ action: "fast_forward", days: WEAR_DAYS });

      // 4. Wait for the edge to raise the issue on the focus asset.
      await show(3);
      const waitingSince = Date.now();
      setNote(t("auto.waiting"));
      const deadline = waitingSince + ISSUE_TIMEOUT_MS;
      let issue: IssueSummary | undefined;
      while (!issue) {
        if (stop.current) throw new Stopped();
        const open = (await getIssues()).issues.filter(
          (row) => row.status !== "RESOLVED" && row.status !== "REJECTED",
        );
        const focus = open.filter((row) => row.asset_id === FOCUS_ASSET);
        issue = focus.find((row) => !before.has(row.id)) ?? focus[0];
        // The storm can wear another asset first; after a grace period any new issue will do.
        if (!issue && Date.now() - waitingSince > FOCUS_GRACE_MS) {
          issue = open.find((row) => !before.has(row.id));
        }
        if (!issue) {
          if (Date.now() > deadline) throw new Error("no new issue yet");
          setNote(`${t("auto.waiting")} ${Math.round((Date.now() - waitingSince) / 1000)} s`);
          await wait(POLL_MS);
        }
      }
      setNote(null);

      // 5. SIDANG MESIN.
      await show(4);
      const result = await postTrial(issue.id);
      setTrialId(result.trial_id);
      await wait(READ_MS);

      // 6. The work order on the phone (only when the verdict raised one).
      await show(5);
      if (result.work_order_id === null) {
        setNote(t("court.decision") + ": " + t(`court.disposition.${result.disposition}` as MessageKey));
      }
      await wait(READ_MS);

      // 7. The ledger.
      await show(6);
      await getLedger();
      setDone(true);
    } catch (caught) {
      if (!(caught instanceof Stopped)) {
        setError(
          t("auto.failed", {
            message: caught instanceof ApiError ? caught.message : String((caught as Error).message ?? caught),
          }),
        );
      }
    } finally {
      setRunning(false);
      // Leave the simulator running again, as the console found it.
      postSimClock({ action: "play" }).catch(() => undefined);
    }
  };

  return (
    <section id="autopilot" className="panel relative scroll-mt-6 overflow-hidden p-5">
      <span
        aria-hidden="true"
        className="pointer-events-none absolute -right-20 -top-24 h-56 w-56 rounded-full bg-volt/20 blur-3xl"
      />
      <div className="relative flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold tracking-tight text-white">{t("auto.title")}</h2>
          <p className="mt-1 max-w-xl text-sm text-slate-400">{t("auto.subtitle")}</p>
        </div>
        {running ? (
          <button
            type="button"
            onClick={() => {
              stop.current = true;
            }}
            className="inline-flex items-center gap-2 rounded-lg border border-border px-4 py-2 text-sm text-slate-200"
          >
            <Square aria-hidden="true" className="h-4 w-4" strokeWidth={2} />
            {t("auto.stop")}
          </button>
        ) : (
          <button
            type="button"
            onClick={() => void run()}
            className="inline-flex items-center gap-2 rounded-lg bg-volt px-4 py-2 text-sm font-semibold text-[#05070d] shadow-[0_0_28px_-8px_rgb(124_140_255/0.8)]"
          >
            <CirclePlay aria-hidden="true" className="h-4 w-4" strokeWidth={2} />
            {t("auto.start")}
          </button>
        )}
      </div>

      <ol className="relative mt-5 space-y-2">
        {STEPS.map((key, index) => {
          const state = index < step || (done && index === step) ? "done" : index === step ? "now" : "next";
          return (
            <li
              key={key}
              className={cn(
                "flex items-start gap-3 rounded-lg px-3 py-2 transition-colors",
                state === "now" && "bg-volt/10",
              )}
            >
              <span
                className={cn(
                  "mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs tabular-nums",
                  state === "done"
                    ? "bg-emerald-400/20 text-emerald-300"
                    : state === "now"
                      ? "bg-volt text-[#05070d]"
                      : "bg-white/5 text-slate-500",
                )}
              >
                {state === "now" && running ? (
                  <LoaderCircle aria-hidden="true" className="h-3.5 w-3.5 animate-spin" strokeWidth={2.5} />
                ) : (
                  index + 1
                )}
              </span>
              <span
                className={cn(
                  "text-sm",
                  state === "now" ? "text-[15px] font-medium text-white" : state === "done" ? "text-slate-300" : "text-slate-500",
                )}
              >
                {t(key)}
              </span>
            </li>
          );
        })}
      </ol>

      {note ? <p className="relative mt-3 text-sm text-slate-300">{note}</p> : null}
      {error ? (
        <p role="alert" className="relative mt-3 text-sm text-rose-300">
          {error}
        </p>
      ) : null}
      {done || trialId !== null ? (
        <div className="relative mt-4 flex flex-wrap gap-2">
          {trialId !== null ? (
            <Link href={`/trials/${trialId}`} className="rounded-lg border border-volt/40 bg-volt/10 px-3 py-1.5 text-sm text-white">
              {t("auto.openCourt")}
            </Link>
          ) : null}
          {done ? (
            <Link href="/ledger" className="rounded-lg border border-border px-3 py-1.5 text-sm text-slate-200">
              {t("auto.openLedger")}
            </Link>
          ) : null}
        </div>
      ) : null}
      {done ? <p className="relative mt-3 text-sm text-emerald-300">{t("auto.done")}</p> : null}
    </section>
  );
}
