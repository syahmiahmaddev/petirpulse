"use client";

/**
 * One summary figure (FR-UI-01).
 *
 * A large number with a Lucide line icon in a soft tinted circle beside it. The
 * icon colour is *semantic*, not decorative: it reflects the value, so a card
 * reading zero is green and a card with something to look at is amber or red.
 * Colour on this screen is reserved for health, and the word in the label still
 * carries the meaning (FR-UI-07).
 *
 * `value === null` means "not known yet" and renders the pending label rather
 * than a zero, so an unmeasured value can never be read as a healthy one.
 */

import type { LucideIcon } from "lucide-react";

import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { t } from "@/lib/i18n";

export type SummaryTone = "info" | "ok" | "warning" | "critical" | "neutral";

const TONE_STYLE: Record<SummaryTone, { circle: string; icon: string }> = {
  info: { circle: "bg-blue-50", icon: "text-blue-600" },
  ok: { circle: "bg-emerald-50", icon: "text-emerald-600" },
  warning: { circle: "bg-amber-50", icon: "text-amber-600" },
  critical: { circle: "bg-rose-50", icon: "text-rose-600" },
  neutral: { circle: "bg-slate-100", icon: "text-slate-500" },
};

export interface SummaryCardProps {
  label: string;
  /** `null` renders the pending label instead of a number. */
  value: string | null;
  /** Shown when `value` is null, e.g. "Waiting for live readings". */
  pendingLabel?: string;
  tone: SummaryTone;
  icon: LucideIcon;
}

export default function SummaryCard({
  label,
  value,
  pendingLabel,
  tone,
  icon: Icon,
}: SummaryCardProps) {
  const style = TONE_STYLE[tone];
  const pending = value === null;

  return (
    <Card className="flex items-start gap-4 p-5">
      <span
        aria-hidden="true"
        className={cn("flex h-11 w-11 shrink-0 items-center justify-center rounded-full", style.circle)}
      >
        <Icon className={cn("h-5 w-5", style.icon)} strokeWidth={1.75} />
      </span>

      <div className="min-w-0">
        {/* Reserve two lines so the number sits on the same baseline in every
            card, however long the label is. */}
        <p className="min-h-[2.5rem] text-xs font-medium uppercase leading-tight tracking-wide text-muted-foreground">
          {label}
        </p>
        {pending ? (
          <p className="mt-1 text-sm text-muted-foreground">{pendingLabel ?? t("common.loading")}</p>
        ) : (
          <p className="mt-1 text-3xl font-semibold tabular-nums text-foreground">{value}</p>
        )}
      </div>
    </Card>
  );
}
