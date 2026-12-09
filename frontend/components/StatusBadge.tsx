"use client";

/**
 * Status badge (FR-UI-07).
 *
 * The single place a status is rendered. Every variant pairs a mark with a word,
 * so the meaning survives greyscale, a colour-blind reviewer, or a screenshot
 * printed in black and white. Colour is a reinforcement, never the signal.
 *
 * `tone` carries no meaning on its own — it is always accompanied by a mark and
 * `label`, and the label is real text rather than a `title` tooltip.
 *
 * Two themes:
 *
 * - `dark` (default) is the original look, kept so `/demo` and `/dev/components`
 *   are untouched by the dashboard restyle.
 * - `light` is the dashboard's pill: a coloured dot plus the word on a tinted
 *   background. The dot is decorative; the word still carries the meaning, so
 *   FR-UI-07 holds without a glyph.
 */

import { t } from "@/lib/i18n";
import { Badge, StatusPill } from "@/components/ui/badge";

export type Tone = "ok" | "warning" | "critical" | "neutral" | "info";
export type Theme = "dark" | "light";

interface ToneStyle {
  chip: string;
  icon: string;
  glyph: string;
}

const TONE_STYLE: Record<Tone, ToneStyle> = {
  ok: {
    chip: "border-emerald-500/40 bg-emerald-500/10 text-emerald-200",
    icon: "text-emerald-400",
    glyph: "✓",
  },
  warning: {
    chip: "border-amber-500/40 bg-amber-500/10 text-amber-200",
    icon: "text-amber-400",
    glyph: "!",
  },
  critical: {
    chip: "border-rose-500/40 bg-rose-500/10 text-rose-200",
    icon: "text-rose-400",
    glyph: "▲",
  },
  neutral: {
    chip: "border-slate-600/60 bg-slate-800/80 text-slate-300",
    icon: "text-slate-400",
    glyph: "•",
  },
  info: {
    chip: "border-sky-500/40 bg-sky-500/10 text-sky-200",
    icon: "text-sky-400",
    glyph: "◔",
  },
};

export interface StatusBadgeProps {
  tone: Tone;
  label: string;
  /** Overrides the tone's default glyph; the label must still carry the meaning. */
  glyph?: string;
  size?: "sm" | "md";
  title?: string;
  /** Visual theme. Defaults to `dark` so existing callers are unchanged. */
  theme?: Theme;
}

export default function StatusBadge({
  tone,
  label,
  glyph,
  size = "sm",
  title,
  theme = "dark",
}: StatusBadgeProps) {
  const style = TONE_STYLE[tone];

  if (theme === "light") {
    // The light theme is the shadcn pill: a dot plus the word.
    return (
      <StatusPill variant={tone} title={title} className={size === "md" ? "text-sm" : undefined}>
        {label}
      </StatusPill>
    );
  }

  const padding = size === "md" ? "px-2.5 py-1 text-sm" : "px-2 py-0.5 text-xs";

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border font-medium ${padding} ${style.chip}`}
      title={title}
    >
      <span aria-hidden="true" className={`font-bold leading-none ${style.icon}`}>
        {glyph ?? style.glyph}
      </span>
      <span>{label}</span>
    </span>
  );
}

/** Map a sensor trust value to a badge. Unknown values fail safe to neutral. */
export function TrustBadge({ trust, theme }: { trust: string; theme?: Theme }) {
  if (trust === "TRUSTED") return <StatusBadge tone="ok" label={t("status.trusted")} theme={theme} />;
  if (trust === "SUSPECT") return <StatusBadge tone="warning" label={t("status.suspect")} theme={theme} />;
  if (trust === "UNTRUSTED") {
    return <StatusBadge tone="critical" label={t("status.untrusted")} theme={theme} />;
  }
  return <StatusBadge tone="neutral" label={t("status.unknown")} glyph="?" theme={theme} />;
}

/** Map the backend's computed SPD status to a badge. */
export function SpdStatusBadge({ status, theme }: { status: string; theme?: Theme }) {
  if (status === "OK") return <StatusBadge tone="ok" label={t("status.ok")} theme={theme} />;
  if (status === "WARNING") return <StatusBadge tone="warning" label={t("status.warning")} theme={theme} />;
  if (status === "CRITICAL") return <StatusBadge tone="critical" label={t("status.critical")} theme={theme} />;
  return <StatusBadge tone="neutral" label={t("status.unknown")} glyph="?" theme={theme} />;
}

/** Map an issue status to a badge. */
export function IssueStatusBadge({ status, theme }: { status: string; theme?: Theme }) {
  if (status === "AWAITING_TRIAL") {
    return <StatusBadge tone="info" label={t("issue.status.AWAITING_TRIAL")} glyph="◔" theme={theme} />;
  }
  if (status === "WORK_ORDER") {
    return <StatusBadge tone="warning" label={t("issue.status.WORK_ORDER")} theme={theme} />;
  }
  if (status === "MONITOR") {
    return <StatusBadge tone="info" label={t("issue.status.MONITOR")} glyph="◔" theme={theme} />;
  }
  if (status === "HUMAN_REVIEW") {
    return <StatusBadge tone="warning" label={t("issue.status.HUMAN_REVIEW")} glyph="?" theme={theme} />;
  }
  if (status === "RESOLVED") {
    return <StatusBadge tone="ok" label={t("issue.status.RESOLVED")} theme={theme} />;
  }
  if (status === "REJECTED") {
    return <StatusBadge tone="neutral" label={t("issue.status.REJECTED")} glyph="✕" theme={theme} />;
  }
  return <StatusBadge tone="neutral" label={status} glyph="?" theme={theme} />;
}

/** Map a link state to a badge. */
export function LinkStateBadge({ state, theme }: { state: string; theme?: Theme }) {
  if (state === "UP") return <StatusBadge tone="ok" label="UP" theme={theme} />;
  if (state === "DEGRADED") return <StatusBadge tone="warning" label="DEGRADED" theme={theme} />;
  if (state === "DOWN") return <StatusBadge tone="critical" label="DOWN" theme={theme} />;
  return <StatusBadge tone="neutral" label={t("status.unknown")} glyph="?" theme={theme} />;
}

/**
 * A provenance label (AI_CODING_RULES rule 7).
 *
 * "simulated", "cached", "mock" and "estimate" are mandatory and always visible;
 * they are rendered by this component so a screen cannot quietly omit one.
 *
 * Provenance is deliberately **not** a status: it is always neutral, so the only
 * colour on a screen belongs to health (green / amber / red / blue).
 */
export function ProvenanceTag({
  kind,
  theme = "dark",
}: {
  kind: "simulated" | "cached" | "mock" | "estimate";
  theme?: Theme;
}) {
  const label =
    kind === "simulated"
      ? t("label.simulated")
      : kind === "cached"
        ? t("label.cached")
        : kind === "mock"
          ? t("label.mock")
          : t("ledger.estimate");

  if (theme === "light") {
    return (
      <Badge variant="neutral" className="px-2 py-0.5 text-[11px]">
        {label}
      </Badge>
    );
  }

  const tone =
    kind === "simulated"
      ? "border-amber-500/50 bg-amber-500/15 text-amber-200"
      : "border-slate-500/60 bg-slate-800/80 text-slate-300";

  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${tone}`}
    >
      {label}
    </span>
  );
}
