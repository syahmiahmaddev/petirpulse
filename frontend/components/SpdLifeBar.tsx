"use client";

/**
 * SPD (surge protective device) life bar (FR-SG-08).
 *
 * Consumed percentage with marks at the warning and critical thresholds, and a
 * status that is always written out as a word with an icon beside it — the
 * colour is a reinforcement, never the only signal (FR-UI-07).
 */

export interface SpdLifeBarProps {
  spdId: string;
  /** Share of the SPD's capacity already absorbed, 0–100+. */
  consumedPct: number;
  warningPct?: number;
  criticalPct?: number;
}

type Status = "OK" | "Warning" | "Critical";

const STATUS_STYLE: Record<
  Status,
  { icon: string; text: string; fill: string; iconColor: string }
> = {
  OK: {
    icon: "✓",
    text: "text-emerald-300",
    fill: "bg-emerald-500",
    iconColor: "text-emerald-400",
  },
  Warning: {
    icon: "!",
    text: "text-amber-300",
    fill: "bg-amber-500",
    iconColor: "text-amber-400",
  },
  Critical: {
    icon: "▲",
    text: "text-rose-300",
    fill: "bg-rose-500",
    iconColor: "text-rose-400",
  },
};

function statusFor(pct: number, warningPct: number, criticalPct: number): Status {
  if (pct >= criticalPct) return "Critical";
  if (pct >= warningPct) return "Warning";
  return "OK";
}

export default function SpdLifeBar({
  spdId,
  consumedPct,
  warningPct = 70,
  criticalPct = 85,
}: SpdLifeBarProps) {
  const pct = Number.isFinite(consumedPct) ? Math.max(consumedPct, 0) : 0;
  const warning = Number.isFinite(warningPct) ? warningPct : 70;
  const critical = Number.isFinite(criticalPct) ? criticalPct : 85;
  const status = statusFor(pct, warning, critical);
  const style = STATUS_STYLE[status];
  const width = Math.min(pct, 100);

  return (
    <section
      className="rounded-xl border border-slate-800 bg-slate-900/70 p-4"
      aria-label={`SPD ${spdId} remaining life`}
    >
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-sm font-semibold text-slate-200">{spdId}</h3>
        <p className="text-xs text-slate-500">model estimate</p>
      </div>

      <div className="mt-3 flex items-center gap-2">
        <span aria-hidden="true" className={`text-sm font-bold ${style.iconColor}`}>
          {style.icon}
        </span>
        <span className={`text-sm font-semibold ${style.text}`}>{status}</span>
        <span className="ml-auto text-sm tabular-nums text-slate-300">
          {pct.toFixed(0)}% used
        </span>
      </div>

      <div className="relative mt-3">
        <div
          className="h-2.5 w-full overflow-hidden rounded-full bg-slate-800"
          role="img"
          aria-label={`${spdId} ${pct.toFixed(0)} percent of capacity used; warning at ${warning.toFixed(0)} percent, critical at ${critical.toFixed(0)} percent`}
        >
          <div className={`h-full rounded-full ${style.fill}`} style={{ width: `${width}%` }} />
        </div>
        <ThresholdMark at={warning} label="Warning" tone="bg-amber-400" />
        <ThresholdMark at={critical} label="Critical" tone="bg-rose-400" />
      </div>

      <div className="mt-4 flex justify-between text-[11px] uppercase tracking-wide text-slate-500">
        <span>0%</span>
        <span>Warning {warning.toFixed(0)}%</span>
        <span>Critical {critical.toFixed(0)}%</span>
      </div>
    </section>
  );
}

function ThresholdMark({ at, label, tone }: { at: number; label: string; tone: string }) {
  const left = Math.min(Math.max(at, 0), 100);
  return (
    <span
      aria-hidden="true"
      title={`${label} threshold at ${at.toFixed(0)}%`}
      className={`absolute top-[-3px] h-4 w-0.5 ${tone}`}
      style={{ left: `${left}%` }}
    />
  );
}

