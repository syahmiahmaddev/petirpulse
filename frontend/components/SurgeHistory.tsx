"use client";

/**
 * Surge history table (FR-SG-07, FR-SG-08).
 *
 * Presentational only: the caller fetches, this renders. Three rules from the
 * review checklist are baked in:
 *
 * - The class column always shows a mark *and* the word, so the table still
 *   reads correctly in greyscale or to a colour-blind reviewer (FR-UI-07).
 * - The dose column is labelled "model estimate", because the number is
 *   computed by the dose model rather than measured at the SPD.
 * - Surges the classifier could not name are surfaced as a count above the
 *   table. An UNKNOWN row is a question for a human, and hiding it inside a
 *   long list would be the easiest way to never answer it.
 *
 * `theme` defaults to `dark` so `/demo` and `/dev/components` keep their look.
 * On the light theme the surge class is *not* coloured: a surge class is a
 * category, not a health status, and colour on these screens is reserved for
 * health. UNKNOWN is the exception — it is an open question for a human.
 */

import type { Theme } from "@/components/StatusBadge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { t, tKey } from "@/lib/i18n";
import type { SurgeClass, SurgeHistoryEvent } from "@/lib/types";

export interface SurgeHistoryProps {
  /** Newest first, as the API returns them. */
  events: SurgeHistoryEvent[];
  counts: Record<SurgeClass, number>;
  /** Cap for the scroll area; the table body scrolls rather than the page. */
  maxRows?: number;
  theme?: Theme;
}

const CLASS_ICON: Record<SurgeClass, string> = {
  LIGHTNING_SURGE: "ϟ",
  MOTOR_STARTUP: "↻",
  UNKNOWN: "?",
};

function iconFor(surgeClass: string): string {
  return CLASS_ICON[surgeClass as SurgeClass] ?? CLASS_ICON.UNKNOWN;
}

/** `12:04:31` in the stamp's own offset — a fixed-width, sortable-looking time. */
function fmtTime(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return t("common.dash");
  return parsed.toISOString().slice(11, 19);
}

function fmtDay(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return t("common.dash");
  return parsed.toISOString().slice(0, 10);
}

function fmtNumber(value: number, digits = 0): string {
  if (!Number.isFinite(value)) return t("common.dash");
  return value.toLocaleString("en-GB", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export default function SurgeHistory({
  events,
  counts,
  maxRows = 12,
  theme = "dark",
}: SurgeHistoryProps) {
  const unknown = counts.UNKNOWN ?? 0;
  const lightning = counts.LIGHTNING_SURGE ?? 0;
  const motor = counts.MOTOR_STARTUP ?? 0;
  const light = theme === "light";

  // Visible rows are sliced rather than hidden with a CSS attribute: `hidden` on
  // a table row is unreliable once a browser decides it needs a new box, and a
  // sliced array keeps the "N older rows not shown" note honest.
  const shown = events.map((event, index) => ({
    ...event,
    // Two surges can share an asset and a stamp; the index keeps keys unique.
    key: `${event.asset_id}-${event.ts}-${index}`,
  }));
  const visible = shown.slice(0, Math.max(maxRows, 0));
  const rest = shown.length - visible.length;

  const body = (
    <>
      <p className="text-xs text-muted-foreground">
        {t("surge.summary", {
          total: lightning + motor + unknown,
          lightning: fmtNumber(lightning),
          motor: fmtNumber(motor),
          unknown: fmtNumber(unknown),
        })}
      </p>

      {unknown > 0 ? (
        <p
          className={
            light
              ? "rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700"
              : "rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200"
          }
        >
          <span aria-hidden="true" className="mr-1 font-bold">
            ?
          </span>
          {t("surge.unknownToReview", { count: unknown })}
        </p>
      ) : null}

      {events.length === 0 ? (
        <p className={light ? "text-sm text-muted-foreground" : "text-sm text-slate-400"}>
          {t("surge.empty")}
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <caption className="sr-only">{t("surge.caption")}</caption>
            <thead>
              <tr
                className={
                  light
                    ? "border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-foreground"
                    : "border-b border-slate-800 text-left text-[11px] uppercase tracking-wide text-slate-500"
                }
              >
                <th scope="col" className="py-2 pr-4 font-medium">
                  {t("surge.col.time")}
                </th>
                <th scope="col" className="py-2 pr-4 font-medium">
                  {t("surge.col.asset")}
                </th>
                <th scope="col" className="py-2 pr-4 font-medium">
                  {t("surge.col.class")}
                </th>
                <th scope="col" className="py-2 pr-4 text-right font-medium">
                  {t("surge.col.peakV")}
                </th>
                <th scope="col" className="py-2 text-right font-medium">
                  {t("surge.col.dose")}{" "}
                  <span className="normal-case">({t("label.modelEstimate")})</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {visible.map((event) => {
                const isUnknown = event.surge_class === "UNKNOWN";
                return (
                  <tr
                    key={event.key}
                    className={
                      light
                        ? "border-b border-slate-100 last:border-0"
                        : "border-b border-slate-800/60 last:border-0"
                    }
                  >
                    <td
                      className={
                        light
                          ? "whitespace-nowrap py-2 pr-4 tabular-nums text-slate-700"
                          : "whitespace-nowrap py-2 pr-4 tabular-nums text-slate-300"
                      }
                    >
                      <span className="text-slate-500">{fmtDay(event.ts)} </span>
                      {fmtTime(event.ts)}
                    </td>
                    <td
                      className={
                        light
                          ? "py-2 pr-4 font-medium text-slate-900"
                          : "py-2 pr-4 font-medium text-slate-200"
                      }
                    >
                      {event.asset_id}
                    </td>
                    <td
                      className={
                        light
                          ? `py-2 pr-4 ${isUnknown ? "text-rose-700" : "text-slate-700"}`
                          : `py-2 pr-4 ${
                              event.surge_class === "LIGHTNING_SURGE"
                                ? "text-amber-300"
                                : event.surge_class === "MOTOR_STARTUP"
                                  ? "text-sky-300"
                                  : "text-rose-300"
                            }`
                      }
                    >
                      <span aria-hidden="true" className="mr-1">
                        {iconFor(event.surge_class)}
                      </span>
                      <span>{tKey(`surge.class.${event.surge_class}`)}</span>
                    </td>
                    <td
                      className={
                        light
                          ? "py-2 pr-4 text-right tabular-nums text-slate-700"
                          : "py-2 pr-4 text-right tabular-nums text-slate-300"
                      }
                    >
                      {fmtNumber(event.peak_v)}
                    </td>
                    <td
                      className={
                        light
                          ? "py-2 text-right tabular-nums text-slate-700"
                          : "py-2 text-right tabular-nums text-slate-300"
                      }
                    >
                      <span>
                        {event.dose_increment > 0
                          ? `+${fmtNumber(event.dose_increment, 1)}`
                          : fmtNumber(event.dose_increment, 1)}
                      </span>
                      <span className="sr-only">{t("surge.doseSr")}</span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {rest > 0 ? (
        <p className="text-xs text-muted-foreground">{t("surge.olderNotShown", { count: rest })}</p>
      ) : null}
    </>
  );

  if (light) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>{t("asset.surge.title")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">{body}</CardContent>
      </Card>
    );
  }

  return (
    <section className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/60 p-5">
      <h3 className="text-sm font-semibold text-slate-200">{t("asset.surge.title")}</h3>
      {body}
    </section>
  );
}
