"use client";

/**
 * Cumulative surge dose for one asset, as a bar plus the number (FR-SG-08).
 *
 * Presentational only: the parent passes the number, nothing is fetched here.
 * The value is always rendered as text next to the bar, so the meaning never
 * depends on the bar's colour alone (FR-UI-07).
 *
 * `theme` defaults to `dark` so `/demo` and `/dev/components` keep their look.
 * In the light theme the value is deliberately neutral — colour on these two
 * screens is reserved for health status, and a dose is not a status.
 */

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { t } from "@/lib/i18n";
import type { Theme } from "@/components/StatusBadge";

export interface DoseMeterProps {
  assetId: string;
  dose: number;
  /** Unit shown after the number, e.g. "dose units". */
  unit?: string;
  /** Full-scale value for the bar. Defaults to 4x the dose so the fill is sane. */
  max?: number;
  theme?: Theme;
}

function formatDose(value: number): string {
  if (!Number.isFinite(value)) return t("common.dash");
  return value >= 100 ? value.toFixed(0) : value.toFixed(1);
}

export default function DoseMeter({ assetId, dose, unit, max, theme = "dark" }: DoseMeterProps) {
  const safeDose = Number.isFinite(dose) && dose > 0 ? dose : 0;
  const scale =
    max !== undefined && Number.isFinite(max) && max > 0 ? max : Math.max(safeDose * 4, 1);
  const pct = Math.min((safeDose / scale) * 100, 100);
  const display = formatDose(dose);

  const light = theme === "light";

  const body = (
    <>
      <div className="mt-3 flex items-end gap-2">
        <span
          className={
            light
              ? "text-3xl font-semibold tracking-tight tabular-nums text-white"
              : "text-3xl font-semibold tracking-tight tabular-nums text-white"
          }
        >
          {display}
        </span>
        {unit ? (
          <span className={light ? "pb-1 text-xs text-muted-foreground" : "pb-1 text-xs text-slate-400"}>
            {unit}
          </span>
        ) : null}
      </div>

      <div
        className={
          light
            ? "mt-3 h-2 w-full overflow-hidden rounded-full bg-white/[0.06]"
            : "mt-3 h-2 w-full overflow-hidden rounded-full bg-white/[0.06]"
        }
        role="img"
        aria-label={`${assetId} accumulated dose ${display}${unit ? ` ${unit}` : ""}, ${pct.toFixed(0)} percent of scale`}
      >
        <div
          className={
            light
              ? "h-full rounded-full bg-gradient-to-r from-volt to-trace transition-[width] duration-700 ease-out"
              : "h-full rounded-full bg-gradient-to-r from-volt to-trace transition-[width] duration-700 ease-out"
          }
          style={{ width: `${pct}%` }}
        />
      </div>

      <p className="mt-2 text-xs text-muted-foreground">
        <span aria-hidden="true">Σ</span> {t("dose.cumulative")}
      </p>
    </>
  );

  if (light) {
    return (
      <Card aria-label={`Dose for ${assetId}`}>
        <CardHeader>
          <CardTitle>{assetId}</CardTitle>
          <span className="text-xs text-muted-foreground">{t("label.modelEstimate")}</span>
        </CardHeader>
        <CardContent>{body}</CardContent>
      </Card>
    );
  }

  return (
    <section
      className="panel p-4"
      aria-label={`Dose for ${assetId}`}
    >
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-sm font-semibold text-slate-200">{assetId}</h3>
        <p className="text-xs text-slate-500">{t("label.modelEstimate")}</p>
      </div>
      {body}
    </section>
  );
}
