import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

/**
 * shadcn/ui Badge with PetirPulse's status variants.
 *
 * Colour is reserved for health: green, amber, red and blue. Provenance labels
 * ("simulated", "cached", "mock", "estimate") deliberately use `neutral`, so a
 * screen can never imply that an estimate is a health signal.
 */
const badgeVariants = cva(
  "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap",
  {
    variants: {
      variant: {
        default: "border-transparent bg-primary text-primary-foreground",
        neutral: "border-border bg-muted text-muted-foreground",
        ok: "border-emerald-400/25 bg-emerald-400/10 text-emerald-300",
        warning: "border-amber-400/30 bg-amber-400/10 text-amber-300",
        critical: "border-rose-400/30 bg-rose-500/10 text-rose-300",
        info: "border-sky-400/25 bg-sky-400/10 text-sky-300",
      },
    },
    defaultVariants: { variant: "default" },
  },
);

export interface BadgeProps
  extends React.ComponentProps<"span">,
    VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, ...props }: BadgeProps) {
  return <span data-slot="badge" className={cn(badgeVariants({ variant }), className)} {...props} />;
}

/**
 * A status badge that pairs a dot with the word.
 *
 * The dot is decorative: the word carries the meaning, so the badge still reads
 * correctly in greyscale or to a colour-blind reviewer (FR-UI-07).
 */
function StatusPill({
  variant,
  children,
  className,
  ...props
}: BadgeProps & { children: React.ReactNode }) {
  const dot =
    variant === "ok"
      ? "bg-emerald-400"
      : variant === "warning"
        ? "bg-amber-400"
        : variant === "critical"
          ? "bg-rose-400 animate-pulse-dot text-rose-400"
          : variant === "info"
            ? "bg-sky-400"
            : "bg-slate-500";
  return (
    <Badge variant={variant} className={className} {...props}>
      <span aria-hidden="true" className={cn("h-1.5 w-1.5 shrink-0 rounded-full", dot)} />
      {children}
    </Badge>
  );
}

export { Badge, StatusPill, badgeVariants };
