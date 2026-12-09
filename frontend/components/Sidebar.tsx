"use client";

/**
 * App navigation (FR-UI-06, FR-NET-06).
 *
 * A glass rail on wide screens and a scrolling top bar on narrow ones. It links
 * only to pages that exist: the overview, the ranked dashboard, one entry per
 * configured asset, and the two demo tools.
 *
 * The demo console is listed in its own "Demo" group so a presenter can reach
 * it in one click. It stays safe to list: every simulator write goes through
 * `/api/sim/*`, which the core API refuses unless DEMO_MODE is on (TR-SEC-05).
 * Set NEXT_PUBLIC_HIDE_DEMO_LINKS=true to drop the group for a non-demo build.
 *
 * Connection state is shown only when the page passes it, i.e. on pages that
 * actually hold the WebSocket channels. A closed channel is worded as
 * "Connection lost, not a machine fault" (rule 3, fail safe not loud).
 */

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Box,
  FlaskConical,
  Gauge,
  House,
  LayoutGrid,
  Leaf,
  type LucideIcon,
  RadioTower,
  Smartphone,
} from "lucide-react";

import BrandMark from "@/components/BrandMark";
import { t } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import ThemeToggle from "@/components/ThemeToggle";
import type { Channel, ConnectionStatus } from "@/lib/useLiveEvents";

export interface SidebarProps {
  /** Configured asset ids, from `GET /api/assets`. */
  assets: string[];
  /** Live channel state, only for the channels this page subscribes to. */
  channels?: Partial<Record<Channel, ConnectionStatus>>;
}

const CHANNEL_LABEL: Record<Channel, "conn.stream" | "conn.issues" | "conn.network"> = {
  stream: "conn.stream",
  issues: "conn.issues",
  network: "conn.network",
};

const SHOW_DEMO = process.env.NEXT_PUBLIC_HIDE_DEMO_LINKS !== "true";

function connectionState(status: ConnectionStatus): { dot: string; text: string; tone: string } {
  if (status === "open") {
    return {
      dot: "bg-emerald-400 text-emerald-400 animate-pulse-dot",
      text: t("conn.open"),
      tone: "text-emerald-300",
    };
  }
  if (status === "connecting") {
    return { dot: "bg-slate-500", text: t("conn.connecting"), tone: "text-slate-400" };
  }
  return { dot: "bg-amber-400", text: t("conn.retrying"), tone: "text-amber-300" };
}

function NavLink({
  href,
  icon: Icon,
  label,
  active,
  mono = false,
}: {
  href: string;
  icon: LucideIcon;
  label: string;
  active: boolean;
  mono?: boolean;
}) {
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cn(
        "relative flex shrink-0 items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors duration-200",
        active
          ? "bg-volt/12 text-white"
          : "text-slate-400 hover:bg-white/[0.04] hover:text-slate-100",
      )}
    >
      {active ? (
        <span
          aria-hidden="true"
          className="absolute inset-y-1.5 left-0 hidden w-0.5 rounded-full bg-volt lg:block"
        />
      ) : null}
      <Icon
        className={cn("h-[18px] w-[18px] shrink-0", active ? "text-volt" : "")}
        strokeWidth={1.75}
      />
      <span className={cn("truncate", mono && "font-mono text-[13px]")}>{label}</span>
    </Link>
  );
}

function GroupLabel({ children }: { children: React.ReactNode }) {
  return (
    <p className="hidden px-3 pb-1.5 pt-1 text-xs font-medium text-slate-500 lg:block">
      {children}
    </p>
  );
}

export default function Sidebar({ assets, channels }: SidebarProps) {
  const pathname = usePathname();
  const anyClosed = channels
    ? Object.values(channels).some((status) => status === "closed")
    : false;

  return (
    <aside className="sticky top-0 z-20 flex w-full shrink-0 flex-col border-b border-border bg-background/85 backdrop-blur-xl lg:h-screen lg:w-64 lg:border-b-0 lg:border-r">
      <div className="flex items-center justify-between px-5 py-4 lg:py-5">
        <Link href="/" className="flex items-center gap-2.5">
          <BrandMark size={30} />
          <span className="text-[17px] font-semibold tracking-tight text-white">
            {t("app.name")}
          </span>
        </Link>
        <ThemeToggle />
      </div>

      <nav
        aria-label="Main"
        className="flex gap-1 overflow-x-auto px-3 pb-3 lg:flex-1 lg:flex-col lg:gap-5 lg:overflow-y-auto lg:pb-6"
      >
        <div className="flex gap-1 lg:flex-col">
          <NavLink href="/" icon={House} label={t("nav.home")} active={pathname === "/"} />
          <NavLink
            href="/dashboard"
            icon={Gauge}
            label={t("nav.dashboard")}
            active={pathname === "/dashboard"}
          />
          <NavLink
            href="/network"
            icon={RadioTower}
            label={t("nav.network")}
            active={pathname === "/network"}
          />
          <NavLink
            href="/ledger"
            icon={Leaf}
            label={t("nav.ledger")}
            active={pathname === "/ledger"}
          />
          <NavLink
            href="/phone"
            icon={Smartphone}
            label={t("nav.phone")}
            active={pathname === "/phone"}
          />
        </div>

        {assets.length > 0 ? (
          <div className="flex gap-1 lg:flex-col">
            <GroupLabel>{t("nav.assets")}</GroupLabel>
            {assets.map((id) => {
              const href = `/assets/${encodeURIComponent(id)}`;
              return (
                <NavLink
                  key={id}
                  href={href}
                  icon={Box}
                  label={id}
                  mono
                  active={pathname === href}
                />
              );
            })}
          </div>
        ) : null}

        {SHOW_DEMO ? (
          <div className="flex gap-1 lg:flex-col">
            <GroupLabel>{t("nav.groupDemo")}</GroupLabel>
            <NavLink
              href="/demo"
              icon={FlaskConical}
              label={t("nav.demo")}
              active={pathname === "/demo"}
            />
            <NavLink
              href="/dev/components"
              icon={LayoutGrid}
              label={t("nav.components")}
              active={pathname === "/dev/components"}
            />
          </div>
        ) : null}
      </nav>

      {channels ? (
        <div className="hidden border-t border-border px-5 py-4 lg:block">
          <p className="text-xs font-medium text-slate-500">{t("nav.connections")}</p>
          <ul className="mt-2.5 space-y-2">
            {(Object.keys(channels) as Channel[]).map((channel) => {
              const status = channels[channel];
              if (status === undefined) return null;
              const state = connectionState(status);
              return (
                <li key={channel} className="flex items-center gap-2 text-xs">
                  <span aria-hidden="true" className={cn("h-1.5 w-1.5 rounded-full", state.dot)} />
                  <span className="text-slate-300">{t(CHANNEL_LABEL[channel])}</span>
                  <span className={cn("ml-auto font-medium", state.tone)}>{state.text}</span>
                </li>
              );
            })}
          </ul>

          {anyClosed ? (
            <p role="status" className="mt-3 text-[11px] leading-relaxed text-amber-300">
              {t("conn.closed")}
            </p>
          ) : null}
        </div>
      ) : null}
    </aside>
  );
}
