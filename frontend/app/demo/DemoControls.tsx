"use client";

/**
 * Clock, scenario, fault and link controls for the /demo panel (FR-UI-06, FR-SIM-08).
 *
 * Each button owns its own `useAction`, so a failing "Drop link" leaves the clock
 * buttons usable and the panel does not become one dead grid after a single 403.
 * Results are reported per button, under the row that produced it.
 *
 * Polling is deliberately slow. The simulator-control endpoints are rate limited
 * to 30 requests a minute per caller (TR-SEC-04) and *every* route under
 * `/api/sim/*` shares that budget — including the read-only `GET /state`. An
 * earlier revision polled every 2 s, which is exactly 30 requests a minute and
 * therefore consumed the whole budget on its own, so the first button press of a
 * demo would fail with 429. The panel now polls every 10 s and leaves the budget
 * to the actions.
 */

import { useState } from "react";
import { CloudLightning, FastForward, Pause, Play, RotateCcw, Unplug, Wifi, Zap } from "lucide-react";

import { ProvenanceTag } from "@/components/StatusBadge";
import {
  getSimState,
  postSimClock,
  postSimLink,
  postSimReset,
  postSimScenario,
} from "@/lib/api";
import { t } from "@/lib/i18n";
import type { LinkState } from "@/lib/types";
import { useAction, usePolled } from "./demo-ui";
import type { Action } from "./demo-ui";

/**
 * Every scenario YAML the simulator ships, in the order the demo script uses them.
 *
 * `faults` lists the fault kinds each scenario injects, read from the YAML. The
 * simulator has no free-form fault endpoint: TDD §7.1 documents
 * `POST /api/sim/scenario` as "start a scenario **or inject a fault**", so
 * injecting a fault means starting the scenario that carries it. The fault
 * control below therefore offers those scenarios and says which fault each one
 * injects, rather than pretending to inject an arbitrary fault.
 */
export const SCENARIOS = [
  { name: "hot_afternoon", faults: [] },
  { name: "startup_during_storm", faults: [] },
  { name: "sensor_flatline", faults: ["sensor_flatline"] },
  { name: "link_down", faults: ["link_down"] },
  { name: "storm_multi_surge", faults: [] },
  { name: "drift_after_storm", faults: ["chiller_fouling", "drive_degradation"] },
  { name: "wide_time_left", faults: ["pump_bearing_wear"] },
  { name: "low_confidence", faults: ["sensor_flatline", "chiller_fouling"] },
  { name: "untrusted_during_anomaly", faults: ["pump_bearing_wear", "sensor_missing"] },
  { name: "mark_fixed", faults: ["chiller_fouling"] },
  { name: "llm_unavailable", faults: ["chiller_fouling"] },
] as const;

export const STORM_SCENARIO = "storm_multi_surge";

/** Scenarios that actually inject a fault, for the inject-fault control. */
export const FAULT_SCENARIOS = SCENARIOS.filter((scenario) => scenario.faults.length > 0);

/** Nodes the simulator maps onto real assets; the dropdown only offers these. */
export const NODES = ["node-ch1", "node-pu1", "node-pu2", "node-sb1"] as const;

/** Slow enough to leave the 30 req/min budget to the buttons (TR-SEC-04). */
const POLL_MS = 10_000;

const BUTTON =
  "inline-flex items-center justify-center gap-2 rounded-lg border px-3.5 py-2 text-sm font-medium transition-all duration-150 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50";
const BUTTON_IDLE =
  "border-border bg-white/[0.04] text-slate-100 hover:border-volt/40 hover:bg-volt/10";
const BUTTON_PRIMARY =
  "border-amber-400/50 bg-amber-400/15 text-amber-100 shadow-[0_0_24px_-8px_rgb(251_191_36/0.6)] hover:bg-amber-400/25";
const BUTTON_VOLT =
  "border-volt/50 bg-volt/90 text-[#05070d] shadow-[0_0_28px_-8px_rgb(124_140_255/0.8)] hover:bg-volt";
const SELECT =
  "rounded-lg border border-border bg-white/[0.04] px-3 py-2 text-sm text-slate-100 hover:border-volt/40";

function fmtTime(value: string | undefined): string {
  if (value === undefined || value === "") return t("common.dash");
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return `${parsed.toISOString().replace("T", " ").slice(0, 19)} UTC`;
}

/** A button's own outcome, rendered directly beneath it. */
function ActionNote({ action, okText }: { action: Action; okText: string }) {
  const { state } = action;
  if (state.phase === "pending") {
    return <p className="text-xs text-slate-400">{t("demo.working")}</p>;
  }
  if (state.phase === "ok") {
    return (
      <p className="text-xs text-emerald-300">
        <span aria-hidden="true">✓ </span>
        {okText}
      </p>
    );
  }
  if (state.phase === "error") {
    return (
      <p className="text-xs text-rose-300" role="alert">
        <span aria-hidden="true">▲ </span>
        {state.message}
      </p>
    );
  }
  return null;
}

export function ClockPanel() {
  const polled = usePolled(getSimState, POLL_MS);
  const play = useAction();
  const pause = useAction();
  const forward = useAction();
  const reset = useAction();

  const clock = polled.data?.clock;

  return (
    <section className="space-y-3 panel p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex items-center gap-2">
          <h2 className="text-[15px] font-medium tracking-tight text-white">
            {t("demo.clock")}
          </h2>
          <ProvenanceTag kind="simulated" />
        </div>
        {clock ? (
          <p className="text-xs tabular-nums text-slate-500">
            {t("demo.clock.day", {
              day: clock.day.toFixed(1),
              of: clock.of_days,
            })}{" "}
            · {clock.progress_pct.toFixed(1)}%
          </p>
        ) : null}
      </div>

      <div className="grid grid-cols-2 gap-3 rounded-xl border border-border bg-black/20 p-4 sm:grid-cols-4">
        <div>
          <p className="text-xs text-slate-500">
            {t("demo.clock.now")}
          </p>
          <p className="mt-0.5 text-[15px] tabular-nums text-slate-100">{fmtTime(clock?.now)}</p>
        </div>
        <div>
          <p className="text-xs text-slate-500">
            {t("demo.clock.speed")}
          </p>
          <p className="mt-0.5 text-[15px] tabular-nums text-slate-100">
            {clock ? `${clock.speed_hours_per_second}×` : t("common.dash")}
          </p>
        </div>
        <div>
          <p className="text-xs text-slate-500">
            {t("demo.clock.playing")}
          </p>
          <p className="mt-0.5 text-[15px] text-slate-100">
            {clock ? (
              clock.playing ? (
                <>
                  <span aria-hidden="true">▶ </span>running
                </>
              ) : (
                <>
                  <span aria-hidden="true">❚❚ </span>paused
                </>
              )
            ) : (
              t("common.dash")
            )}
          </p>
        </div>
        <div>
          <p className="text-xs text-slate-500">
            {t("demo.clock.scenario")}
          </p>
          <p className="mt-0.5 truncate font-mono text-[15px] text-slate-100" title={polled.data?.scenario.name ?? undefined}>
            {polled.data?.scenario.name ?? t("common.dash")}
          </p>
        </div>
      </div>

      {polled.error ? (
        <p className="text-xs text-rose-300" role="alert">
          <span aria-hidden="true">▲ </span>
          {polled.error} — {t("demo.stale")}
        </p>
      ) : null}

      <div className="grid gap-3 sm:grid-cols-4">
        <div className="space-y-1">
          <button
            type="button"
            disabled={play.pending}
            onClick={() => void play.run(() => postSimClock({ action: "play" }))}
            className={`${BUTTON} ${BUTTON_IDLE} w-full`}
          >
            <Play aria-hidden="true" className="h-4 w-4" strokeWidth={2} />
            {t("demo.play")}
          </button>
          <ActionNote action={play} okText={t("demo.ok")} />
        </div>

        <div className="space-y-1">
          <button
            type="button"
            disabled={pause.pending}
            onClick={() => void pause.run(() => postSimClock({ action: "pause" }))}
            className={`${BUTTON} ${BUTTON_IDLE} w-full`}
          >
            <Pause aria-hidden="true" className="h-4 w-4" strokeWidth={2} />
            {t("demo.pause")}
          </button>
          <ActionNote action={pause} okText={t("demo.ok")} />
        </div>

        <div className="space-y-1">
          <button
            type="button"
            disabled={forward.pending}
            onClick={() =>
              void forward.run(() => postSimClock({ action: "fast_forward", days: 14 }))
            }
            className={`${BUTTON} ${BUTTON_VOLT} w-full`}
          >
            <FastForward aria-hidden="true" className="h-4 w-4" strokeWidth={2} />
            {t("demo.fastForward")}
          </button>
          <ActionNote action={forward} okText={t("demo.ok")} />
        </div>

        <div className="space-y-1">
          <button
            type="button"
            disabled={reset.pending}
            onClick={() => void reset.run(() => postSimReset())}
            className={`${BUTTON} ${BUTTON_IDLE} w-full`}
          >
            <RotateCcw aria-hidden="true" className="h-4 w-4" strokeWidth={2} />
            {t("demo.reset")}
          </button>
          <ActionNote action={reset} okText={t("demo.ok")} />
        </div>
      </div>
    </section>
  );
}

/**
 * Start a scenario where the edge can actually see it.
 *
 * The edge learns "normal" from the first `training_days` of data. A fault that
 * starts inside that window is learned as normal and never flagged, and an
 * earlier revision also rewound the clock (`restart_clock: true`), which put
 * every fault there and stalled the stream until the clock caught up. Now the
 * clock only moves forward: if it is still inside training, it is fast-forwarded
 * to the end of training first, then the scenario starts from the current time.
 */
async function startAfterTraining(name: string) {
  const state = await getSimState();
  const training = state.config.training_days;
  if (training !== undefined && state.clock.day < training) {
    await postSimClock({ action: "fast_forward", days: training - state.clock.day + 0.05 });
  }
  return postSimScenario({ name, restart_clock: false });
}

export function ScenarioPanel() {
  const [name, setName] = useState<string>(SCENARIOS[0].name);
  const start = useAction();
  const shortcut = useAction();

  return (
    <section className="space-y-4 panel p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <h2 className="text-[15px] font-medium tracking-tight text-white">
            {t("demo.scenarios")}
          </h2>
          <ProvenanceTag kind="simulated" />
        </div>
        <button
          type="button"
          disabled={shortcut.pending}
          onClick={() =>
            void shortcut.run(() =>
              postSimScenario({ name: STORM_SCENARIO, restart_clock: false }),
            )
          }
          className={`${BUTTON} ${BUTTON_PRIMARY}`}
        >
          <CloudLightning aria-hidden="true" className="h-4 w-4" strokeWidth={1.75} />
          {t("demo.storm.start")}
        </button>
      </div>

      <fieldset>
        <legend className="sr-only">{t("demo.scenario.select")}</legend>
        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          {SCENARIOS.map((option) => {
            const selected = option.name === name;
            return (
              <label
                key={option.name}
                className={`flex cursor-pointer flex-col gap-0.5 rounded-lg border px-3 py-2.5 transition-colors ${
                  selected
                    ? "border-volt/60 bg-volt/10"
                    : "border-border bg-white/[0.02] hover:border-volt/30"
                }`}
              >
                <input
                  type="radio"
                  name="scenario"
                  value={option.name}
                  checked={selected}
                  onChange={() => setName(option.name)}
                  className="sr-only"
                />
                <span className={`font-mono text-[13px] ${selected ? "text-white" : "text-slate-300"}`}>
                  {option.name}
                </span>
                <span className="text-xs text-slate-500">
                  {option.faults.length > 0 ? option.faults.join(", ") : "No fault injected"}
                </span>
              </label>
            );
          })}
        </div>
      </fieldset>

      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          disabled={start.pending}
          onClick={() => void start.run(() => startAfterTraining(name))}
          className={`${BUTTON} ${BUTTON_VOLT}`}
        >
          <Play aria-hidden="true" className="h-4 w-4" strokeWidth={2} />
          {t("demo.scenario.start")}: <span className="font-mono">{name}</span>
        </button>
      </div>

      <p className="text-xs text-slate-500">{t("demo.scenario.trainingHint")}</p>

      <ActionNote action={start} okText={`${t("demo.ok")}: ${name}`} />
      <ActionNote action={shortcut} okText={`${t("demo.ok")}: ${STORM_SCENARIO}`} />
    </section>
  );
}

/**
 * Inject a fault (FR-UI-06).
 *
 * There is no free-form fault endpoint on the simulator, so this starts the
 * scenario that carries the chosen fault and names the fault kinds it injects.
 * The label says so, rather than implying an arbitrary fault can be injected.
 */
export function FaultPanel() {
  const [name, setName] = useState<string>(FAULT_SCENARIOS[0].name);
  const inject = useAction();
  const selected = FAULT_SCENARIOS.find((scenario) => scenario.name === name);

  return (
    <section className="space-y-3 panel p-5">
      <div className="flex items-center gap-2">
        <h2 className="text-[15px] font-medium tracking-tight text-white">
          {t("demo.fault.title")}
        </h2>
        <ProvenanceTag kind="simulated" />
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <label htmlFor="fault" className="text-sm text-slate-300">
          {t("demo.fault.select")}
        </label>
        <select
          id="fault"
          value={name}
          onChange={(event) => setName(event.target.value)}
          className={SELECT}
        >
          {FAULT_SCENARIOS.map((option) => (
            <option key={option.name} value={option.name}>
              {option.name} — {option.faults.join(", ")}
            </option>
          ))}
        </select>

        <button
          type="button"
          disabled={inject.pending}
          onClick={() => void inject.run(() => postSimScenario({ name, restart_clock: false }))}
          className={`${BUTTON} ${BUTTON_PRIMARY}`}
        >
          <Zap aria-hidden="true" className="h-4 w-4" strokeWidth={2} />
          {t("demo.fault.inject")}
        </button>
      </div>

      <p className="text-xs text-slate-500">
        {t("demo.fault.hint")}
        {selected ? ` Injects: ${selected.faults.join(", ")}.` : ""}
      </p>

      <ActionNote action={inject} okText={`${t("demo.ok")}: ${name}`} />
    </section>
  );
}

export function LinkPanel() {
  const [node, setNode] = useState<string>(NODES[0]);
  const drop = useAction();
  const restore = useAction();
  const polled = usePolled(getSimState, POLL_MS);

  const current: LinkState | undefined = polled.data?.links?.[node]?.state;

  const setLink = (state: LinkState) => () => postSimLink({ node_id: node, state });

  return (
    <section className="space-y-3 panel p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex items-center gap-2">
          <h2 className="text-[15px] font-medium tracking-tight text-white">
            {t("demo.links")}
          </h2>
          <ProvenanceTag kind="simulated" />
        </div>
        <p className="text-xs text-slate-500">
          {node} · {t("demo.link.state")} {current ?? t("status.unknown")}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <label htmlFor="node" className="text-sm text-slate-300">
          {t("demo.link.node")}
        </label>
        <select
          id="node"
          value={node}
          onChange={(event) => setNode(event.target.value)}
          className={SELECT}
        >
          {NODES.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>

        <button
          type="button"
          disabled={drop.pending}
          onClick={() => void drop.run(setLink("DOWN"))}
          className={`${BUTTON} ${BUTTON_IDLE}`}
        >
          <Unplug aria-hidden="true" className="h-4 w-4" strokeWidth={1.75} />
          {t("demo.link.drop")}
        </button>

        <button
          type="button"
          disabled={restore.pending}
          onClick={() => void restore.run(setLink("UP"))}
          className={`${BUTTON} ${BUTTON_IDLE}`}
        >
          <Wifi aria-hidden="true" className="h-4 w-4" strokeWidth={1.75} />
          {t("demo.link.restore")}
        </button>
      </div>

      <ActionNote action={drop} okText={`${node} DOWN`} />
      <ActionNote action={restore} okText={`${node} UP`} />
    </section>
  );
}
