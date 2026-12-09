"use client";

/**
 * SPD (surge protective device) life bar (FR-SG-08, FR-UI-07).
 *
 * Consumed percentage with marks at the warning and critical thresholds, and a
 * status that is always written out as a word with a dot beside it — the colour
 * is a reinforcement, never the only signal.
 *
 * `warningPct` and `criticalPct` are **required**: they come from
 * `config/config.yaml` via `GET /api/assets/{id}` (D-004). They are no longer
 * optional with a 70/85 default, because a threshold hard-coded in the frontend
 * would drift from config and break AI_CODING_RULES rule 6.
 *
 * The bar is a *model estimate*: the dose model and the SPD capacity are modelling
 * assumptions, never validated engineering values, and the component says so.
 *
 * `theme` defaults to `dark` so `/demo` and `/dev/components` keep their look.
 * Unlike the dose meter, this one *is* a health status, so it keeps its colour
 * in the light theme too.
 */

import { ProvenanceTag, type Theme } from "@/components/StatusBadge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { t } from "@/lib/i18n";

export interface SpdLifeBarProps {
  spdId: string;
  /** Share of the SPD's capacity already absorbed, 0–100+. */
  consumedPct: number;
  /** Configured warning threshold, from the API (TR-ARC-06). */
  warningPct: number;
  /** Configured critical threshold, from the API (TR-ARC-06). */
  criticalPct: number;
  theme?: Theme;
}

type Status = "OK" | "Warning" | "Critical";

interface StatusStyle {
  icon: string;
  /** Word colour on the dark theme (light text on a dark card). */
  textDark: string;
  /** Word colour on the light theme (dark text on a white card). */
  textLight: string;
  fill: string;
  iconColor: string;
  label: string;
  dot: string;
}

const STATUS_STYLE: Record<Status, StatusStyle> = {
  OK: {
    icon: "✓",
    textDark: "text-emerald-300",
    textLight: "text-emerald-300",
    fill: "bg-emerald-500",
    iconColor: "text-emerald-400",
    label: "status.ok",
    dot: "bg-emerald-500",
  },
  Warning: {
    icon: "!",
    textDark: "text-amber-300",
    textLight: "text-amber-300",
    fill: "bg-amber-500",
    iconColor: "text-amber-400",
    label: "status.warning",
    dot: "bg-amber-500",
  },
  Critical: {
    icon: "▲",
    textDark: "text-rose-300",
    textLight: "text-rose-300",
    fill: "bg-rose-500",
    iconColor: "text-rose-400",
    label: "status.critical",
    dot: "bg-rose-500",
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
  warningPct,
  criticalPct,
  theme = "dark",
}: SpdLifeBarProps) {
  const pct = Number.isFinite(consumedPct) ? Math.max(consumedPct, 0) : 0;
  const warning = Number.isFinite(warningPct) ? warningPct : 0;
  const critical = Number.isFinite(criticalPct) ? criticalPct : 0;
  const status = statusFor(pct, warning, critical);
  const style = STATUS_STYLE[status];
  const width = Math.min(pct, 100);
  const light = theme === "light";

  const body = (
    <>
      <div className="mt-3 flex items-center gap-2">
        {light ? (
          <span aria-hidden="true" className={`h-2 w-2 rounded-full ${style.dot}`} />
        ) : (
          <span aria-hidden="true" className={`text-sm font-bold ${style.iconColor}`}>
            {style.icon}
          </span>
        )}
        <span
          className={
            light
              ? `text-sm font-medium ${style.textLight}`
              : `text-sm font-semibold ${style.textDark}`
          }
        >
          {t(style.label as "status.ok")}
        </span>
        <span
          className={
            light
              ? "ml-auto font-mono text-sm tabular-nums text-foreground"
              : "ml-auto font-mono text-sm tabular-nums text-slate-300"
          }
        >
          {t("dose.used", { pct: pct.toFixed(0) })}
        </span>
      </div>

      <div className="relative mt-3">
        <div
          className={
            light
              ? "h-2.5 w-full overflow-hidden rounded-full bg-muted"
              : "h-2.5 w-full overflow-hidden rounded-full bg-slate-800"
          }
          role="img"
          aria-label={`${spdId} ${pct.toFixed(0)} percent of capacity used; warning at ${warning.toFixed(0)} percent, critical at ${critical.toFixed(0)} percent`}
        >
          <div
            className={`h-full rounded-full ${style.fill} transition-[width] duration-700 ease-out`}
            style={{ width: `${width}%` }}
          />
        </div>
        <ThresholdMark at={warning} label={t("status.warning")} tone="bg-amber-500" />
        <ThresholdMark at={critical} label={t("status.critical")} tone="bg-rose-500" />
      </div>

      <div className="mt-4 flex justify-between text-xs text-muted-foreground">
        <span>0%</span>
        <span>{t("spd.warningAt", { pct: warning.toFixed(0) })}</span>
        <span>{t("spd.criticalAt", { pct: critical.toFixed(0) })}</span>
      </div>

      <p className="mt-3 text-xs text-muted-foreground">{t("label.modelEstimate")}</p>
    </>
  );

  if (light) {
    return (
      <Card aria-label={t("spd.remainingLife", { spdId })}>
        <CardHeader>
          <CardTitle>{t("spd.remainingLife", { spdId })}</CardTitle>
          <ProvenanceTag kind="estimate" theme={theme} />
        </CardHeader>
        <CardContent>{body}</CardContent>
      </Card>
    );
  }

  return (
    <section
      className="panel p-4"
      aria-label={t("spd.remainingLife", { spdId })}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h3 className="text-sm font-semibold text-slate-200">
          {t("spd.remainingLife", { spdId })}
        </h3>
        <ProvenanceTag kind="estimate" theme={theme} />
      </div>
      {body}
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
