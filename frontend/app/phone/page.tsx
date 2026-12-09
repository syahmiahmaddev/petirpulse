"use client";

/**
 * Mobile-first Technician Phone Page (Prompt 5: FR-UI-05, AT-12).
 *
 * Subscribes to /ws/issues and /ws/network so work orders appear live within
 * 10 seconds on a real 5G smartphone. Supports bilingual EN/BM summaries and
 * direct technician actions: Start work, Mark as fixed, and Record finding.
 *
 * Honesty rule (Prompt 5): tag "Real 5G link" ONLY when opened over a cellular
 * connection (`navigator.connection.type === "cellular"`).
 */

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  ClipboardCheck,
  Gauge,
  Languages,
  Play,
  Signal,
  Sparkles,
  WifiOff,
  Wrench,
} from "lucide-react";

import {
  ApiError,
  getIssue,
  getIssues,
  getWorkOrder,
  patchWorkOrder,
  postDemoTechnicianSeed,
  postWorkOrderDelivered,
  postWorkOrderFeedback,
} from "@/lib/api";
import InspectionForm from "@/components/inspection/InspectionForm";
import ThemeToggle from "@/components/ThemeToggle";
import type { IssueSummary, WorkOrder } from "@/lib/types";
import { useLiveEvents } from "@/lib/useLiveEvents";

interface PhoneWorkOrderItem {
  order: WorkOrder;
  issue: IssueSummary | null;
}

type Lang = "en" | "ms";

interface NavigatorWithConnection extends Navigator {
  connection?: { type?: string; effectiveType?: string };
}

const COPY: Record<
  Lang,
  {
    title: string;
    subtitle: string;
    empty: string;
    startWork: string;
    markFixed: string;
    recordFinding: string;
    logInspection: string;
    submitFinding: string;
    causeLabel: string;
    notesLabel: string;
    falseAlarm: string;
    connLost: string;
    live: string;
    reconnecting: string;
    real5g: string;
    savedFinding: string;
    loadDemo: string;
    loadingDemo: string;
    demoHint: string;
    demoTag: string;
    demoNone: string;
  }
> = {
  en: {
    title: "Technician Field Feed",
    subtitle: "Live work orders from PetirPulse Core",
    empty: "No active work orders right now.",
    startWork: "Start work",
    markFixed: "Mark as fixed",
    recordFinding: "Record finding",
    logInspection: "Log inspection readings",
    submitFinding: "Save finding",
    causeLabel: "Confirmed cause",
    notesLabel: "Technician notes",
    falseAlarm: "Mark as false alarm",
    connLost: "Connection lost, not a machine fault",
    live: "Live",
    reconnecting: "Reconnecting…",
    real5g: "Real 5G link",
    savedFinding: "Finding saved to learning loop.",
    loadDemo: "Load demo jobs",
    loadingDemo: "Loading demo jobs…",
    demoHint: "Demo jobs are labelled and never count in the impact ledger.",
    demoTag: "Demo data",
    demoNone: "The demo jobs are already loaded.",
  },
  ms: {
    title: "Suapan Juruteknik Lapangan",
    subtitle: "Arahan kerja langsung daripada PetirPulse Core",
    empty: "Tiada arahan kerja aktif buat masa ini.",
    startWork: "Mula kerja",
    markFixed: "Tanda selesai dibaiki",
    recordFinding: "Rekod dapatan",
    logInspection: "Catat bacaan pemeriksaan",
    submitFinding: "Simpan dapatan",
    causeLabel: "Punca disahkan",
    notesLabel: "Nota juruteknik",
    falseAlarm: "Tanda sebagai amaran palsu",
    connLost: "Sambungan terputus, bukan kerosakan mesin",
    live: "Langsung",
    reconnecting: "Menyambung semula…",
    real5g: "Pautan 5G sebenar",
    savedFinding: "Dapatan disimpan ke gelung pembelajaran.",
    loadDemo: "Muat kerja demo",
    loadingDemo: "Memuat kerja demo…",
    demoHint: "Kerja demo dilabel dan tidak dikira dalam lejar impak.",
    demoTag: "Data demo",
    demoNone: "Kerja demo sudah dimuat.",
  },
};

export default function PhonePage() {
  const live = useLiveEvents();
  const [lang, setLang] = useState<Lang>("en");
  const [items, setItems] = useState<PhoneWorkOrderItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [feedbackOpenId, setFeedbackOpenId] = useState<number | null>(null);
  const [cause, setCause] = useState("LIGHTNING_DAMAGE");
  const [notes, setNotes] = useState("");
  const [falseAlarm, setFalseAlarm] = useState(false);
  const [feedbackSavedId, setFeedbackSavedId] = useState<number | null>(null);
  const [isCellular, setIsCellular] = useState(false);
  const [inspectionOpenId, setInspectionOpenId] = useState<number | null>(null);
  const [seeding, setSeeding] = useState(false);
  const [seedNote, setSeedNote] = useState<string | null>(null);

  const text = COPY[lang];

  useEffect(() => {
    const nav = navigator as NavigatorWithConnection;
    if (nav.connection?.type === "cellular") {
      setIsCellular(true);
    }
  }, []);

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const issuesRes = await getIssues(signal);
      const top = issuesRes.issues.slice(0, 15);
      const details = await Promise.all(
        top.map((i) => getIssue(i.id, signal).catch(() => null)),
      );
      const collected: PhoneWorkOrderItem[] = [];
      for (const detail of details) {
        if (!detail) continue;
        const issueSummary = top.find((x) => x.id === detail.id) ?? null;
        const fullOrders = await Promise.all(
          (detail.work_orders ?? []).map((brief) =>
            getWorkOrder(brief.id, signal).catch(() => ({
              id: brief.id,
              issue_id: detail.id,
              asset_id: detail.asset_id,
              state: brief.state,
              created_at: brief.created_at,
              sent_at: null,
              fixed_at: brief.fixed_at,
              recovered_at: brief.recovered_at,
              summary_en: null,
              summary_ms: null,
              recovery: null,
            })),
          ),
        );
        for (const order of fullOrders) {
          collected.push({ order, issue: issueSummary });
        }
      }
      collected.sort((a, b) => (b.order.created_at ?? "").localeCompare(a.order.created_at ?? ""));
      setItems(collected);
      // FR-NET-07: confirm receipt of every order this phone now holds; the
      // first confirmation stamps sent_at, later ones change nothing.
      for (const item of collected) {
        if (item.order.id > 0 && !item.order.sent_at) {
          postWorkOrderDelivered(item.order.id).catch(() => undefined);
        }
      }
      setError(null);
    } catch (caught) {
      if (signal?.aborted) return;
      if (caught instanceof ApiError) setError(caught.message);
      else if (caught instanceof Error) setError(caught.message);
      else setError("Unable to load work orders");
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  // Merge live WebSocket work orders in real time (AT-12: < 10s delivery)
  const mergedItems = useMemo(() => {
    const byId = new Map<number, PhoneWorkOrderItem>();
    for (const item of items) byId.set(item.order.id, item);
    for (const liveOrder of Object.values(live.store.workOrders)) {
      const prev = byId.get(liveOrder.id);
      const liveIssue = live.store.issues[liveOrder.issue_id] ?? prev?.issue ?? null;
      byId.set(liveOrder.id, { order: liveOrder, issue: liveIssue });
    }
    return [...byId.values()].sort((a, b) =>
      (b.order.created_at ?? "").localeCompare(a.order.created_at ?? ""),
    );
  }, [items, live.store.workOrders, live.store.issues]);

  const anyLinkDown = useMemo(
    () => Object.values(live.store.links).some((l) => l.state === "DOWN"),
    [live.store.links],
  );
  const wsClosed = live.issues.status === "closed";

  async function handleLoadDemo() {
    setSeeding(true);
    setSeedNote(null);
    try {
      const result = await postDemoTechnicianSeed();
      if (result.work_orders_created.length === 0) setSeedNote(text.demoNone);
      await load();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : String(caught));
    } finally {
      setSeeding(false);
    }
  }

  async function handleTransition(orderId: number, state: "IN_PROGRESS" | "FIXED") {
    setBusyId(orderId);
    setError(null);
    try {
      const updated = await patchWorkOrder(orderId, state);
      setItems((prev) =>
        prev.map((item) => (item.order.id === orderId ? { ...item, order: updated } : item)),
      );
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Failed to update work order");
    } finally {
      setBusyId(null);
    }
  }

  async function handleSubmitFeedback(orderId: number) {
    setBusyId(orderId);
    setError(null);
    try {
      await postWorkOrderFeedback(orderId, {
        confirmed_cause: cause,
        notes,
        false_alarm: falseAlarm,
      });
      setFeedbackSavedId(orderId);
      setFeedbackOpenId(null);
      setNotes("");
      setFalseAlarm(false);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Failed to save finding");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="mx-auto min-h-screen max-w-md bg-background px-4 pb-12 pt-5 text-slate-100">
      <header className="flex items-center justify-between gap-2 border-b border-white/10 pb-4">
        <div>
          <div className="flex items-center gap-2">
            <Wrench className="h-4 w-4 text-volt" aria-hidden="true" />
            <h1 className="text-base font-semibold text-white">{text.title}</h1>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">{text.subtitle}</p>
        </div>

        <div className="flex items-center gap-2">
        <ThemeToggle />
        <button
          type="button"
          onClick={() => setLang((l) => (l === "en" ? "ms" : "en"))}
          className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 bg-white/5 px-2.5 py-1.5 text-xs font-medium text-slate-200 active:bg-white/10"
        >
          <Languages className="h-3.5 w-3.5" aria-hidden="true" />
          {lang === "en" ? "BM" : "EN"}
        </button>
        </div>
      </header>

      {/* Connection status bar */}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-xs">
        <span className="flex items-center gap-2">
          <span
            aria-hidden="true"
            className={`h-2 w-2 rounded-full ${
              live.issues.status === "open" ? "bg-emerald-400" : "bg-amber-400"
            }`}
          />
          <span className="font-medium text-slate-200">
            {live.issues.status === "open" ? text.live : text.reconnecting}
          </span>
        </span>

        {isCellular ? (
          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
            <Signal className="h-3 w-3" aria-hidden="true" />
            {text.real5g}
          </span>
        ) : (
          <Link href="/dashboard" className="text-[11px] text-slate-400 underline">
            Dashboard
          </Link>
        )}
      </div>

      {anyLinkDown || wsClosed ? (
        <div
          role="status"
          className="mt-3 flex items-center gap-2 rounded-xl border border-amber-400/40 bg-amber-500/10 px-3 py-2.5 text-xs font-medium text-amber-200"
        >
          <WifiOff className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{text.connLost}</span>
        </div>
      ) : null}

      {error ? (
        <div
          role="alert"
          className="mt-3 rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2.5 text-xs text-rose-200"
        >
          {error}
        </div>
      ) : null}

      <main className="mt-4 space-y-4">
        {loading && mergedItems.length === 0 ? (
          <p className="py-10 text-center text-sm text-slate-400">Loading…</p>
        ) : mergedItems.length === 0 ? (
          <div className="rounded-2xl border border-white/10 bg-white/[0.02] p-8 text-center text-sm text-slate-400">
            <p>{text.empty}</p>
            <button
              type="button"
              disabled={seeding}
              onClick={() => void handleLoadDemo()}
              className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-volt px-4 py-2.5 text-xs font-semibold text-[#05070d] disabled:opacity-60"
            >
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              {seeding ? text.loadingDemo : text.loadDemo}
            </button>
            <p className="mt-2 text-[11px] text-slate-500">{text.demoHint}</p>
          </div>
        ) : (
          mergedItems.map(({ order, issue }) => {
            const summary =
              lang === "ms"
                ? order.summary_ms || order.summary_en || "Inspect asset and verify plant readings."
                : order.summary_en || order.summary_ms || "Inspect asset and verify plant readings.";
            const isBusy = busyId === order.id;

            return (
              <article
                key={order.id}
                className="rounded-2xl border border-white/10 bg-card p-4 shadow-lg"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <span className="font-mono text-sm font-bold text-white">
                      {order.asset_id ?? issue?.asset_id ?? "ASSET"}
                    </span>
                    <span className="ml-2 font-mono text-xs text-slate-400">WO #{order.id}</span>
                    {order.demo ? (
                      <span className="ml-2 rounded-full border border-amber-300/40 px-2 py-px text-[10px] text-amber-200">
                        {text.demoTag}
                      </span>
                    ) : null}
                  </div>
                  <span className="rounded-full bg-white/10 px-2.5 py-0.5 text-[11px] font-semibold text-amber-200">
                    {order.state}
                  </span>
                </div>

                {issue ? (
                  <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-slate-300">
                    <span className="rounded bg-white/5 px-2 py-0.5">Kind: {issue.kind}</span>
                    <span className="rounded bg-white/5 px-2 py-0.5 font-mono">
                      Score: {(issue.score * 100).toFixed(0)}%
                    </span>
                    {issue.excess_kw > 0 ? (
                      <span className="rounded bg-white/5 px-2 py-0.5 font-mono">
                        +{issue.excess_kw.toFixed(1)} kW
                      </span>
                    ) : null}
                  </div>
                ) : null}

                <p className="mt-3 text-sm leading-relaxed text-slate-200">{summary}</p>

                {/* Action buttons */}
                <div className="mt-4 grid grid-cols-2 gap-2">
                  {order.state === "OPEN" ? (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleTransition(order.id, "IN_PROGRESS")}
                      className="flex items-center justify-center gap-1.5 rounded-xl bg-sky-500/20 px-3 py-2.5 text-xs font-semibold text-sky-200 active:bg-sky-500/30 disabled:opacity-50"
                    >
                      <Play className="h-3.5 w-3.5" aria-hidden="true" />
                      {text.startWork}
                    </button>
                  ) : null}

                  {order.state === "OPEN" || order.state === "IN_PROGRESS" ? (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleTransition(order.id, "FIXED")}
                      className="flex items-center justify-center gap-1.5 rounded-xl bg-emerald-500/20 px-3 py-2.5 text-xs font-semibold text-emerald-200 active:bg-emerald-500/30 disabled:opacity-50"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      {text.markFixed}
                    </button>
                  ) : null}

                  <button
                    type="button"
                    onClick={() =>
                      setInspectionOpenId((prev) => (prev === order.id ? null : order.id))
                    }
                    className="col-span-2 flex items-center justify-center gap-1.5 rounded-xl border border-volt/40 bg-volt/10 px-3 py-2.5 text-xs font-medium text-white active:bg-volt/20"
                  >
                    <Gauge className="h-3.5 w-3.5" aria-hidden="true" />
                    {text.logInspection}
                  </button>

                  <button
                    type="button"
                    onClick={() =>
                      setFeedbackOpenId((prev) => (prev === order.id ? null : order.id))
                    }
                    className="col-span-2 flex items-center justify-center gap-1.5 rounded-xl border border-white/15 bg-white/5 px-3 py-2.5 text-xs font-medium text-slate-200 active:bg-white/10"
                  >
                    <ClipboardCheck className="h-3.5 w-3.5" aria-hidden="true" />
                    {text.recordFinding}
                  </button>
                </div>

                {inspectionOpenId === order.id && order.asset_id ? (
                  <div className="mt-3 rounded-xl border border-white/10 bg-black/30 p-3">
                    {/* Saved against this order and compared with the asset's
                        earlier inspections; the latest ones go into SIDANG
                        MESIN's evidence packet. */}
                    <InspectionForm
                      assetIds={[order.asset_id]}
                      defaultAsset={order.asset_id}
                      workOrderId={order.id}
                      locale={lang}
                      onCancel={() => setInspectionOpenId(null)}
                    />
                  </div>
                ) : null}

                {feedbackSavedId === order.id ? (
                  <p className="mt-2 text-xs text-emerald-300">{text.savedFinding}</p>
                ) : null}

                {feedbackOpenId === order.id ? (
                  <div className="mt-3 space-y-2.5 rounded-xl border border-white/10 bg-black/30 p-3">
                    <label className="block text-xs text-slate-300">
                      {text.causeLabel}
                      <select
                        value={cause}
                        onChange={(e) => setCause(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-white/15 bg-card px-2.5 py-2 text-xs text-white"
                      >
                        <option value="LIGHTNING_DAMAGE">LIGHTNING_DAMAGE</option>
                        <option value="NORMAL_WEAR_FOULING">NORMAL_WEAR_FOULING</option>
                        <option value="NORMAL_LOAD">NORMAL_LOAD</option>
                        <option value="SENSOR_FAULT">SENSOR_FAULT</option>
                        <option value="LINK_DOWN">LINK_DOWN</option>
                      </select>
                    </label>

                    <label className="block text-xs text-slate-300">
                      {text.notesLabel}
                      <textarea
                        rows={2}
                        value={notes}
                        onChange={(e) => setNotes(e.target.value)}
                        placeholder="e.g. Replaced SPD module / cleaned condenser"
                        className="mt-1 w-full rounded-lg border border-white/15 bg-card px-2.5 py-2 text-xs text-white"
                      />
                    </label>

                    <label className="flex items-center gap-2 text-xs text-slate-300">
                      <input
                        type="checkbox"
                        checked={falseAlarm}
                        onChange={(e) => setFalseAlarm(e.target.checked)}
                      />
                      {text.falseAlarm}
                    </label>

                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleSubmitFeedback(order.id)}
                      className="w-full rounded-lg bg-volt px-3 py-2 text-xs font-semibold text-slate-950 disabled:opacity-50"
                    >
                      {text.submitFinding}
                    </button>
                  </div>
                ) : null}
              </article>
            );
          })
        )}
      </main>

      {mergedItems.length > 0 ? (
        <div className="mt-6 text-center">
          <button
            type="button"
            disabled={seeding}
            onClick={() => void handleLoadDemo()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 px-3 py-2 text-[11px] text-slate-300 disabled:opacity-60"
          >
            <Sparkles className="h-3 w-3" aria-hidden="true" />
            {seeding ? text.loadingDemo : text.loadDemo}
          </button>
          {seedNote ? <p className="mt-1 text-[11px] text-slate-500" role="status">{seedNote}</p> : null}
        </div>
      ) : null}
    </div>
  );
}
