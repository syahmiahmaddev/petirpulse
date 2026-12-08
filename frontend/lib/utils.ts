import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

/**
 * Merge conditional class names, with later Tailwind utilities winning.
 *
 * The standard shadcn/ui helper: components accept a `className` that must be
 * able to override their own defaults, and `twMerge` is what makes that work
 * (`cn("p-2", "p-4")` yields `p-4`, not both).
 */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
