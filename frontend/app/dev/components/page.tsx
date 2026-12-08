import type { Metadata } from "next";

import DoseMeter from "@/components/DoseMeter";
import SpdLifeBar from "@/components/SpdLifeBar";
import StormBanner from "@/components/StormBanner";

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
          <SpdLifeBar spdId="SPD-1" consumedPct={42} />
          <SpdLifeBar spdId="SPD-2" consumedPct={74} />
          <SpdLifeBar spdId="SPD-3" consumedPct={91} />
        </div>
      </section>
    </main>
  );
}
