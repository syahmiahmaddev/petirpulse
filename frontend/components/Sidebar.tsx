"use client";

/**
 * Dashboard sidebar (FR-UI-06, FR-NET-06).
 *
 * Dark navy rail carrying the product name and links to pages that actually
 * exist: the ranked list and one entry per configured asset. `/demo` is
 * deliberately absent — it drives the simulator and must stay reachable only by
 * URL.
 *
 * The WebSocket connection state lives here rather than in a top bar so it stays
 * on screen at any window height. A closed channel is worded as "Connection
 * lost, not a machine fault": an operator who sees a red dot on a dashboard must
 * never wonder whether the chiller has failed (rule 3, fail safe not loud).
 *
 * Icons come from lucide-react, so every glyph on the dashboard is from one
 * consistent line-icon set at a consistent 20px.
 */

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Box, ListOrdered, Zap } from "lucide-react";

import { t } from "@/lib/i18n";
import type { Channel, ConnectionStatus } from "@/lib/useLiveEvents";

export interface SidebarProps {
  /** Configured asset ids, from `GET /api/assets`. */
  assets: string[];
  channels: Record<Channel, ConnectionStatus>;
}

const CHANNEL_LABEL: Record<Channel, "conn.stream" | "conn.issues" | "conn.network"> = {
  stream: "conn.stream",
  issues: "conn.issues",
  network: "conn.network",
};

function connectionState(status: ConnectionStatus): { dot: string; text: string; tone: string } {
  if (status === "open") {
    return { dot: "bg-emerald-400", text: t("conn.open"), tone: "text-emerald-300" };
  }
  if (status === "connecting") {
    return { dot: "bg-slate-500", text: t("conn.connecting"), tone: "text-slate-400" };
  }
  return { dot: "bg-amber-400", text: t("conn.retrying"), tone: "text-amber-300" };
}

export default function Sidebar({ assets, channels }: SidebarProps) {
  const pathname = usePathname();
  const anyClosed = Object.values(channels).some((status) => status === "closed");

  const linkClass = (active: boolean): string =>
    `flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors duration-200 ${
      active
        ? "bg-blue-600 font-medium text-white"
        : "text-slate-300 hover:bg-white/5 hover:text-white"
    }`;

  return (
    <aside className="flex w-full shrink-0 flex-col bg-[#0b1a33] lg:w-60 lg:min-h-screen">
      <div className="px-5 py-5">
        <Link href="/" className="flex items-center gap-2.5">
          <span
            aria-hidden="true"
            className="flex h-7 w-7 items-center justify-center rounded-lg bg-blue-600 text-white"
          >
            <Zap className="h-4 w-4" strokeWidth={2} />
          </span>
          <span className="text-base font-semibold tracking-tight text-white">
            {t("app.name")}
          </span>
        </Link>
      </div>

      <nav aria-label="Main" className="flex-1 space-y-6 px-3 pb-6">
        <div className="space-y-1">
          <Link
            href="/"
            aria-current={pathname === "/" ? "page" : undefined}
            className={linkClass(pathname === "/")}
          >
            <ListOrdered className="h-5 w-5 shrink-0" strokeWidth={1.75} />
            <span>{t("nav.rankedAssets")}</span>
          </Link>
        </div>

        {assets.length > 0 ? (
          <div className="space-y-1">
            <p className="px-3 pb-1 text-[11px] font-medium uppercase tracking-wider text-slate-400">
              {t("nav.assets")}
            </p>
            {assets.map((id) => {
              const href = `/assets/${encodeURIComponent(id)}`;
              const active = pathname === href;
              return (
                <Link
                  key={id}
                  href={href}
                  aria-current={active ? "page" : undefined}
                  className={linkClass(active)}
                >
                  <Box className="h-5 w-5 shrink-0" strokeWidth={1.75} />
                  <span className="truncate font-mono text-[13px]">{id}</span>
                </Link>
              );
            })}
          </div>
        ) : null}
      </nav>

      <div className="border-t border-white/10 px-5 py-4">
        <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
          {t("nav.connections")}
        </p>
        <ul className="mt-2.5 space-y-2">
          {(Object.keys(channels) as Channel[]).map((channel) => {
            const state = connectionState(channels[channel]);
            return (
              <li key={channel} className="flex items-center gap-2 text-xs">
                <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${state.dot}`} />
                <span className="text-slate-300">{t(CHANNEL_LABEL[channel])}</span>
                <span className={`ml-auto font-medium ${state.tone}`}>{state.text}</span>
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
    </aside>
  );
}
