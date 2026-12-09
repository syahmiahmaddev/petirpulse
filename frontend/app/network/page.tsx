"use client";

/**
 * 5G & Edge Panel (Prompt 5: FR-NET-03..08, FR-UI-04, AT-04).
 *
 * Every simulated 5G element (nodes, slice, lanes, edge counters) carries a
 * visible "Simulated" tag (AI_CODING_RULES rule 7). When any node is DOWN, the
 * page states "Connection lost, not a machine fault" and shows connectivity
 * tickets instead of blaming machinery.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowDownToLine,
  CheckCircle2,
  Radio,
  WifiOff,
} from "lucide-react";

import AppShell, { PageHeader } from "@/components/AppShell";
import { ProvenanceTag } from "@/components/StatusBadge";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ApiError, getAssets, getLinkStatus } from "@/lib/api";
import type { LinkState, NetworkNode, NetworkResponse } from "@/lib/types";
import { useLiveEvents } from "@/lib/useLiveEvents";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function LinkStatePill({ state }: { state: LinkState }) {
  if (state === "UP") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium text-emerald-300">
        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
        UP
      </span>
    );
  }
  if (state === "DEGRADED") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-medium text-amber-300">
        <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
        DEGRADED
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-500/15 px-2.5 py-0.5 text-xs font-medium text-rose-300">
      <WifiOff className="h-3.5 w-3.5" aria-hidden="true" />
      DOWN
    </span>
  );
}

export default function NetworkPage() {
  const live = useLiveEvents();
  const [assetIds, setAssetIds] = useState<string[]>([]);
  const [network, setNetwork] = useState<NetworkResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async (signal: AbortSignal) => {
    try {
      const [assetsRes, linkRes] = await Promise.all([
        getAssets(signal).catch(() => ({ assets: [] })),
        getLinkStatus(signal),
      ]);
      setAssetIds(assetsRes.assets.map((a) => a.id));
      setNetwork(linkRes);
      setError(null);
    } catch (caught) {
      if (signal.aborted) return;
      if (caught instanceof ApiError) setError(caught.message);
      else if (caught instanceof Error) setError(caught.message);
      else setError("Unable to load 5G & edge status");
    } finally {
      if (!signal.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    const timer = window.setInterval(() => {
      const c = new AbortController();
      void load(c.signal);
    }, 5000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [load]);

  // Merge REST nodes with live /ws/network frames
  const nodes: NetworkNode[] = useMemo(() => {
    const byId = new Map<string, NetworkNode>();
    for (const node of network?.nodes ?? []) byId.set(node.node_id, node);
    for (const [nodeId, liveNode] of Object.entries(live.store.links)) {
      byId.set(nodeId, {
        node_id: nodeId,
        state: liveNode.state,
        signal_dbm: liveNode.signal_dbm,
        latency_ms: liveNode.latency_ms,
        loss_pct: liveNode.loss_pct,
        ts: byId.get(nodeId)?.ts ?? null,
        simulated: liveNode.simulated,
      });
    }
    return [...byId.values()].sort((a, b) => a.node_id.localeCompare(b.node_id));
  }, [network, live.store.links]);

  const downNodes = useMemo(() => nodes.filter((n) => n.state === "DOWN"), [nodes]);

  const rawBytes = live.store.bytes?.raw_bytes ?? network?.bytes.raw_bytes ?? 0;
  const summaryBytes = live.store.bytes?.summary_bytes ?? network?.bytes.summary_bytes ?? 0;
  const reductionPct =
    rawBytes > 0 ? Math.max(0, 100 * (1 - summaryBytes / rawBytes)) : network?.bytes.reduction_pct ?? null;

  const machineLane = network?.lanes?.MACHINE;
  const tenantLane = network?.lanes?.TENANT;
  const tickets = network?.connectivity_tickets ?? [];

  return (
    <AppShell
      assets={assetIds}
      channels={{
        stream: live.stream.status,
        issues: live.issues.status,
        network: live.network.status,
      }}
    >
      <PageHeader
        title="5G & Edge Panel"
        description="Simulated 5G sensor links, network slice lanes, and measured edge-to-cloud data reduction."
        aside={<ProvenanceTag kind="simulated" />}
      />

      {error ? (
        <div
          role="alert"
          className="mb-6 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
        >
          {error}
        </div>
      ) : null}

      {downNodes.length > 0 ? (
        <div
          role="status"
          className="mb-6 flex items-start gap-3 rounded-xl border border-amber-400/40 bg-amber-500/10 px-4 py-3.5 text-amber-200"
        >
          <WifiOff className="mt-0.5 h-5 w-5 shrink-0 text-amber-300" aria-hidden="true" />
          <div className="space-y-1">
            <p className="text-sm font-semibold">Connection lost, not a machine fault</p>
            <p className="text-xs text-amber-200/80">
              Silent node(s): {downNodes.map((n) => n.node_id).join(", ")}. Connectivity ticket
              logged; zero machine issues raised (AT-04).
            </p>
          </div>
        </div>
      ) : null}

      {/* Data-reduction & slice lanes */}
      <div className="grid gap-4 md:grid-cols-3">
        <Card className="p-5">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-slate-400">
              <ArrowDownToLine className="h-4 w-4 text-volt" aria-hidden="true" />
              Edge Data Reduction
            </span>
            <ProvenanceTag kind="simulated" />
          </div>
          <p className="mt-3 font-mono text-3xl font-semibold text-white">
            {reductionPct !== null ? `${reductionPct.toFixed(1)}%` : "—"}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Target ≥ 90% (measured, not assumed)
          </p>
          <div className="mt-4 grid grid-cols-2 gap-2 border-t border-border pt-3 text-xs">
            <div>
              <p className="text-slate-500">Raw bytes</p>
              <p className="font-mono text-slate-200">{formatBytes(rawBytes)}</p>
            </div>
            <div>
              <p className="text-slate-500">Summary bytes</p>
              <p className="font-mono text-slate-200">{formatBytes(summaryBytes)}</p>
            </div>
          </div>
        </Card>

        <Card className="p-5">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-slate-400">
              <Radio className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              Machine Lane (Slice)
            </span>
            <ProvenanceTag kind="simulated" />
          </div>
          <p className="mt-3 font-mono text-2xl font-semibold text-white">
            {formatBytes(machineLane?.summary_bytes ?? summaryBytes)}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Isolated telemetry summaries & surge events from edge to core.
          </p>
          <p className="mt-3 text-xs text-slate-500">
            Raw equivalent: {formatBytes(machineLane?.raw_bytes ?? rawBytes)}
          </p>
        </Card>

        <Card className="p-5">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-slate-400">
              <Activity className="h-4 w-4 text-sky-400" aria-hidden="true" />
              Tenant Lane (Slice)
            </span>
            <ProvenanceTag kind="simulated" />
          </div>
          <p className="mt-3 font-mono text-2xl font-semibold text-white">
            {formatBytes(tenantLane?.summary_bytes ?? 0)}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Separate tenant & operator traffic lane (isolated from machine telemetry).
          </p>
          <p className="mt-3 text-xs text-slate-500">
            Raw equivalent: {formatBytes(tenantLane?.raw_bytes ?? 0)}
          </p>
        </Card>
      </div>

      {/* LinkPanel per node */}
      <Card className="mt-6">
        <CardHeader className="flex flex-row items-center justify-between">
          <div>
            <CardTitle>5G Sensor Nodes (LinkPanel)</CardTitle>
            <p className="mt-1 text-xs text-slate-400">
              Per-node simulated signal strength, latency, and packet loss.
            </p>
          </div>
          <ProvenanceTag kind="simulated" />
        </CardHeader>
        <div className="overflow-x-auto px-5 pb-5">
          {loading && nodes.length === 0 ? (
            <p className="py-6 text-sm text-slate-400">Loading node telemetry…</p>
          ) : nodes.length === 0 ? (
            <p className="py-6 text-sm text-slate-400">
              No node link heartbeats received yet. Start a scenario from Demo Console.
            </p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Node</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Signal (dBm)</TableHead>
                  <TableHead>Latency (ms)</TableHead>
                  <TableHead>Loss (%)</TableHead>
                  <TableHead>Source</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {nodes.map((node) => (
                  <TableRow key={node.node_id}>
                    <TableCell className="font-mono text-slate-100">{node.node_id}</TableCell>
                    <TableCell>
                      <LinkStatePill state={node.state} />
                    </TableCell>
                    <TableCell className="font-mono text-slate-200">
                      {node.signal_dbm.toFixed(1)} dBm
                    </TableCell>
                    <TableCell className="font-mono text-slate-200">
                      {node.latency_ms.toFixed(1)} ms
                    </TableCell>
                    <TableCell className="font-mono text-slate-200">
                      {node.loss_pct.toFixed(2)}%
                    </TableCell>
                    <TableCell>
                      <ProvenanceTag kind="simulated" />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </div>
      </Card>

      {/* Connectivity tickets */}
      {tickets.length > 0 ? (
        <Card className="mt-6 p-5">
          <h2 className="text-sm font-semibold text-white">Connectivity Tickets</h2>
          <ul className="mt-3 space-y-2 text-xs text-slate-300">
            {tickets.map((tk) => (
              <li
                key={tk.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-white/[0.02] px-3 py-2"
              >
                <span className="font-mono text-amber-300">
                  #{tk.id} · {tk.asset_id}
                </span>
                <span className="flex-1 text-slate-300">{tk.reason}</span>
                <span className="rounded bg-white/10 px-2 py-0.5 font-medium text-slate-200">
                  {tk.status}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      ) : null}
    </AppShell>
  );
}
