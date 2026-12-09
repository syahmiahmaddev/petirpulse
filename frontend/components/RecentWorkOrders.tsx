"use client";

/**
 * Recent work orders with their state (FR-UI-01).
 *
 * Renders **nothing at all** when there are no work orders: the caller passes
 * whatever `GET /api/issues/{id}` returned, and an empty list means the element
 * has no data and is left out rather than drawn as an empty shell.
 *
 * The state is a pill with a dot and a word, so the meaning never depends on
 * colour (FR-UI-07). Rows link only to asset pages, which exist.
 */

import Link from "next/link";

import { StatusPill } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { t, tKey } from "@/lib/i18n";

export interface RecentWorkOrderRow {
  id: number;
  assetId: string | null;
  state: string;
  createdAt: string | null;
}

/** OPEN is the only state that needs attention; closed ones are green. */
function toneFor(state: string): "ok" | "warning" | "info" | "neutral" {
  if (state === "FIXED" || state === "CLOSED") return "ok";
  if (state === "IN_PROGRESS") return "info";
  if (state === "REJECTED") return "neutral";
  return "warning";
}

/** `12 Jan 2026` in UTC — the simulator's clock is UTC (TR-DAT-06). */
function fmtDate(value: string | null): string {
  if (value === null) return t("common.dash");
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return t("common.dash");
  return parsed.toISOString().slice(0, 10);
}

export interface RecentWorkOrdersProps {
  orders: RecentWorkOrderRow[];
  /** Cap on rows shown, newest first. */
  maxRows?: number;
}

export default function RecentWorkOrders({ orders, maxRows = 5 }: RecentWorkOrdersProps) {
  if (orders.length === 0) return null;

  const visible = orders.slice(0, Math.max(maxRows, 0));

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("workOrders.recent")}</CardTitle>
      </CardHeader>

      <CardContent>
        <ul className="divide-y divide-border/60">
          {visible.map((order) => (
            <li
              key={order.id}
              className="flex flex-wrap items-center gap-3 py-3 first:pt-0 last:pb-0"
            >
              <span className="font-medium text-foreground">
                {t("workOrder.number", { id: order.id })}
              </span>
              {order.assetId ? (
                <Link
                  href={`/assets/${encodeURIComponent(order.assetId)}`}
                  className="font-mono text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
                >
                  {order.assetId}
                </Link>
              ) : null}
              <span className="ml-auto">
                <StatusPill variant={toneFor(order.state)}>
                  {tKey(`workOrder.state.${order.state}`)}
                </StatusPill>
              </span>
              <span className="w-full text-xs text-muted-foreground">
                {t("workOrders.created", { date: fmtDate(order.createdAt) })}
              </span>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
