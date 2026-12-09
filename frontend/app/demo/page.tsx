import type { Metadata } from "next";

import { API_URL } from "@/lib/api";
import { t } from "@/lib/i18n";
import { ClockPanel, FaultPanel, LinkPanel, ScenarioPanel } from "./DemoControls";
import { StormPanel } from "./StormPanel";

/**
 * Demo control panel (FR-UI-06, FR-SIM-08).
 *
 * Deliberately unlinked: it is not in the nav, not in a sitemap, and carries
 * `robots: noindex`. A demo tool that anybody can stumble into and fast-forward
 * the clock with is a liability, so it is reachable only by typing the URL.
 *
 * Every write goes through `/api/sim/*`, which the core API refuses with 403
 * unless DEMO_MODE is on (TR-SEC-05) and rate-limits to 30 requests a minute
 * (TR-SEC-04) — the panel shows both refusals verbatim rather than hiding them.
 */

export const metadata: Metadata = {
  title: "PetirPulse — demo control panel",
  description: "Simulator controls for demonstrations. Not part of the product UI.",
  robots: { index: false, follow: false },
};

export default function DemoPage() {
  return (
    <main className="mx-auto flex min-h-screen max-w-6xl flex-col gap-6 px-6 py-10">
      <header className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold tracking-tight text-white">{t("demo.title")}</h1>
          <span className="rounded-full border border-amber-500/50 bg-amber-500/15 px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-widest text-amber-200">
            {t("label.simulated")}
          </span>
        </div>
        <p className="max-w-3xl text-sm text-slate-400">{t("demo.subtitle")}</p>
        <p className="max-w-3xl text-xs text-slate-500">{t("demo.simTagHint")}</p>
        <p className="text-xs text-slate-500">
          API <span className="font-mono text-slate-400">{API_URL}</span> ·{" "}
          <a
            href={`${API_URL}/docs`}
            className="text-amber-300 underline underline-offset-2 hover:text-amber-200"
          >
            {t("demo.openCoreApi")}
          </a>
        </p>
      </header>

      <ClockPanel />
      <ScenarioPanel />
      <FaultPanel />
      <LinkPanel />
      <StormPanel />
    </main>
  );
}
