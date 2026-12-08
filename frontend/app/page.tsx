"use client";

import { useEffect, useState } from "react";

interface HealthResponse {
  status: string;
  service: string;
}

const CORE_API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export default function HomePage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetch(`${CORE_API_URL}/health`)
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json() as Promise<HealthResponse>;
      })
      .then((data) => {
        if (active) setHealth(data);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Unable to reach Core API");
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <main className="mx-auto flex min-h-screen max-w-3xl flex-col justify-center gap-6 px-6 py-16">
      <header className="space-y-2">
        <p className="text-xs font-semibold uppercase tracking-widest text-amber-400">
          AINXT Enterprise AI Hackathon — Challenge 04
        </p>
        <h1 className="text-4xl font-bold tracking-tight text-white">PetirPulse</h1>
        <p className="text-slate-300">
          Building plant-room maintenance dashboard tracking slow wear (ChillerSense) and cumulative
          surge exposure per asset (SurgeDose), verified by SensorDoctor and SIDANG MESIN.
        </p>
      </header>

      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400">
          Core API Health
        </h2>
        <div className="mt-3 flex items-center gap-3 text-sm">
          {health ? (
            <>
              <span aria-hidden="true" className="text-emerald-400">
                ●
              </span>
              <span className="font-medium text-emerald-300">
                Connected — {health.service} ({health.status})
              </span>
            </>
          ) : error ? (
            <>
              <span aria-hidden="true" className="text-rose-400">
                ▲
              </span>
              <span className="font-medium text-rose-300">Offline — {error}</span>
            </>
          ) : (
            <span className="text-slate-400">Checking {CORE_API_URL}/health...</span>
          )}
        </div>
      </section>
    </main>
  );
}
