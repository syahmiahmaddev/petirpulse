"use client";

/**
 * Actual vs expected power (FR-UI-02, TDD §8).
 *
 * Three things are drawn, in this order of importance:
 *
 * 1. **Actual power** — what the meter read.
 * 2. **Expected power** — the edge's Ridge baseline. Absent while the baseline is
 *    still training, which the chart says rather than drawing a flat zero line.
 * 3. **The residual band** — `expected ± k·sigma`, using the edge's *training*
 *    sigma from the issue evidence (D-005). When no sigma has been published the
 *    band is not drawn at all: a band invented in the browser would not be the
 *    band the drift rule used, and could make a real excursion look normal.
 *
 * Startup hours are shaded (FR-CS-03): the baseline excludes them, so a reading
 * inside a shaded hour is not evidence of drift.
 */

import {
  Area,
  ComposedChart,
  CartesianGrid,
  Legend,
  Line,
  ReferenceArea,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { t } from "@/lib/i18n";
import type { Theme } from "@/components/StatusBadge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { TimelineReading } from "@/lib/types";

export interface ActualVsExpectedChartProps {
  readings: TimelineReading[];
  /** The edge's training sigma; `null` when none has been published. */
  sigma: number | null;
  /** `k` from config (`chillersense.k_sigma`), carried in the evidence. */
  kSigma: number | null;
  theme?: Theme;
}

/**
 * Chart colours per theme.
 *
 * On the light theme the series are deliberately neutral — actual is near-black,
 * expected is a mid-grey dash — because colour on these screens is reserved for
 * health status. Only the startup-hour shading stays blue, which is the
 * "informational" end of the palette.
 */
const PALETTE: Record<
  Theme,
  {
    grid: string;
    axis: string;
    actual: string;
    expected: string;
    band: string;
    bandOpaque: string;
    startup: string;
    tooltipBg: string;
    tooltipBorder: string;
  }
> = {
  dark: {
    grid: "#1e293b",
    axis: "#64748b",
    actual: "#fbbf24",
    expected: "#94a3b8",
    band: "#fbbf24",
    bandOpaque: "#0f172a",
    startup: "#38bdf8",
    tooltipBg: "#0f172a",
    tooltipBorder: "#334155",
  },
  // The card theme on the night-storm surface: actual is the data accent,
  // expected a quiet grey, and the band a faint indigo wash.
  light: {
    grid: "#18213a",
    axis: "#6b7490",
    actual: "#38bdf8",
    expected: "#8a93ad",
    band: "#7c8cff",
    bandOpaque: "#0b111e",
    startup: "#7c8cff",
    tooltipBg: "#0b111e",
    tooltipBorder: "#26315a",
  },
};

interface Point {
  ts: number;
  time: string;
  actual: number | null;
  expected: number | null;
  bandLow: number | null;
  bandHigh: number | null;
  startup: boolean;
}

/** `HH:mm` in UTC — the simulator's clock is UTC (TR-DAT-06). */
function fmtClock(value: number): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return `${String(date.getUTCHours()).padStart(2, "0")}:${String(date.getUTCMinutes()).padStart(2, "0")}`;
}

function fmtDay(value: number): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toISOString().slice(5, 10);
}

export default function ActualVsExpectedChart({
  readings,
  sigma,
  kSigma,
  theme = "dark",
}: ActualVsExpectedChartProps) {
  const hasBand = sigma !== null && kSigma !== null && sigma > 0 && kSigma > 0;
  const band = hasBand ? sigma * kSigma : null;
  const palette = PALETTE[theme];
  const light = theme === "light";

  const points: Point[] = readings.map((reading) => {
    const ts = new Date(reading.ts).getTime();
    const expected = reading.expected_kw;
    return {
      ts,
      time: fmtClock(ts),
      actual: Number.isFinite(reading.power_kw) ? reading.power_kw : null,
      expected: expected !== null && Number.isFinite(expected) ? expected : null,
      bandLow: band !== null && expected !== null ? expected - band : null,
      bandHigh: band !== null && expected !== null ? expected + band : null,
      startup: reading.startup_flag,
    };
  });

  const hasExpected = points.some((point) => point.expected !== null);

  // Contiguous runs of startup hours, as [from, to] in epoch ms. Recharts wants
  // two x values per shaded span, so each run becomes one ReferenceArea.
  const startupRuns: { from: number; to: number }[] = [];
  let runStart: number | null = null;
  let previous = 0;
  for (const point of points) {
    if (point.startup) {
      if (runStart === null) runStart = point.ts;
      previous = point.ts;
    } else if (runStart !== null) {
      startupRuns.push({ from: runStart, to: previous });
      runStart = null;
    }
  }
  if (runStart !== null) startupRuns.push({ from: runStart, to: previous });

  if (points.length === 0) {
    if (light) {
      return (
        <Card>
          <CardHeader>
            <CardTitle>{t("asset.chart.title")}</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-sm text-muted-foreground">{t("asset.chart.empty")}</p>
          </CardContent>
        </Card>
      );
    }
    return (
      <section className="panel p-5">
        <h2 className="text-sm font-semibold text-slate-200">{t("asset.chart.title")}</h2>
        <p className="mt-3 text-sm text-slate-400">{t("asset.chart.empty")}</p>
      </section>
    );
  }

  const chart = (
    <>
      <p className="mt-1 text-xs text-muted-foreground">{t("asset.chart.subtitle")}</p>

      <div className="mt-4 h-80 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={points} margin={{ top: 8, right: 12, bottom: 8, left: 0 }}>
            <CartesianGrid stroke={palette.grid} strokeDasharray="3 3" />
            <XAxis
              dataKey="ts"
              type="number"
              domain={["dataMin", "dataMax"]}
              tickFormatter={fmtClock}
              stroke={palette.axis}
              tick={{ fontSize: 11 }}
              minTickGap={24}
            />
            <YAxis
              stroke={palette.axis}
              tick={{ fontSize: 11 }}
              width={52}
              label={{
                value: "kW",
                angle: -90,
                position: "insideLeft",
                style: { fill: palette.axis, fontSize: 11 },
              }}
            />
            <Tooltip
              contentStyle={{
                backgroundColor: palette.tooltipBg,
                border: `1px solid ${palette.tooltipBorder}`,
                borderRadius: "0.5rem",
                fontSize: "12px",
              }}
              labelFormatter={(value) => `${fmtDay(Number(value))} ${fmtClock(Number(value))} UTC`}
            />
            <Legend wrapperStyle={{ fontSize: "12px" }} />

            {startupRuns.map((run) => (
              <ReferenceArea
                key={`${run.from}-${run.to}`}
                x1={run.from}
                x2={run.to}
                fill={palette.startup}
                fillOpacity={light ? 0.1 : 0.12}
                ifOverflow="extendDomain"
              />
            ))}

            {hasBand ? (
              <Area
                type="monotone"
                dataKey="bandHigh"
                name={t("asset.chart.band", { k: kSigma ?? 0 })}
                stroke="none"
                fill={palette.band}
                fillOpacity={light ? 0.18 : 0.14}
                isAnimationActive={false}
                connectNulls
              />
            ) : null}
            {hasBand ? (
              <Area
                type="monotone"
                dataKey="bandLow"
                stroke="none"
                fill={palette.bandOpaque}
                fillOpacity={1}
                isAnimationActive={false}
                connectNulls
                legendType="none"
                tooltipType="none"
              />
            ) : null}

            {hasExpected ? (
              <Line
                type="monotone"
                dataKey="expected"
                name={t("asset.chart.expected")}
                stroke={palette.expected}
                strokeWidth={1.5}
                strokeDasharray="4 4"
                dot={false}
                isAnimationActive={false}
                connectNulls
              />
            ) : null}

            <Line
              type="monotone"
              dataKey="actual"
              name={t("asset.chart.actual")}
              stroke={palette.actual}
              strokeWidth={2}
              dot={false}
              isAnimationActive={false}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      {/* Every absence is stated, never drawn as a zero (rule 3, rule 9). */}
      <div className="mt-3 space-y-1 text-xs">
        {!hasExpected ? (
          <p className={light ? "text-muted-foreground" : "text-slate-400"}>
            <span aria-hidden="true" className={light ? "mr-1 text-amber-300" : "mr-1 text-amber-300"}>
              !
            </span>
            {t("asset.chart.noExpected")}
          </p>
        ) : null}
        {!hasBand ? (
          <p className={light ? "text-muted-foreground" : "text-slate-400"}>
            <span aria-hidden="true" className={light ? "mr-1 text-amber-300" : "mr-1 text-amber-300"}>
              !
            </span>
            {t("asset.chart.noBand")}
          </p>
        ) : null}
        {startupRuns.length > 0 ? (
          <p
            className={
              light
                ? "flex items-center gap-1.5 text-muted-foreground"
                : "flex items-center gap-1.5 text-slate-400"
            }
          >
            <span
              aria-hidden="true"
              className={
                light
                  ? "inline-block h-2.5 w-4 rounded-sm bg-sky-500/15 ring-1 ring-sky-500/30"
                  : "inline-block h-2.5 w-4 rounded-sm bg-sky-400/25 ring-1 ring-sky-400/40"
              }
            />
            {t("asset.chart.startup")} ({startupRuns.length})
          </p>
        ) : null}
      </div>
    </>
  );

  if (light) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>{t("asset.chart.title")}</CardTitle>
        </CardHeader>
        <CardContent>{chart}</CardContent>
      </Card>
    );
  }

  return (
    <section className="panel p-5">
      <h2 className="text-sm font-semibold text-slate-200">{t("asset.chart.title")}</h2>
      {chart}
    </section>
  );
}
