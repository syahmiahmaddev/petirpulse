"use client";

/**
 * SIDANG MESIN on one issue: the run button and the latest trial's outcome
 * (FR-TR-01, FR-TR-11, FR-TR-14).
 *
 * The parent owns the data (it loads the newest trial per issue and runs new
 * ones); this component only presents it. A refusal from the API is shown in
 * the API's own words, never replaced by a fake verdict. "Cached" and "Mock"
 * labels are mandatory (rule 7). When the trial could not finish there is no
 * verdict, and the card says a person must decide rather than inventing one.
 */

import { Gavel, LoaderCircle } from "lucide-react";
import Link from "next/link";

import { ProvenanceTag, type Theme } from "@/components/StatusBadge";
import { t, tKey } from "@/lib/i18n";
import type { Trial } from "@/lib/types";

/** `model` of a trial whose verdict came from fixed rules because the AI failed. */
export const RULES_FALLBACK = "rules fallback";

export default function TrialResult({
  trial,
  loading,
  error,
  onRun,
  theme = "light",
}: {
  trial: Trial | undefined;
  loading: boolean;
  error: string | undefined;
  onRun: () => void;
  theme?: Theme;
}) {
  const verdict = trial?.verdict ?? null;

  return (
    <div className="mt-3 space-y-3">
      {trial ? (
        verdict ? (
          <div className="rounded-xl border border-volt/25 bg-volt/[0.06] p-3.5">
            <div className="flex flex-wrap items-center gap-2">
              <Gavel aria-hidden="true" className="h-4 w-4 text-volt" strokeWidth={1.75} />
              <span className="text-sm font-medium text-white">
                {tKey(`cause.${verdict.cause}`)}
              </span>
              <span className="text-xs text-slate-400">
                {t("trial.confidence", { pct: Math.round(verdict.confidence * 100) })}
              </span>
              <span className="text-xs text-slate-400">
                {tKey(`trial.priority.${verdict.priority}`)}
              </span>
              {verdict.time_left_days ? (
                <span className="text-xs text-slate-400">
                  {t("trial.timeLeft", {
                    low: verdict.time_left_days[0],
                    high: verdict.time_left_days[1],
                  })}
                </span>
              ) : null}
              <span className="ml-auto flex gap-1.5">
                {trial.cached ? <ProvenanceTag kind="cached" theme={theme} /> : null}
                {trial.mock ? <ProvenanceTag kind="mock" theme={theme} /> : null}
                {trial.model === RULES_FALLBACK ? (
                  <span className="rounded-full border border-amber-400/40 bg-amber-400/10 px-2 py-0.5 text-[11px] text-amber-200">
                    {t("trial.rulesTag")}
                  </span>
                ) : null}
              </span>
            </div>
            {trial.model === RULES_FALLBACK ? (
              <p className="mt-2 text-xs text-amber-200">{t("trial.rulesNote")}</p>
            ) : null}
            <p className="mt-2 text-sm leading-relaxed text-slate-300">{verdict.reason}</p>
            {verdict.actions.length > 0 ? (
              <div className="mt-2.5">
                <p className="text-xs text-slate-500">{t("trial.actions")}</p>
                <ul className="mt-1 space-y-1 text-sm text-slate-200">
                  {verdict.actions.slice(0, 3).map((action) => (
                    <li key={action} className="flex gap-2">
                      <span aria-hidden="true" className="text-volt">
                        •
                      </span>
                      <span>{action}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {verdict.needs_human_confirmation ? (
              <p className="mt-2 text-xs text-amber-200">{t("trial.needsConfirmation")}</p>
            ) : null}
          </div>
        ) : (
          <p className="rounded-xl border border-amber-400/30 bg-amber-400/10 px-3.5 py-2.5 text-sm text-amber-100">
            {trial.error ? `${t("trial.noVerdict")} (${trial.error})` : t("trial.noVerdict")}
          </p>
        )
      ) : null}

      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={onRun}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-lg border border-volt/50 bg-volt/15 px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-volt/25 disabled:cursor-wait disabled:opacity-70"
        >
          {loading ? (
            <LoaderCircle aria-hidden="true" className="h-4 w-4 animate-spin" strokeWidth={2} />
          ) : (
            <Gavel aria-hidden="true" className="h-4 w-4" strokeWidth={1.75} />
          )}
          {loading ? t("trial.running") : trial ? t("trial.rerun") : t("trial.run")}
        </button>
        {trial ? (
          <Link
            href={`/trials/${trial.trial_id}`}
            className="text-sm text-volt underline-offset-4 hover:underline"
          >
            {t("trial.openCourtroom")}
          </Link>
        ) : null}
        {error ? (
          <p role="alert" className="text-xs text-rose-300">
            {error}
          </p>
        ) : null}
      </div>
    </div>
  );
}
