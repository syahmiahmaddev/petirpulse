"use client";

/**
 * Shared frame for every in-app page: the sidebar plus a padded main column.
 *
 * Pages that already fetch `GET /api/assets` pass the ids in. Pages that do not
 * (the demo console, the component preview) leave `assets` out and the shell
 * fetches the list itself, so the asset links are present everywhere without
 * each page repeating the call. A failed fetch just leaves the group out.
 */

import { useEffect, useState } from "react";

import Sidebar from "@/components/Sidebar";
import { getAssets } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { Channel, ConnectionStatus } from "@/lib/useLiveEvents";

export interface AppShellProps {
  assets?: string[];
  channels?: Partial<Record<Channel, ConnectionStatus>>;
  children: React.ReactNode;
  className?: string;
}

export default function AppShell({ assets, channels, children, className }: AppShellProps) {
  const [fetched, setFetched] = useState<string[]>([]);

  useEffect(() => {
    if (assets !== undefined) return;
    const controller = new AbortController();
    getAssets(controller.signal)
      .then((response) => setFetched(response.assets.map((asset) => asset.id)))
      .catch(() => undefined);
    return () => controller.abort();
  }, [assets]);

  return (
    <div className="flex min-h-screen flex-col lg:flex-row">
      <Sidebar assets={assets ?? fetched} channels={channels} />
      <main className={cn("min-w-0 flex-1 px-5 py-8 sm:px-8 lg:px-12 lg:py-10", className)}>
        <div className="mx-auto w-full max-w-[1240px]">{children}</div>
      </main>
    </div>
  );
}

/** Page title block, shared so every screen opens the same way. */
export function PageHeader({
  title,
  description,
  aside,
  children,
}: {
  title: React.ReactNode;
  description?: React.ReactNode;
  aside?: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0 space-y-2">
        <h1 className="text-[28px] font-semibold leading-tight tracking-[-0.02em] text-white sm:text-[32px]">
          {title}
        </h1>
        {description ? (
          <p className="max-w-2xl text-[15px] leading-relaxed text-muted-foreground">
            {description}
          </p>
        ) : null}
        {children}
      </div>
      {aside ? <div className="flex flex-wrap items-center gap-2">{aside}</div> : null}
    </header>
  );
}
