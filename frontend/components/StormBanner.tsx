"use client";

/**
 * Pre-storm banner (FR-STM-01).
 *
 * Shows how long until the simulated thunderstorm and the rule-table actions to
 * take now. The "simulated" tag is mandatory and always visible: the forecast
 * comes from the simulator's schedule, not a weather service, and the UI must
 * never imply otherwise (feature-honesty rule).
 */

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
      className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4"
      role="status"
      aria-live="polite"
      aria-label="Storm forecast and precautions"
    >
      <div className="flex items-start gap-3">
        <span aria-hidden="true" className="text-lg leading-none text-amber-300">
          ⛈
        </span>
        <div className="flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-semibold text-amber-100">{headline(minutesUntil)}</h3>
            <span className="rounded-full border border-slate-500/60 bg-slate-800/80 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-slate-300">
              Simulated forecast{simulated ? "" : " unavailable"}
            </span>
          </div>

          {actions.length > 0 ? (
            <ul className="mt-3 space-y-1.5">
              {actions.map((action) => (
                <li key={action} className="flex items-start gap-2 text-sm text-amber-50">
                  <span aria-hidden="true" className="text-amber-300">
                    →
                  </span>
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
