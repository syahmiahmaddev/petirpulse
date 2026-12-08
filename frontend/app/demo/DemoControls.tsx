"use client";

/**
 * Clock, scenario and link controls for the /demo panel (FR-UI-06, FR-SIM-08).
 *
 * Each button owns its own `useAction`, so a failing "Drop link" leaves the
 * clock buttons usable and the panel does not become one dead grid after a
 * single 403. Results are reported per button, under the row that produced it.
 */

import { useState } from "react";

import {
  getSimState,
  postSimClock,
  postSimLink,
  postSimReset,
  postSimScenario,
} from "@/lib/api";
import type { LinkState } from "@/lib/types";
import { tt, useAction, usePolled } from "./demo-ui";
import type { Action } from "./demo-ui";

/** Every scenario YAML the simulator ships, in the order the demo script uses them. */
export const SCENARIOS = [
  "hot_afternoon",
  "startup_during_storm",
  "sensor_flatline",
  "link_down",
  "storm_multi_surge",
  "drift_after_storm",
  "wide_time_left",
  "low_confidence",
  "untrusted_during_anomaly",
  "mark_fixed",
  "llm_unavailable",
] as const;

export const STORM_SCENARIO = "storm_multi_surge";

/** Nodes the simulator maps onto real assets; the dropdown only offers these. */
export const NODES = ["node-ch1", "node-pu1", "node-pu2", "node-sb1"] as const;

const BUTTON =
  "rounded-lg border px-3 py-1.5 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50";
const BUTTON_IDLE = "border-slate-700 bg-slate-800 text-slate-100 hover:bg-slate-700";
const BUTTON_PRIMARY = "border-amber-500/60 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25";

function fmtTime(value: string | undefined): string {
  if (value === undefined || value === "") return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

/** A button's own outcome, rendered directly beneath it. */
function ActionNote({ action, okText }: { action: Action; okText: string }) {
  const { state } = action;
  if (state.phase === "pending") return <p className="text-xs text-slate-400">Working…</p>;
  if (state.phase === "ok") return <p className="text-xs text-emerald-300">✓ {okText}</p>;
  if (state.phase === "error") {
    return (
      <p className="text-xs text-rose-300" role="alert">
        ▲ {state.message}
      </p>
    );
  }
  return null;
}

export function ClockPanel() {
  const polled = usePolled(getSimState, 2_000);
  const play = useAction();
  const pause = useAction();
  const forward = useAction();
  const reset = useAction();

  const clock = polled.data?.clock;

  return (
    <section className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/60 p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400">
          {tt("label.simulated")} clock
        </h2>
        {clock ? (
          <p className="text-xs tabular-nums text-slate-500">
            day {clock.day} of {clock.of_days} · {clock.progress_pct.toFixed(1)}%
          </p>
        ) : null}
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div>
          <p className="text-[11px] uppercase tracking-wide text-slate-500">Now</p>
          <p className="tabular-nums text-slate-100">{fmtTime(clock?.now)}</p>
        </div>
        <div>
          <p className="text-[11px] uppercase tracking-wide text-slate-500">Speed</p>
          <p className="tabular-nums text-slate-100">
            {clock ? `${clock.speed}×` : "—"}
          </p>
        </div>
        <div>
          <p className="text-[11px] uppercase tracking-wide text-slate-500">Playing</p>
          <p className="text-slate-100">
            {clock ? (clock.playing ? "▶ running" : "❚❚ paused") : "—"}
          </p>
        </div>
        <div>
          <p className="text-[11px] uppercase tracking-wide text-slate-500">Scenario</p>
          <p className="truncate text-slate-100" title={polled.data?.scenario ?? undefined}>
            {polled.data?.scenario ?? "—"}
          </p>
        </div>
      </div>

      {polled.error ? (
        <p className="text-xs text-rose-300" role="alert">
          ▲ {polled.error} — values above may be stale.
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
            {play.pending ? "Playing…" : "▶ Play"}
          </button>
          <ActionNote action={play} okText="Clock running" />
        </div>

        <div className="space-y-1">
          <button
            type="button"
            disabled={pause.pending}
            onClick={() => void pause.run(() => postSimClock({ action: "pause" }))}
            className={`${BUTTON} ${BUTTON_IDLE} w-full`}
          >
            {pause.pending ? "Pausing…" : "❚❚ Pause"}
          </button>
          <ActionNote action={pause} okText="Clock paused" />
        </div>

        <div className="space-y-1">
          <button
            type="button"
            disabled={forward.pending}
            onClick={() =>
              void forward.run(() => postSimClock({ action: "fast_forward", days: 14 }))
            }
            className={`${BUTTON} ${BUTTON_IDLE} w-full`}
          >
            {forward.pending ? "Jumping…" : "⏩ Fast-forward +14 days"}
          </button>
          <ActionNote action={forward} okText="Jumped 14 days" />
        </div>

        <div className="space-y-1">
          <button
            type="button"
            disabled={reset.pending}
            onClick={() => void reset.run(() => postSimReset())}
            className={`${BUTTON} ${BUTTON_IDLE} w-full`}
          >
            {reset.pending ? "Resetting…" : "⟲ Reset"}
          </button>
          <ActionNote action={reset} okText="Simulator reset" />
        </div>
      </div>
    </section>
  );
}

export function ScenarioPanel() {
  const [name, setName] = useState<string>(SCENARIOS[0]);
  const start = useAction();
  const shortcut = useAction();

  return (
    <section className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/60 p-5">
      <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400">
        {tt("label.simulated")} scenarios
      </h2>

      <div className="flex flex-wrap items-center gap-3">
        <label htmlFor="scenario" className="text-sm text-slate-300">
          Scenario
        </label>
        <select
          id="scenario"
          value={name}
          onChange={(event) => setName(event.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-100"
        >
          {SCENARIOS.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>

        <button
          type="button"
          disabled={start.pending}
          onClick={() => void start.run(() => postSimScenario({ name, restart_clock: true }))}
          className={`${BUTTON} ${BUTTON_IDLE}`}
        >
          {start.pending ? "Starting…" : "Start selected scenario"}
        </button>

        <button
          type="button"
          disabled={shortcut.pending}
          onClick={() =>
            void shortcut.run(() => postSimScenario({ name: STORM_SCENARIO, restart_clock: false }))
          }
          className={`${BUTTON} ${BUTTON_PRIMARY}`}
        >
          {shortcut.pending ? "Starting storm…" : "⛈ Start storm"}
        </button>
      </div>

      <ActionNote action={start} okText={`Started ${name}`} />
      <ActionNote action={shortcut} okText={`Started ${STORM_SCENARIO}`} />
    </section>
  );
}

export function LinkPanel() {
  const [node, setNode] = useState<string>(NODES[0]);
  const drop = useAction();
  const restore = useAction();
  const polled = usePolled(getSimState, 2_000);

  const current: LinkState | undefined = polled.data?.links?.[node];

  const setLink = (state: LinkState) => () => postSimLink({ node_id: node, state });

  return (
    <section className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/60 p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400">
          {tt("label.simulated")} links
        </h2>
        <p className="text-xs text-slate-500">
          {node} · {current ?? "unknown"}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <label htmlFor="node" className="text-sm text-slate-300">
          Node
        </label>
        <select
          id="node"
          value={node}
          onChange={(event) => setNode(event.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-100"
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
          {drop.pending ? "Dropping…" : `Drop link to ${node}`}
        </button>

        <button
          type="button"
          disabled={restore.pending}
          onClick={() => void restore.run(setLink("UP"))}
          className={`${BUTTON} ${BUTTON_IDLE}`}
        >
          {restore.pending ? "Restoring…" : `Restore link to ${node}`}
        </button>
      </div>

      <ActionNote action={drop} okText={`${node} set DOWN`} />
      <ActionNote action={restore} okText={`${node} set UP`} />
    </section>
  );
}
