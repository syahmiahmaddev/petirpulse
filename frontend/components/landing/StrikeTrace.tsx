"use client";

/**
 * The hero's one moving piece: a chiller power trace that a lightning strike
 * cuts through, and the dose and SPD meters that answer it.
 *
 * It explains the product in one loop. The trace scrolls at normal load, a bolt
 * lands, the trace spikes, the surge is classified as lightning, and CH-1's dose
 * and SPD-1's used life step up. After five strikes the loop starts again.
 *
 * Everything here is illustrative and labelled "Simulated"; it fetches nothing.
 * The waveform is generated from a fixed formula, not `Math.random()`, so the
 * server and client render the same SVG and hydration stays clean. With
 * `prefers-reduced-motion` the loop does not run and the panel shows a single
 * settled frame after a strike.
 */

import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { useEffect, useMemo, useState } from "react";

import { t } from "@/lib/i18n";

const W = 640;
const H = 220;
const BASE_Y = 140;
const IMPACT_X = 420;
const STEP_MS = 4200;
const DOSE_STEP = 6;
const SPD_START = 54;
const SPD_STEP = 5;
const MAX_STRIKES = 5;

type Phase = "idle" | "strike" | "classified";

/** A believable load curve: two slow harmonics plus a little ripple. */
function tracePath(width: number): string {
  const points: string[] = [];
  for (let x = 0; x <= width; x += 8) {
    const y =
      BASE_Y +
      Math.sin(x / 47) * 9 +
      Math.sin(x / 13.7) * 3.2 +
      Math.sin(x / 5.3) * 1.1;
    points.push(`${x === 0 ? "M" : "L"}${x},${y.toFixed(1)}`);
  }
  return points.join(" ");
}

/** A jagged bolt from the top edge down to the trace at the impact point. */
const BOLT = `M${IMPACT_X + 26},0 L${IMPACT_X + 8},38 L${IMPACT_X + 22},44 L${IMPACT_X - 6},86 L${IMPACT_X + 10},92 L${IMPACT_X - 10},${BASE_Y - 6}`;
const BRANCH = `M${IMPACT_X + 8},38 L${IMPACT_X - 18},58 L${IMPACT_X - 30},80`;

export default function StrikeTrace() {
  const reduce = useReducedMotion();
  const [phase, setPhase] = useState<Phase>("idle");
  const [strikes, setStrikes] = useState(0);

  // One full trace pattern is drawn twice and slid by its own width, so the
  // scroll loops without a seam.
  const path = useMemo(() => tracePath(W * 2), []);

  useEffect(() => {
    if (reduce) {
      setPhase("classified");
      setStrikes(2);
      return;
    }
    const timers: ReturnType<typeof setTimeout>[] = [];
    const cycle = () => {
      setPhase("idle");
      timers.push(
        setTimeout(() => {
          setPhase("strike");
          setStrikes((count) => (count >= MAX_STRIKES ? 1 : count + 1));
        }, 1400),
      );
      timers.push(setTimeout(() => setPhase("classified"), 2100));
    };
    cycle();
    const interval = setInterval(cycle, STEP_MS);
    return () => {
      clearInterval(interval);
      timers.forEach(clearTimeout);
    };
  }, [reduce]);

  const dose = strikes * DOSE_STEP;
  const spd = SPD_START + strikes * SPD_STEP;
  const spdTone = spd >= 85 ? "bg-rose-400" : spd >= 70 ? "bg-amber-400" : "bg-emerald-400";

  const status =
    phase === "idle"
      ? t("landing.trace.idle")
      : phase === "strike"
        ? t("landing.trace.strike")
        : t("landing.trace.classified");

  return (
    <figure className="panel relative overflow-hidden p-0" aria-label={t("landing.trace.title")}>
      <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-3.5">
        <div className="flex items-center gap-2.5">
          <span
            aria-hidden="true"
            className="h-1.5 w-1.5 rounded-full bg-emerald-400 text-emerald-400 animate-pulse-dot"
          />
          <span className="text-sm font-medium text-white">{t("landing.trace.title")}</span>
        </div>
        <span className="rounded-full border border-amber-400/40 bg-amber-400/10 px-2 py-0.5 text-[11px] font-medium text-amber-200">
          {t("label.simulated")}
        </span>
      </div>

      <div className="relative">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="block h-auto w-full"
          role="img"
          aria-label={status}
        >
          <defs>
            <linearGradient id="st-trace" x1="0" x2="1">
              <stop offset="0" stopColor="#38bdf8" stopOpacity="0" />
              <stop offset="0.25" stopColor="#38bdf8" />
              <stop offset="1" stopColor="#7c8cff" />
            </linearGradient>
            <radialGradient id="st-glow">
              <stop offset="0" stopColor="#eef1ff" stopOpacity="0.9" />
              <stop offset="1" stopColor="#7c8cff" stopOpacity="0" />
            </radialGradient>
            <filter id="st-blur" x="-50%" y="-50%" width="200%" height="200%">
              <feGaussianBlur stdDeviation="4" />
            </filter>
          </defs>

          {/* Plant-room grid. */}
          {Array.from({ length: 6 }, (_, i) => (
            <line
              key={`h${i}`}
              x1="0"
              x2={W}
              y1={i * 40 + 20}
              y2={i * 40 + 20}
              stroke="rgb(124 140 255 / 0.07)"
            />
          ))}
          {/* Expected band: the trace stays inside it until the strike. */}
          <rect x="0" y={BASE_Y - 18} width={W} height="36" fill="rgb(124 140 255 / 0.06)" />

          <motion.g
            animate={reduce ? undefined : { x: [0, -W] }}
            transition={{ duration: 9, ease: "linear", repeat: Infinity }}
          >
            <path d={path} fill="none" stroke="url(#st-trace)" strokeWidth="2.2" />
          </motion.g>

          {/* The surge spike at the impact point. */}
          <AnimatePresence>
            {phase !== "idle" ? (
              <motion.path
                key={`spike-${strikes}`}
                d={`M${IMPACT_X - 14},${BASE_Y} L${IMPACT_X - 4},${BASE_Y - 6} L${IMPACT_X},${BASE_Y - 92} L${IMPACT_X + 5},${BASE_Y + 26} L${IMPACT_X + 14},${BASE_Y}`}
                fill="none"
                stroke="#eef1ff"
                strokeWidth="2"
                strokeLinejoin="round"
                style={{ transformBox: "fill-box", transformOrigin: "50% 100%" }}
                initial={{ opacity: 0, scaleY: 0.2 }}
                animate={{ opacity: phase === "classified" ? 0.35 : 1, scaleY: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.25 }}
              />
            ) : null}
          </AnimatePresence>

          {/* The bolt and its flash. */}
          <AnimatePresence>
            {phase === "strike" ? (
              <motion.g
                key={`bolt-${strikes}`}
                initial={{ opacity: 0 }}
                animate={{ opacity: [0, 1, 0.4, 1, 0] }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.7, times: [0, 0.1, 0.25, 0.4, 1] }}
              >
                <circle cx={IMPACT_X} cy={BASE_Y - 6} r="60" fill="url(#st-glow)" />
                <path d={BOLT} fill="none" stroke="#7c8cff" strokeWidth="8" filter="url(#st-blur)" />
                <path d={BOLT} fill="none" stroke="#eef1ff" strokeWidth="2.4" strokeLinejoin="round" />
                <path d={BRANCH} fill="none" stroke="#eef1ff" strokeOpacity="0.6" strokeWidth="1.2" />
              </motion.g>
            ) : null}
          </AnimatePresence>

          {/* Ripple where the surge enters the switchboard. */}
          <AnimatePresence>
            {phase === "strike" ? (
              <motion.circle
                key={`ripple-${strikes}`}
                cx={IMPACT_X}
                cy={BASE_Y}
                fill="none"
                stroke="#7c8cff"
                initial={{ r: 4, opacity: 0.9, strokeWidth: 2 }}
                animate={{ r: 46, opacity: 0, strokeWidth: 0.5 }}
                transition={{ duration: 0.9, ease: "easeOut" }}
              />
            ) : null}
          </AnimatePresence>
        </svg>

        {/* Whole-panel flash, the moment the bolt lands. */}
        <AnimatePresence>
          {phase === "strike" && !reduce ? (
            <motion.div
              key={`flash-${strikes}`}
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 bg-flash"
              initial={{ opacity: 0 }}
              animate={{ opacity: [0, 0.14, 0] }}
              transition={{ duration: 0.35 }}
            />
          ) : null}
        </AnimatePresence>

        <div className="absolute left-5 top-4" aria-live="polite">
          <AnimatePresence mode="wait">
            <motion.p
              key={phase}
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={{ duration: 0.2 }}
              className={
                phase === "idle"
                  ? "text-xs text-slate-400"
                  : "rounded-md bg-volt/15 px-2 py-1 text-xs font-medium text-white ring-1 ring-volt/40"
              }
            >
              {status}
            </motion.p>
          </AnimatePresence>
        </div>
      </div>

      <div className="grid grid-cols-2 border-t border-border">
        <div className="border-r border-border px-5 py-4">
          <p className="text-xs text-muted-foreground">
            {t("landing.trace.dose")} <span className="font-mono">CH-1</span>
          </p>
          <div className="mt-1.5 flex items-baseline gap-2">
            <motion.span
              key={dose}
              initial={reduce ? false : { opacity: 0.4, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              className="text-[28px] font-semibold leading-none tracking-tight tabular-nums text-white"
            >
              {dose.toFixed(1)}
            </motion.span>
            <AnimatePresence>
              {phase === "classified" && !reduce ? (
                <motion.span
                  key={`inc-${strikes}`}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0 }}
                  className="text-sm font-medium text-volt"
                >
                  +{DOSE_STEP.toFixed(1)}
                </motion.span>
              ) : null}
            </AnimatePresence>
          </div>
          <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
            <div
              className="h-full rounded-full bg-gradient-to-r from-volt to-trace transition-[width] duration-700 ease-out"
              style={{ width: `${(dose / (MAX_STRIKES * DOSE_STEP)) * 100}%` }}
            />
          </div>
        </div>
        <div className="px-5 py-4">
          <p className="text-xs text-muted-foreground">{t("landing.trace.spd")}</p>
          <p className="mt-1.5 text-[28px] font-semibold leading-none tracking-tight tabular-nums text-white">
            {spd}%
          </p>
          <div className="relative mt-3 h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
            <div
              className={`h-full rounded-full ${spdTone} transition-[width,background-color] duration-700 ease-out`}
              style={{ width: `${spd}%` }}
            />
            <span aria-hidden="true" className="absolute inset-y-0 left-[70%] w-px bg-amber-300/70" />
            <span aria-hidden="true" className="absolute inset-y-0 left-[85%] w-px bg-rose-300/70" />
          </div>
        </div>
      </div>
    </figure>
  );
}
