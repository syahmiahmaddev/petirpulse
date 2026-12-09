"use client";

/**
 * Active issues, newest-ranked first (FR-UI-01, FR-RK-06).
 *
 * One row per open issue: the asset, the issue type, its failure risk and the
 * projected time to failure. Everything comes from `GET /api/issues` (merged
 * with live `issue_created` / `issue_updated` frames by the caller); nothing is
 * derived beyond formatting.
 *
 * On "severity": the API has no severity field and `config.yaml` defines no
 * severity bands, so this shows the real `failure_risk` term instead of a
 * invented scale. The bar is deliberately neutral — colour on this screen is
 * reserved for health status, and a band would need a threshold that does not
 * exist in config (rule 6, rule 9).
 */

import Link from "next/link";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { t, tKey } from "@/lib/i18n";
import type { IssueSummary } from "@/lib/types";

function clamp01(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.min(1, Math.max(0, value));
}

function pct(value: number): string {
  return `${Math.round(clamp01(value) * 100)}%`;
}

function fmtDays(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return t("common.dash");
  return value >= 10 ? value.toFixed(0) : value.toFixed(1);
}

/** The projected range, or a plain statement that there is none. */
function timeLeftText(issue: IssueSummary): string {
  const { low, high } = issue.time_left_days;
  if (low === null && high === null) return t("ranked.timeLeft.unknown");
  if (low !== null && high !== null) {
    return t("ranked.timeLeft.range", { low: fmtDays(low), high: fmtDays(high) });
  }
  const single = low ?? high;
  return single === null
    ? t("ranked.timeLeft.unknown")
    : t("ranked.timeLeft.days", { days: fmtDays(single) });
}

export interface ActiveIssuesProps {
  /** Open issues, already ranked best-first by the caller (FR-RK-05). */
  issues: IssueSummary[];
  /** Cap on rows shown. */
  maxRows?: number;
}

export default function ActiveIssues({ issues, maxRows = 5 }: ActiveIssuesProps) {
  if (issues.length === 0) return null;

  const visible = issues.slice(0, Math.max(maxRows, 0));
  const rest = issues.length - visible.length;

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("issues.active")}</CardTitle>
      </CardHeader>

      <CardContent>
        <ul className="divide-y divide-border/60">
          {visible.map((issue) => (
            <li key={issue.id} className="py-3.5 first:pt-0 last:pb-0">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <Link
                  href={`/assets/${encodeURIComponent(issue.asset_id)}`}
                  className="font-medium text-foreground underline-offset-4 hover:underline"
                >
                  {issue.asset_id}
                </Link>
                <span className="text-xs text-muted-foreground">
                  {tKey(`kind.${issue.kind}`)}
                </span>
                <span className="ml-auto text-xs text-muted-foreground">
                  {t("ranked.timeLeft")}:{" "}
                  <span className="font-medium text-foreground">{timeLeftText(issue)}</span>
                </span>
              </div>

              <div className="mt-2 flex items-center gap-3">
                <span className="shrink-0 text-xs text-muted-foreground">
                  {t("ranked.component.failureRisk")}
                </span>
                <div
                  className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted"
                  role="img"
                  aria-label={`${t("ranked.component.failureRisk")} ${pct(issue.failure_risk)}`}
                >
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-volt to-trace"
                    style={{ width: `${clamp01(issue.failure_risk) * 100}%` }}
                  />
                </div>
                <span className="shrink-0 text-xs font-medium tabular-nums text-foreground">
                  {pct(issue.failure_risk)}
                </span>
              </div>
            </li>
          ))}
        </ul>

        {rest > 0 ? (
          <p className="mt-3 text-xs text-muted-foreground">
            {t("issues.moreNotShown", { count: rest })}
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}
