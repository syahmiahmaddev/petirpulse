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
  info: { circle: "bg-volt/12 ring-1 ring-volt/25", icon: "text-volt" },
  ok: { circle: "bg-emerald-400/10 ring-1 ring-emerald-400/25", icon: "text-emerald-300" },
  warning: { circle: "bg-amber-400/10 ring-1 ring-amber-400/30", icon: "text-amber-300" },
  critical: { circle: "bg-rose-500/10 ring-1 ring-rose-400/30", icon: "text-rose-300" },
  neutral: { circle: "bg-white/5 ring-1 ring-white/10", icon: "text-slate-400" },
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
    <Card className="flex flex-col gap-5 p-5">
      <div className="flex items-start justify-between gap-3">
        {/* Reserve two lines so the number sits on the same baseline in every
            card, however long the label is. */}
        <p className="min-h-[2.5rem] text-sm leading-snug text-muted-foreground">{label}</p>
        <span
          aria-hidden="true"
          className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-lg", style.circle)}
        >
          <Icon className={cn("h-[18px] w-[18px]", style.icon)} strokeWidth={1.75} />
        </span>
      </div>
      {pending ? (
        <p className="text-sm text-muted-foreground">{pendingLabel ?? t("common.loading")}</p>
      ) : (
        <p className="text-[40px] font-semibold leading-none tracking-[-0.03em] tabular-nums text-white">
          {value}
        </p>
      )}
    </Card>
  );
}
