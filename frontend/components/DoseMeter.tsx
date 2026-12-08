"use client";

/**
 * Cumulative surge dose for one asset, as a bar plus the number (FR-SG-08).
 *
 * Presentational only: the parent passes the number, nothing is fetched here.
 * The value is always rendered as text next to the bar, so the meaning never
 * depends on the bar's colour alone (FR-UI-07).
 */

export interface DoseMeterProps {
  assetId: string;
  dose: number;
  /** Unit shown after the number, e.g. "dose units". */
  unit?: string;
  /** Full-scale value for the bar. Defaults to 4x the dose so the fill is sane. */
  max?: number;
}

function formatDose(value: number): string {
  if (!Number.isFinite(value)) return "—";
  return value >= 100 ? value.toFixed(0) : value.toFixed(1);
}

export default function DoseMeter({ assetId, dose, unit, max }: DoseMeterProps) {
  const safeDose = Number.isFinite(dose) && dose > 0 ? dose : 0;
  const scale =
    max !== undefined && Number.isFinite(max) && max > 0 ? max : Math.max(safeDose * 4, 1);
  const pct = Math.min((safeDose / scale) * 100, 100);
  const display = formatDose(dose);

  return (
    <section
      className="rounded-xl border border-slate-800 bg-slate-900/70 p-4"
      aria-label={`Dose for ${assetId}`}
    >
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-sm font-semibold text-slate-200">{assetId}</h3>
        <p className="text-xs text-slate-500">model estimate</p>
      </div>

      <div className="mt-3 flex items-end gap-2">
        <span className="text-2xl font-semibold tabular-nums text-amber-300">{display}</span>
        {unit ? <span className="pb-1 text-xs text-slate-400">{unit}</span> : null}
      </div>

      <div
        className="mt-3 h-2 w-full overflow-hidden rounded-full bg-slate-800"
        role="img"
        aria-label={`${assetId} accumulated dose ${display}${unit ? ` ${unit}` : ""}, ${pct.toFixed(0)} percent of scale`}
      >
        <div className="h-full rounded-full bg-amber-400" style={{ width: `${pct}%` }} />
      </div>

      <p className="mt-2 text-xs text-slate-500">
        <span aria-hidden="true">Σ</span> Cumulative, not a spot reading
      </p>
    </section>
  );
}
