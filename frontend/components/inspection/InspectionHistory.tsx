/**
 * An asset's inspection history, newest first, with each record's comparison
 * as it was when saved. Flagged values are written out, not just coloured.
 */

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import InspectionEditor from "@/components/inspection/InspectionEditor";
import { inspectionFlags } from "@/components/inspection/InspectionResult";
import { t, tKey } from "@/lib/i18n";
import type { MaintenanceRecord } from "@/lib/types";
import { cn } from "@/lib/utils";

const BADGE: Record<string, string> = {
  FIRST_RECORD: "border-white/15 bg-white/5 text-slate-300",
  NORMAL: "border-emerald-400/30 bg-emerald-400/10 text-emerald-300",
  ANOMALOUS: "border-amber-400/40 bg-amber-400/10 text-amber-200",
};

function when(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? iso
    : date.toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }) +
        " UTC";
}

function value(record: MaintenanceRecord, field: "vibration_mm_s" | "temp_c" | "current_a") {
  const raw = record[field];
  return raw === null ? "—" : raw;
}

export default function InspectionHistory({
  records,
  children,
  onChanged,
}: {
  records: MaintenanceRecord[];
  /** When given, each record can be edited or deleted; called after a change. */
  onChanged?: () => void;
  /** The form, shown under the list. */
  children?: React.ReactNode;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("insp.history")}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {records.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("insp.historyEmpty")}</p>
        ) : (
          <ol className="space-y-2.5">
            {records.map((record) => {
              const flags = inspectionFlags(record, "en");
              return (
                <li
                  key={record.id}
                  className="rounded-xl border border-border bg-black/20 px-4 py-3"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={cn(
                        "rounded-full border px-2 py-0.5 text-xs font-medium",
                        BADGE[record.comparison.status],
                      )}
                    >
                      {tKey(`insp.badge.${record.comparison.status}`)}
                    </span>
                    <span className="text-sm text-white">
                      {tKey(`insp.action.${record.action_taken}`)}
                    </span>
                    <span className="text-xs text-slate-500">
                      {t("insp.by", { name: record.technician })}
                    </span>
                    <span className="ml-auto text-xs text-slate-500">{when(record.recorded_at)}</span>
                  </div>
                  <dl className="mt-2 grid grid-cols-4 gap-2 text-xs">
                    {(
                      [
                        ["insp.field.vibration_mm_s", value(record, "vibration_mm_s"), "mm/s"],
                        ["insp.field.temp_c", value(record, "temp_c"), "°C"],
                        ["insp.field.current_a", value(record, "current_a"), "A"],
                        ["insp.condition", tKey(`insp.condition.${record.condition}`), ""],
                      ] as const
                    ).map(([label, shown, unit]) => (
                      <div key={label}>
                        <dt className="text-slate-500">{t(label)}</dt>
                        <dd className="mt-0.5 tabular-nums text-slate-200">
                          {shown}
                          {shown !== "—" && unit ? ` ${unit}` : ""}
                        </dd>
                      </div>
                    ))}
                  </dl>
                  {flags.length > 0 ? (
                    <ul className="mt-2 space-y-0.5 text-xs text-amber-200">
                      {flags.map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                  ) : null}
                  {record.notes ? (
                    <p className="mt-2 text-sm text-slate-300">{record.notes}</p>
                  ) : null}
                  {onChanged ? (
                    <InspectionEditor key={`${record.id}-${record.recorded_at}-${record.notes}`} record={record} onChanged={onChanged} />
                  ) : null}
                </li>
              );
            })}
          </ol>
        )}
        {children}
      </CardContent>
    </Card>
  );
}
