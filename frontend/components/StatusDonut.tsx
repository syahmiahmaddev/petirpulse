"use client";

/**
 * Donut of assets by status, with counts in the legend (FR-UI-01).
 *
 * Drawn with plain SVG strokes — one circle per segment using `stroke-dasharray`
 * and a running `stroke-dashoffset` — so it adds no dependency.
 *
 * It charts only what the caller passes: the segments come from
 * `GET /api/assets`, never from a fixed set. A status with no assets is not
 * drawn in the ring but is still listed with a zero count, so the legend and the
 * ring always agree.
 *
 * Each segment's colour is a status colour (green / amber / red / grey), and the
 * legend always carries the word and the count, so the chart never depends on
 * colour alone (FR-UI-07).
 */

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { t } from "@/lib/i18n";

export type DonutTone = "ok" | "warning" | "critical" | "neutral";

export interface DonutSegment {
  key: string;
  label: string;
  count: number;
  tone: DonutTone;
}

const TONE_HEX: Record<DonutTone, string> = {
  ok: "#34d399",
  warning: "#fbbf24",
  critical: "#fb7185",
  neutral: "#475569",
};

const SIZE = 120;
const STROKE = 12;
const RADIUS = (SIZE - STROKE) / 2;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;

export interface StatusDonutProps {
  segments: DonutSegment[];
  /** Label under the total in the middle of the ring. */
  totalLabel: string;
}

export default function StatusDonut({ segments, totalLabel }: StatusDonutProps) {
  const total = segments.reduce((sum, segment) => sum + segment.count, 0);
  if (total <= 0) return null;

  let offset = 0;
  const arcs = segments
    .filter((segment) => segment.count > 0)
    .map((segment) => {
      const length = (segment.count / total) * CIRCUMFERENCE;
      const arc = {
        key: segment.key,
        color: TONE_HEX[segment.tone],
        // A hair of overlap stops neighbouring segments showing a seam.
        dashArray: `${length} ${CIRCUMFERENCE - length}`,
        dashOffset: -offset,
      };
      offset += length;
      return arc;
    });

  const spoken = segments.map((segment) => `${segment.label} ${segment.count}`).join(", ");

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("donut.title")}</CardTitle>
      </CardHeader>

      <CardContent className="flex flex-wrap items-center gap-6">
        <div className="relative h-[140px] w-[140px] shrink-0">
          <svg
            viewBox={`0 0 ${SIZE} ${SIZE}`}
            className="h-full w-full"
            role="img"
            aria-label={`${t("donut.title")}: ${spoken}`}
          >
            <circle
              cx={SIZE / 2}
              cy={SIZE / 2}
              r={RADIUS}
              fill="none"
              stroke="rgb(255 255 255 / 0.05)"
              strokeWidth={STROKE}
            />
            <g transform={`rotate(-90 ${SIZE / 2} ${SIZE / 2})`}>
              {arcs.map((arc) => (
                <circle
                  key={arc.key}
                  cx={SIZE / 2}
                  cy={SIZE / 2}
                  r={RADIUS}
                  fill="none"
                  stroke={arc.color}
                  strokeWidth={STROKE}
                  strokeDasharray={arc.dashArray}
                  strokeDashoffset={arc.dashOffset}
                />
              ))}
            </g>
          </svg>
          <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
            <span className="text-3xl font-semibold tracking-tight tabular-nums text-white">{total}</span>
            <span className="text-xs text-muted-foreground">
              {totalLabel}
            </span>
          </div>
        </div>

        <ul className="w-full max-w-xs space-y-2 text-sm">
          {segments.map((segment) => (
            <li key={segment.key} className="flex items-center gap-2.5">
              <span
                aria-hidden="true"
                className="h-2.5 w-2.5 shrink-0 rounded-full"
                style={{ backgroundColor: TONE_HEX[segment.tone] }}
              />
              <span className="text-muted-foreground">{segment.label}</span>
              <span className="ml-auto font-medium tabular-nums text-foreground">
                {segment.count}
              </span>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
