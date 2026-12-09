/**
 * Page entrance, in CSS only.
 *
 * Content is rendered visible in the server HTML and a CSS animation lifts it
 * into place. An earlier version used framer-motion variants, which ship the
 * content at `opacity: 0` and rely on JavaScript to reveal it — so a browser
 * extension or a failed chunk could leave the page blank. With CSS the worst
 * case is no animation, never missing content.
 *
 * `prefers-reduced-motion` is handled globally in globals.css.
 */

import { cn } from "@/lib/utils";

export function Stagger({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return <div className={className}>{children}</div>;
}

/** `delay` in milliseconds, for a hand-set order inside one entrance. */
export function StaggerItem({
  children,
  className,
  delay = 0,
}: {
  children: React.ReactNode;
  className?: string;
  delay?: number;
}) {
  return (
    <div
      className={cn("pp-rise", className)}
      style={delay > 0 ? { animationDelay: `${delay}ms` } : undefined}
    >
      {children}
    </div>
  );
}
