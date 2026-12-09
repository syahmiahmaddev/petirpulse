import type { Metadata } from "next";

import AppShell, { PageHeader } from "@/components/AppShell";
import PhoneQr from "@/components/PhoneQr";

import Autopilot from "./Autopilot";
import { API_URL } from "@/lib/api";
import { t } from "@/lib/i18n";
import { ClockPanel, FaultPanel, LinkPanel, ScenarioPanel } from "./DemoControls";
import DemoJobs from "./DemoJobs";
import ThunderSimulator from "./ThunderSimulator";
import { StormPanel } from "./StormPanel";

/**
 * Demo control panel (FR-UI-06, FR-SIM-08).
 *
 * Listed in the sidebar's "Demo" group so a presenter reaches it in one click,
 * but kept out of search with `robots: noindex`. The real guard is server-side:
 * the core API refuses every `/api/sim/*` write unless DEMO_MODE is on.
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
    <AppShell>
      <div className="flex flex-col gap-6">
        <PageHeader
          title={t("demo.title")}
          description={t("demo.subtitle")}
          aside={
            <>
              <span className="rounded-full border border-amber-400/40 bg-amber-400/10 px-2.5 py-0.5 text-xs font-medium text-amber-200">
                {t("label.simulated")}
              </span>
              <a
                href={`${API_URL}/docs`}
                className="rounded-full border border-border px-2.5 py-0.5 text-xs text-slate-300 transition-colors hover:border-volt/40 hover:text-white"
              >
                {t("demo.openCoreApi")}
              </a>
            </>
          }
        >
          <p className="max-w-3xl text-xs text-slate-500">{t("demo.simTagHint")}</p>
        </PageHeader>

        <ThunderSimulator />
        <DemoJobs />

        <div className="grid gap-6 xl:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
          <Autopilot />
          <PhoneQr inline />
        </div>

        <ClockPanel />
        <ScenarioPanel />
        <div className="grid gap-6 xl:grid-cols-2">
          <FaultPanel />
          <LinkPanel />
        </div>
        <StormPanel />
      </div>
    </AppShell>
  );
}
