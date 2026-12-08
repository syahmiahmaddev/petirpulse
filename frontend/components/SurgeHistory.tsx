"use client";

/**
 * Surge history table (FR-SG-07, FR-SG-08).
 *
 * Presentational only: the caller fetches, this renders. Three rules from the
 * review checklist are baked in:
 *
 * - The class column always shows an icon *and* the word, so the table still
 *   reads correctly in greyscale or to a colour-blind reviewer (FR-UI-07).
 * - The dose column is labelled "model estimate", because the number is
 *   computed by the dose model rather than measured at the SPD.
 * - Surges the classifier could not name are surfaced as a count above the
 *   table. An UNKNOWN row is a question for a human, and hiding it inside a
 *   long list would be the easiest way to never answer it.
 */

import type { SurgeClass, SurgeHistoryEvent } from "@/lib/types";

export interface SurgeHistoryProps {
  /** Newest first, as the API returns them. */
  events: SurgeHistoryEvent[];
  counts: Record<SurgeClass, number>;
  /** Cap for the scroll area; the table body scrolls rather than the page. */
  maxRows?: number;
}

const CLASS_STYLE: Record<SurgeClass, { icon: string; text: string; tone: string }> = {
  LIGHTNING_SURGE: { icon: "ϟ", text: "Lightning surge", tone: "text-amber-300" },
  MOTOR_STARTUP: { icon: "↻", text: "Motor startup", tone: "text-sky-300" },
  UNKNOWN: { icon: "?", text: "Unknown", tone: "text-rose-300" },
};

function styleFor(surgeClass: string) {
  return CLASS_STYLE[surgeClass as SurgeClass] ?? CLASS_STYLE.UNKNOWN;
}

/** `12:04:31` in the stamp's own offset — a fixed-width, sortable-looking time. */
function fmtTime(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "—";
  return parsed.toISOString().slice(11, 19);
}

function fmtDay(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "—";
  return parsed.toISOString().slice(0, 10);
}

function fmtNumber(value: number, digits = 0): string {
  if (!Number.isFinite(value)) return "—";
  return value.toLocaleString("en-GB", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export default function SurgeHistory({ events, counts, maxRows = 12 }: SurgeHistoryProps) {
  const unknown = counts.UNKNOWN ?? 0;
  const lightning = counts.LIGHTNING_SURGE ?? 0;
  const motor = counts.MOTOR_STARTUP ?? 0;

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

  return (
    <section className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/60 p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-200">Surge history</h3>
        <p className="text-xs text-slate-500">
          {lightning + motor + unknown} shown · {fmtNumber(lightning)} lightning ·{" "}
          {fmtNumber(motor)} startup · {fmtNumber(unknown)} unknown
        </p>
      </div>

      {unknown > 0 ? (
        <p className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
          <span aria-hidden="true" className="mr-1 font-bold">
            ?
          </span>
          {unknown} unknown surge{unknown === 1 ? "" : "s"} to review
        </p>
      ) : null}

      {events.length === 0 ? (
        <p className="text-sm text-slate-400">No surges recorded yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <caption className="sr-only">
              Recent surge events, newest first. Dose values are model estimates.
            </caption>
            <thead>
              <tr className="border-b border-slate-800 text-left text-[11px] uppercase tracking-wide text-slate-500">
                <th scope="col" className="py-2 pr-4 font-medium">
                  Time
                </th>
                <th scope="col" className="py-2 pr-4 font-medium">
                  Asset
                </th>
                <th scope="col" className="py-2 pr-4 font-medium">
                  Class
                </th>
                <th scope="col" className="py-2 pr-4 text-right font-medium">
                  Peak V
                </th>
                <th scope="col" className="py-2 text-right font-medium">
                  Dose added <span className="normal-case">(model estimate)</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {visible.map((event) => {
                const style = styleFor(event.surge_class);
                return (
                  <tr key={event.key} className="border-b border-slate-800/60 last:border-0">
                    <td className="whitespace-nowrap py-2 pr-4 tabular-nums text-slate-300">
                      <span className="text-slate-500">{fmtDay(event.ts)} </span>
                      {fmtTime(event.ts)}
                    </td>
                    <td className="py-2 pr-4 font-medium text-slate-200">{event.asset_id}</td>
                    <td className={`py-2 pr-4 ${style.tone}`}>
                      <span aria-hidden="true" className="mr-1">
                        {style.icon}
                      </span>
                      <span>{style.text}</span>
                    </td>
                    <td className="py-2 pr-4 text-right tabular-nums text-slate-300">
                      {fmtNumber(event.peak_v)}
                    </td>
                    <td className="py-2 text-right tabular-nums text-slate-300">
                      <span>
                        {event.dose_increment > 0
                          ? `+${fmtNumber(event.dose_increment, 1)}`
                          : fmtNumber(event.dose_increment, 1)}
                      </span>
                      <span className="sr-only"> dose units, model estimate</span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {rest > 0 ? (
        <p className="text-xs text-slate-500">
          {rest} older row{rest === 1 ? "" : "s"} not shown.
        </p>
      ) : null}
    </section>
  );
}
