"use client";

/**
 * Storm panel for /demo (FR-STM-01..02, FR-SG-07..08).
 *
 * Three questions, kept apart on purpose:
 *
 * - "What should we do now?" — the recommendation list, from the core API, fed
 *   through `StormBanner` so the demo and the real product show the same words.
 * - "What did the storm cost us?" — the post-storm triage list, one `DoseMeter`
 *   per asset, from the same endpoint the operator screen uses.
 * - "What actually hit us?" — the surge history table, so the dose above can be
 *   checked against the individual events that produced it.
 *
 * The banner is always given `simulated`, because the forecast it displays comes
 * from the simulator's own schedule and never from a weather service. Loading
 * and failure are stated in text under each block rather than replacing it, so a
 * reviewer can still see the last good numbers.
 */

import DoseMeter from "@/components/DoseMeter";
import StormBanner from "@/components/StormBanner";
import SurgeHistory from "@/components/SurgeHistory";
import { getStormRecommendations, getStormTriage, getSurgeHistory } from "@/lib/api";
import { t } from "@/lib/i18n";
import { usePolled } from "./demo-ui";

/** Matches the simulator's refresh cadence for the panels above. */
const REFRESH_MS = 10_000;

/** The table only shows the recent tail; the API allows up to 500. */
const HISTORY_LIMIT = 50;

export function StormPanel() {
  const recommendations = usePolled(getStormRecommendations, REFRESH_MS);
  const triage = usePolled(getStormTriage, REFRESH_MS);
  // Unfiltered across assets: during a demo the interesting question is "which
  // asset took the hit", which the Asset column answers without a second click.
  const surges = usePolled(
    (signal) => getSurgeHistory(undefined, HISTORY_LIMIT, signal),
    REFRESH_MS,
  );

  const forecast = recommendations.data?.forecast ?? null;
  const actions = recommendations.data?.actions ?? [];
  const assets = triage.data?.assets ?? [];

  // The banner needs a number; "no forecast" is not the same as "storm in
  // progress", so an absent forecast is passed as NaN and the banner says the
  // time is unknown rather than inventing zero.
  const minutesUntil = forecast?.minutes_until ?? Number.NaN;

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400">
          Storm
        </h2>
        {recommendations.data?.forecast_unavailable ? (
          <p className="text-xs text-amber-300" role="status">
            ! Forecast unavailable — the simulator did not answer.
          </p>
        ) : null}
      </div>

      <StormBanner minutesUntil={minutesUntil} actions={actions} simulated={true} />

      {recommendations.error ? (
        <p className="text-xs text-rose-300" role="alert">
          ▲ {recommendations.error}
        </p>
      ) : null}

      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/60 p-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-sm font-semibold text-slate-200">{t("triage.title")}</h3>
          {triage.data?.window ? (
            <p className="text-xs tabular-nums text-slate-500">
              {t("storm.window", {
                start: triage.data.window.start.replace("T", " ").slice(0, 19),
                end: triage.data.window.end.replace("T", " ").slice(0, 19),
              })}
            </p>
          ) : null}
        </div>

        {triage.error ? (
          <p className="text-xs text-rose-300" role="alert">
            ▲ {triage.error}
          </p>
        ) : null}

        {assets.length === 0 ? (
          <p className="text-sm text-slate-400">{t("triage.empty")}</p>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {assets.map((entry) => (
              <DoseMeter
                key={entry.asset_id}
                assetId={entry.asset_id}
                dose={entry.dose}
                unit="dose units"
                max={Math.max(...assets.map((other) => other.dose)) || undefined}
              />
            ))}
          </div>
        )}
      </div>

      {surges.error ? (
        <p className="text-xs text-rose-300" role="alert">
          ▲ {surges.error}
        </p>
      ) : null}

      {surges.data ? (
        <SurgeHistory events={surges.data.events} counts={surges.data.counts} />
      ) : null}
    </section>
  );
}
