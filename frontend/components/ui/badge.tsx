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
        ok: "border-emerald-200 bg-emerald-50 text-emerald-700",
        warning: "border-amber-200 bg-amber-50 text-amber-700",
        critical: "border-rose-200 bg-rose-50 text-rose-700",
        info: "border-sky-200 bg-sky-50 text-sky-700",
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
      ? "bg-emerald-500"
      : variant === "warning"
        ? "bg-amber-500"
        : variant === "critical"
          ? "bg-rose-500"
          : variant === "info"
            ? "bg-sky-500"
            : "bg-slate-400";
  return (
    <Badge variant={variant} className={className} {...props}>
      <span aria-hidden="true" className={cn("h-1.5 w-1.5 shrink-0 rounded-full", dot)} />
      {children}
    </Badge>
  );
}

export { Badge, StatusPill, badgeVariants };
