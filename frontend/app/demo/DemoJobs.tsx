"use client";

/**
 * Load the labelled demo jobs for the technician phone from the demo console,
 * so a presenter does not have to open the phone first. Same endpoint as the
 * phone's own button (DEMO_MODE only).
 */

import { ClipboardList, Sparkles } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ApiError, postDemoTechnicianSeed } from "@/lib/api";
import { t } from "@/lib/i18n";

export default function DemoJobs() {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  async function load() {
    setBusy(true);
    setNote(null);
    try {
      const result = await postDemoTechnicianSeed();
      setNote(
        result.work_orders_created.length === 0 && result.inspections_created === 0
          ? t("demoJobs.already")
          : t("demoJobs.done", {
              orders: result.work_orders_created.length,
              records: result.inspections_created,
            }),
      );
    } catch (caught) {
      setNote(caught instanceof ApiError ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel flex flex-wrap items-center justify-between gap-4 p-5">
      <div className="max-w-xl">
        <h2 className="flex items-center gap-2 text-[15px] font-medium text-white">
          <ClipboardList aria-hidden="true" className="h-4 w-4 text-volt" strokeWidth={1.75} />
          {t("demoJobs.title")}
        </h2>
        <p className="mt-1 text-sm text-slate-400">{t("demoJobs.body")}</p>
        {note ? (
          <p role="status" className="mt-2 text-sm text-slate-200">
            {note}{" "}
            <Link href="/phone" className="text-volt underline underline-offset-2">
              {t("demoJobs.openPhone")}
            </Link>
          </p>
        ) : null}
      </div>
      <button
        type="button"
        disabled={busy}
        onClick={() => void load()}
        className="inline-flex items-center gap-2 rounded-xl bg-volt px-4 py-2.5 text-sm font-semibold text-[#05070d] disabled:opacity-60"
      >
        <Sparkles aria-hidden="true" className="h-4 w-4" />
        {busy ? t("demoJobs.loading") : t("demoJobs.load")}
      </button>
    </section>
  );
}
