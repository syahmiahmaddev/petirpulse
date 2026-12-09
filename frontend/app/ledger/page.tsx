"use client";

/**
 * Sustainability Ledger page (Prompt 7: FR-SUS-01..08, TR-SUS-01..04).
 *
 * Every figure is labelled "estimate" with an expandable assumptions drawer
 * showing the exact formula, inputs, and emission factor source & year. If the
 * grid emission factor is not configured, CO2e displays "emission factor not
 * configured" rather than a fabricated number (AI_CODING_RULES rule 7 & 8).
 */

import { useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronUp, Leaf, Info } from "lucide-react";

import AppShell, { PageHeader } from "@/components/AppShell";
import { Card } from "@/components/ui/card";
import { ApiError, getAssets, getLedger } from "@/lib/api";
import type { LedgerMetric, LedgerResponse } from "@/lib/types";
import { useLiveEvents } from "@/lib/useLiveEvents";

function formatMetricValue(metric: LedgerMetric): string {
  if (!metric.available || metric.value === null) {
    return metric.message ?? "Not configured";
  }
  if (metric.unit === "bytes") {
    const b = metric.value;
    if (b < 1024) return `${b.toFixed(0)} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
    return `${(b / (1024 * 1024)).toFixed(2)} MB`;
  }
  if (Number.isInteger(metric.value)) return `${metric.value} ${metric.unit}`;
  return `${metric.value.toFixed(2)} ${metric.unit}`;
}

function LedgerCard({ metric }: { metric: LedgerMetric }) {
  const [open, setOpen] = useState(false);

  return (
    <Card className="flex flex-col justify-between p-5">
      <div>
        <div className="flex items-start justify-between gap-2">
          <h2 className="text-xs font-medium uppercase tracking-wider text-slate-400">
            {metric.title}
          </h2>
          <span className="inline-flex items-center gap-1 rounded-full border border-amber-400/30 bg-amber-400/10 px-2 py-0.5 text-[11px] font-medium text-amber-200">
            <Info className="h-3 w-3" aria-hidden="true" />
            {metric.label || "estimate"}
          </span>
        </div>

        <p
          className={
            metric.available && metric.value !== null
              ? "mt-3 font-mono text-2xl font-semibold text-white"
              : "mt-3 text-sm font-medium text-amber-300"
          }
        >
          {formatMetricValue(metric)}
        </p>
      </div>

      <div className="mt-4 border-t border-border pt-3">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="flex w-full items-center justify-between text-xs font-medium text-slate-400 hover:text-slate-200"
        >
          <span>Assumptions & formula</span>
          {open ? (
            <ChevronUp className="h-4 w-4" aria-hidden="true" />
          ) : (
            <ChevronDown className="h-4 w-4" aria-hidden="true" />
          )}
        </button>

        {open ? (
          <div className="mt-3 space-y-1.5 rounded-lg bg-black/30 p-3 font-mono text-[11px] text-slate-300">
            {Object.entries(metric.assumptions).map(([k, v]) => (
              <div key={k} className="break-words">
                <span className="text-slate-500">{k}:</span>{" "}
                <span>{typeof v === "object" ? JSON.stringify(v) : String(v ?? "null")}</span>
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </Card>
  );
}

export default function LedgerPage() {
  const live = useLiveEvents();
  const [assetIds, setAssetIds] = useState<string[]>([]);
  const [ledger, setLedger] = useState<LedgerResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async (signal: AbortSignal) => {
    try {
      const [assetsRes, ledgerRes] = await Promise.all([
        getAssets(signal).catch(() => ({ assets: [] })),
        getLedger(signal),
      ]);
      setAssetIds(assetsRes.assets.map((a) => a.id));
      setLedger(ledgerRes);
      setError(null);
    } catch (caught) {
      if (signal.aborted) return;
      if (caught instanceof ApiError) setError(caught.message);
      else if (caught instanceof Error) setError(caught.message);
      else setError("Unable to load sustainability ledger");
    } finally {
      if (!signal.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const ef = ledger?.emission_factor;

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
        title="Sustainability Ledger"
        description="Estimated energy, emissions, parts, and callouts saved through early detection and edge filtering."
        aside={
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/30 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-200">
            <Leaf className="h-3.5 w-3.5" aria-hidden="true" />
            All figures are estimates
          </span>
        }
      />

      {error ? (
        <div
          role="alert"
          className="mb-6 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
        >
          {error}
        </div>
      ) : null}

      {/* Emission factor status banner */}
      {ef ? (
        <Card className="mb-6 flex flex-wrap items-center justify-between gap-3 p-4 text-xs">
          <div className="space-y-0.5">
            <p className="font-medium text-slate-200">Grid Emission Factor</p>
            <p className="text-slate-400">
              {ef.configured
                ? `${ef.kg_per_kwh} kg CO2e/kWh — Source: ${ef.source ?? "unspecified"} (${ef.year ?? "year unset"})`
                : ef.message ?? "emission factor not configured"}
            </p>
          </div>
          <span className="rounded-full bg-white/5 px-2.5 py-1 font-mono text-slate-300">
            label: {ledger?.label ?? "estimate"}
          </span>
        </Card>
      ) : null}

      {loading && !ledger ? (
        <p className="text-sm text-slate-400">Loading sustainability ledger…</p>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {(ledger?.metrics ?? []).map((metric) => (
            <LedgerCard key={metric.metric} metric={metric} />
          ))}
        </div>
      )}
    </AppShell>
  );
}
