import type { Metadata } from "next";

import DoseMeter from "@/components/DoseMeter";
import SpdLifeBar from "@/components/SpdLifeBar";
import StormBanner from "@/components/StormBanner";
import SurgeHistory from "@/components/SurgeHistory";
import type { SurgeHistoryEvent } from "@/lib/types";

/**
 * Component preview page with hard-coded sample data.
 *
 * Exists so the three storm components can be eyeballed in every state without
 * starting the core API or the simulator. Nothing here fetches: the props are
 * literals, exactly as the real pages will pass them.
 */

export const metadata: Metadata = {
  title: "PetirPulse — component preview",
};

const SAMPLE_ACTIONS = [
  "Switch servers to UPS",
  "Prepare generators",
  "Check SPD-1 (82% used)",
];

/** Newest first, matching what `GET /api/storm/surges` returns. */
const SAMPLE_SURGES: SurgeHistoryEvent[] = [
  {
    ts: "2026-01-06T14:41:00+00:00",
    asset_id: "CH-1",
    surge_class: "LIGHTNING_SURGE",
    peak_v: 2100,
    rise_us: 7,
    duration_us: 90,
    dose_increment: 6,
  },
  {
    ts: "2026-01-05T14:29:00+00:00",
    asset_id: "CH-1",
    surge_class: "UNKNOWN",
    peak_v: 1500,
    rise_us: 20,
    duration_us: 150,
    dose_increment: 4,
  },
  {
    ts: "2026-01-05T14:17:00+00:00",
    asset_id: "PU-1",
    surge_class: "MOTOR_STARTUP",
    peak_v: 900,
    rise_us: 40,
    duration_us: 300,
    dose_increment: 0,
  },
  {
    ts: "2026-01-05T14:10:00+00:00",
    asset_id: "PU-1",
    surge_class: "LIGHTNING_SURGE",
    peak_v: 2000,
    rise_us: 9,
    duration_us: 70,
    dose_increment: 30,
  },
  {
    ts: "2026-01-05T14:05:00+00:00",
    asset_id: "CH-1",
    surge_class: "LIGHTNING_SURGE",
    peak_v: 2500,
    rise_us: 8,
    duration_us: 80,
    dose_increment: 12,
  },
];

export default function ComponentPreviewPage() {
  return (
    <main className="mx-auto flex min-h-screen max-w-5xl flex-col gap-8 px-6 py-12">
      <header className="space-y-2">
        <p className="text-xs font-semibold uppercase tracking-widest text-amber-400">
          Dev preview — sample data
        </p>
        <h1 className="text-3xl font-bold tracking-tight text-white">Storm components</h1>
        <p className="text-sm text-slate-400">
          Presentational only. Every value below is a literal; no request leaves this page.
        </p>
      </header>

      <section className="space-y-3">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400">
          StormBanner
        </h2>
        <StormBanner minutesUntil={18} actions={SAMPLE_ACTIONS} simulated={true} />
        <StormBanner minutesUntil={-3} actions={SAMPLE_ACTIONS} simulated={true} />
        <StormBanner minutesUntil={240} actions={[]} simulated={true} />
      </section>

      <section className="space-y-3">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400">
          DoseMeter
        </h2>
        <div className="grid gap-4 sm:grid-cols-3">
          <DoseMeter assetId="CH-1" dose={18.4} unit="dose units" max={40} />
          <DoseMeter assetId="PU-1" dose={7.2} unit="dose units" max={40} />
          <DoseMeter assetId="PU-2" dose={0} unit="dose units" max={40} />
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400">
          SpdLifeBar
        </h2>
        <div className="grid gap-4 sm:grid-cols-3">
          {/* Thresholds are required props (D-004): they come from config via the
              API, so a preview must state them rather than rely on a default. */}
          <SpdLifeBar spdId="SPD-1" consumedPct={42} warningPct={70} criticalPct={85} />
          <SpdLifeBar spdId="SPD-2" consumedPct={74} warningPct={70} criticalPct={85} />
          <SpdLifeBar spdId="SPD-3" consumedPct={91} warningPct={70} criticalPct={85} />
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400">
          SurgeHistory
        </h2>
        <SurgeHistory
          events={SAMPLE_SURGES}
          counts={{ LIGHTNING_SURGE: 3, MOTOR_STARTUP: 1, UNKNOWN: 1 }}
        />
        {/* Empty state and capped state, both from literals: the cap note
            ("2 older rows not shown") is the only thing they exercise. */}
        <div className="grid gap-4 lg:grid-cols-2">
          <SurgeHistory
            events={[]}
            counts={{ LIGHTNING_SURGE: 0, MOTOR_STARTUP: 0, UNKNOWN: 0 }}
          />
          <SurgeHistory
            events={SAMPLE_SURGES}
            counts={{ LIGHTNING_SURGE: 3, MOTOR_STARTUP: 1, UNKNOWN: 1 }}
            maxRows={3}
          />
        </div>
      </section>
    </main>
  );
}
