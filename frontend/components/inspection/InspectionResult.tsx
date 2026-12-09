/**
 * What the API said about one inspection: in line with earlier ones, the first
 * one, or different (with the values that were flagged and why).
 *
 * The numbers shown are the API's own comparison (z-score against earlier
 * records, or % change when there are too few); nothing is recomputed here.
 */

import { CircleAlert, CircleCheck, CircleDot } from "lucide-react";

import { translatorFor, type Locale } from "@/lib/i18n";
import type { InspectionField, MaintenanceRecord } from "@/lib/types";
import { cn } from "@/lib/utils";

export function inspectionFlags(record: MaintenanceRecord, locale: Locale): string[] {
  const { t, tKey } = translatorFor(locale);
  const lines: string[] = [];
  for (const field of record.comparison.flagged_fields as InspectionField[]) {
    const finding = record.comparison.findings[field];
    if (!finding) continue;
    const name = tKey(`insp.field.${field}`);
    if (finding.z !== null && finding.mean !== null) {
      lines.push(
        t("insp.flag.z", { field: name, value: finding.value, z: finding.z, mean: finding.mean }),
      );
    } else if (finding.pct_change !== null) {
      lines.push(
        t("insp.flag.pct", {
          field: name,
          value: finding.value,
          pct: finding.pct_change > 0 ? `+${finding.pct_change}` : finding.pct_change,
          previous: finding.previous ?? finding.mean ?? "",
        }),
      );
    }
  }
  if (record.comparison.condition_worsened && record.comparison.previous_condition) {
    lines.push(
      t("insp.conditionWorse", {
        previous: tKey(`insp.condition.${record.comparison.previous_condition}`),
      }),
    );
  }
  return lines;
}

export default function InspectionResult({
  record,
  locale = "en",
}: {
  record: MaintenanceRecord;
  locale?: Locale;
}) {
  const { t, tKey } = translatorFor(locale);
  const status = record.comparison.status;
  const anomalous = status === "ANOMALOUS";
  const Icon = anomalous ? CircleAlert : status === "NORMAL" ? CircleCheck : CircleDot;
  const flags = inspectionFlags(record, locale);

  return (
    <div
      role="status"
      className={cn(
        "rounded-xl border p-4",
        anomalous
          ? "border-amber-400/40 bg-amber-400/10"
          : "border-emerald-400/30 bg-emerald-400/[0.07]",
      )}
    >
      <div className="flex items-start gap-3">
        <Icon
          aria-hidden="true"
          className={cn("mt-0.5 h-5 w-5 shrink-0", anomalous ? "text-amber-300" : "text-emerald-300")}
          strokeWidth={1.75}
        />
        <div className="min-w-0 space-y-1.5">
          <p className="text-sm font-medium text-white">{tKey(`insp.result.${status}`)}</p>
          {flags.length > 0 ? (
            <ul className="space-y-1 text-sm text-amber-100">
              {flags.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          ) : null}
          {record.issue_id !== null ? (
            <p className="text-xs text-slate-300">
              {record.issue_created
                ? t("insp.issueRaised", { id: record.issue_id })
                : t("insp.issueLinked", { id: record.issue_id })}
            </p>
          ) : null}
        </div>
      </div>
    </div>
  );
}
