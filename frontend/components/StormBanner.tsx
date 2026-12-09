"use client";

/**
 * Pre-storm banner (FR-STM-01).
 *
 * Shows how long until the simulated thunderstorm and the rule-table actions to
 * take now. The "simulated" tag is mandatory and always visible: the forecast
 * comes from the simulator's schedule, not a weather service, and the UI must
 * never imply otherwise (feature-honesty rule).
 */

import { CloudLightning, ShieldCheck } from "lucide-react";

export interface StormBannerProps {
  /** Minutes until the storm starts; negative means it has already begun. */
  minutesUntil: number;
  actions: string[];
  simulated: true;
}

function headline(minutesUntil: number): string {
  if (!Number.isFinite(minutesUntil)) return "Thunderstorm expected — time unknown";
  if (minutesUntil <= 0) return "Thunderstorm in progress";
  const minutes = Math.round(minutesUntil);
  return `Thunderstorm expected in ${minutes} min`;
}

export default function StormBanner({ minutesUntil, actions, simulated }: StormBannerProps) {
  const active = Number.isFinite(minutesUntil) && minutesUntil <= 0;

  return (
    <section
      className="relative overflow-hidden rounded-[var(--radius)] border border-amber-400/30 bg-[linear-gradient(110deg,rgb(251_191_36/0.14),rgb(251_191_36/0.04)_45%,rgb(13_19_34/0.7))] p-5 backdrop-blur-md"
      role="status"
      aria-live="polite"
      aria-label="Storm forecast and precautions"
    >
      {active ? (
        <span
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 animate-pulse bg-amber-300/[0.04]"
        />
      ) : null}
      <div className="relative flex items-start gap-4">
        <span
          aria-hidden="true"
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-400/15 ring-1 ring-amber-400/30"
        >
          <CloudLightning className="h-5 w-5 text-amber-300" strokeWidth={1.75} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-semibold tracking-tight text-amber-50">
              {headline(minutesUntil)}
            </h3>
            <span className="rounded-full border border-white/10 bg-white/5 px-2 py-0.5 text-[11px] font-medium text-slate-300">
              Simulated forecast{simulated ? "" : " unavailable"}
            </span>
          </div>

          {actions.length > 0 ? (
            <ul className="mt-3 grid gap-2 sm:grid-cols-2">
              {actions.map((action) => (
                <li
                  key={action}
                  className="flex items-start gap-2 rounded-lg border border-amber-400/15 bg-black/20 px-3 py-2 text-sm text-amber-50"
                >
                  <ShieldCheck
                    aria-hidden="true"
                    className="mt-0.5 h-4 w-4 shrink-0 text-amber-300"
                    strokeWidth={1.75}
                  />
                  <span>{action}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-slate-300">No precautions needed right now.</p>
          )}

          {active ? (
            <p className="mt-3 text-xs text-amber-200/80">
              Storm has started — these precautions are for the next one.
            </p>
          ) : null}
        </div>
      </div>
    </section>
  );
}
