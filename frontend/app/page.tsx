import type { Metadata } from "next";
import Link from "next/link";
import {
  Activity,
  CloudLightning,
  Cpu,
  Gauge,
  Gavel,
  Radio,
  Server,
  Stethoscope,
} from "lucide-react";

import BrandMark from "@/components/BrandMark";
import StrikeTrace from "@/components/landing/StrikeTrace";
import { Stagger, StaggerItem } from "@/components/motion";
import { t, type MessageKey } from "@/lib/i18n";
import ThemeToggle from "@/components/ThemeToggle";

/**
 * Overview page: what PetirPulse is, how the four processes fit together, and
 * the path we walk on stage. It is the first screen a judge sees, so it opens
 * with the hero animation that shows a strike turning into dose.
 *
 * Server component: only the hero trace and the entrance motion run on the
 * client. Nothing here calls the API, so it renders with the backend off.
 */

export const metadata: Metadata = {
  title: "PetirPulse — catch the damage lightning leaves behind",
  description:
    "Predictive maintenance and lightning-surge exposure for building plant rooms.",
};

const STEPS: {
  title: MessageKey;
  body: MessageKey;
  port: string;
  icon: typeof Radio;
}[] = [
  { title: "landing.how.sim.title", body: "landing.how.sim.body", port: ":8002", icon: Radio },
  { title: "landing.how.edge.title", body: "landing.how.edge.body", port: ":8001", icon: Cpu },
  { title: "landing.how.core.title", body: "landing.how.core.body", port: ":8000", icon: Server },
  { title: "landing.how.ui.title", body: "landing.how.ui.body", port: ":3000", icon: Gauge },
];

const TRIAL: { role: MessageKey; line: MessageKey; mark: string; tone: string }[] = [
  { role: "landing.trial.prosecutor", line: "landing.trial.line1", mark: "P", tone: "bg-volt/20 text-volt" },
  { role: "landing.trial.defence", line: "landing.trial.line2", mark: "D", tone: "bg-trace/15 text-trace" },
  { role: "landing.trial.witness", line: "landing.trial.line3", mark: "S", tone: "bg-white/10 text-slate-200" },
  { role: "landing.trial.judge", line: "landing.trial.line4", mark: "J", tone: "bg-flash text-[#05070d]" },
];

const SURGE_RULES: { k: MessageKey; v: MessageKey; tone: string }[] = [
  { k: "surge.class.LIGHTNING_SURGE", v: "landing.surge.counts", tone: "text-white" },
  { k: "surge.class.MOTOR_STARTUP", v: "landing.surge.ignored", tone: "text-slate-400" },
  { k: "surge.class.UNKNOWN", v: "landing.surge.review", tone: "text-amber-300" },
];

const TOUR: { label: MessageKey; href: string }[] = [
  { label: "landing.tour.1", href: "/dashboard" },
  { label: "landing.tour.2", href: "/demo" },
  { label: "landing.tour.3", href: "/assets/CH-1" },
  { label: "landing.tour.4", href: "/demo#storm" },
  { label: "landing.tour.5", href: "/dev/components" },
];

export default function LandingPage() {
  return (
    <div className="relative">
      {/* Top bar */}
      <header className="sticky top-0 z-30 border-b border-border/60 bg-background/70 backdrop-blur-xl">
        <div className="mx-auto flex max-w-[1200px] items-center gap-6 px-5 py-3.5 sm:px-8">
          <Link href="/" className="flex items-center gap-2.5">
            <BrandMark size={28} />
            <span className="text-[17px] font-semibold tracking-tight text-white">
              {t("app.name")}
            </span>
          </Link>
          <nav aria-label="Sections" className="ml-auto hidden items-center gap-7 text-sm md:flex">
            <a href="#how" className="text-slate-400 transition-colors hover:text-white">
              {t("landing.nav.how")}
            </a>
            <a href="#catches" className="text-slate-400 transition-colors hover:text-white">
              {t("landing.nav.catches")}
            </a>
            <a href="#tour" className="text-slate-400 transition-colors hover:text-white">
              {t("landing.nav.tour")}
            </a>
          </nav>
          <ThemeToggle className="ml-auto md:ml-0" />
          <Link
            href="/dashboard"
            className="rounded-lg border border-volt/40 bg-volt/10 px-3.5 py-1.5 text-sm font-medium text-white transition-colors hover:bg-volt/20 md:ml-0"
          >
            {t("landing.nav.open")}
          </Link>
        </div>
      </header>

      <main>
        {/* Hero */}
        <section className="mx-auto max-w-[1200px] px-5 pb-20 pt-14 sm:px-8 lg:pb-28 lg:pt-20">
          <Stagger className="grid items-center gap-12 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:gap-14">
            <div>
              <StaggerItem>
                <h1 className="text-[44px] font-semibold leading-[1.02] tracking-[-0.035em] text-white sm:text-[56px] lg:text-[64px]">
                  {t("landing.hero.title")}
                </h1>
              </StaggerItem>
              <StaggerItem delay={80}>
                <p className="mt-6 max-w-[34rem] text-[17px] leading-relaxed text-slate-400">
                  {t("landing.hero.body")}
                </p>
              </StaggerItem>
              <StaggerItem delay={160} className="mt-8 flex flex-wrap gap-3">
                <Link
                  href="/dashboard"
                  className="inline-flex items-center gap-2 rounded-xl bg-volt px-5 py-3 text-[15px] font-semibold text-[#05070d] shadow-[0_0_40px_-10px_rgb(124_140_255/0.9)] transition-transform hover:-translate-y-0.5"
                >
                  <Gauge aria-hidden="true" className="h-[18px] w-[18px]" strokeWidth={2} />
                  {t("landing.hero.primary")}
                </Link>
                <Link
                  href="/demo"
                  className="inline-flex items-center gap-2 rounded-xl border border-amber-400/40 bg-amber-400/10 px-5 py-3 text-[15px] font-medium text-amber-100 transition-colors hover:bg-amber-400/20"
                >
                  <CloudLightning aria-hidden="true" className="h-[18px] w-[18px]" strokeWidth={1.75} />
                  {t("landing.hero.secondary")}
                </Link>
              </StaggerItem>
              <StaggerItem delay={220}>
                <p className="mt-6 text-xs text-slate-500">{t("landing.hero.notice")}</p>
              </StaggerItem>
            </div>
            <StaggerItem delay={120}>
              <StrikeTrace />
            </StaggerItem>
          </Stagger>
        </section>

        {/* How it works: a real sequence, so the steps are numbered. */}
        <section id="how" className="scroll-mt-20 border-t border-border/60">
          <div className="mx-auto max-w-[1200px] px-5 py-20 sm:px-8">
            <div className="max-w-2xl">
              <h2 className="text-[32px] font-semibold leading-tight tracking-[-0.02em] text-white">
                {t("landing.how.title")}
              </h2>
              <p className="mt-3 text-[15px] leading-relaxed text-slate-400">
                {t("landing.how.body")}
              </p>
            </div>

            <ol className="relative mt-12 grid gap-4 md:grid-cols-4 md:gap-0">
              {/* The wire that carries the data from step to step. */}
              <span
                aria-hidden="true"
                className="absolute left-0 right-0 top-[22px] hidden h-px bg-gradient-to-r from-trace/0 via-volt/50 to-trace/0 md:block"
              />
              {STEPS.map((step, index) => {
                const Icon = step.icon;
                return (
                  <li key={step.title} className="relative md:pr-8">
                    <div className="flex items-center gap-3">
                      <span className="relative flex h-11 w-11 items-center justify-center rounded-xl border border-volt/40 bg-card text-volt">
                        <Icon aria-hidden="true" className="h-5 w-5" strokeWidth={1.75} />
                      </span>
                      <span className="text-sm tabular-nums text-slate-500">{index + 1}</span>
                    </div>
                    <h3 className="mt-5 flex items-baseline gap-2 text-lg font-medium text-white">
                      {t(step.title)}
                      <span className="font-mono text-xs text-slate-500">{step.port}</span>
                    </h3>
                    <p className="mt-2 text-sm leading-relaxed text-slate-400">{t(step.body)}</p>
                  </li>
                );
              })}
            </ol>
          </div>
        </section>

        {/* What it catches */}
        <section id="catches" className="scroll-mt-20 border-t border-border/60">
          <div className="mx-auto max-w-[1200px] px-5 py-20 sm:px-8">
            <h2 className="max-w-2xl text-[32px] font-semibold leading-tight tracking-[-0.02em] text-white">
              {t("landing.catches.title")}
            </h2>

            <div className="mt-10 grid gap-4 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
              <article className="panel relative overflow-hidden p-7">
                <span
                  aria-hidden="true"
                  className="pointer-events-none absolute -right-24 -top-24 h-64 w-64 rounded-full bg-volt/20 blur-3xl"
                />
                <CloudLightning aria-hidden="true" className="h-6 w-6 text-volt" strokeWidth={1.75} />
                <h3 className="mt-5 text-2xl font-semibold tracking-tight text-white">
                  {t("landing.surge.title")}
                </h3>
                <p className="mt-3 max-w-lg text-[15px] leading-relaxed text-slate-400">
                  {t("landing.surge.body")}
                </p>
                <dl className="mt-8 grid grid-cols-3 gap-3 text-sm">
                  {SURGE_RULES.map((row) => (
                    <div key={row.k} className="rounded-lg border border-border bg-black/20 px-3 py-2.5">
                      <dt className="text-xs text-slate-500">{t(row.k)}</dt>
                      <dd className={`mt-0.5 font-medium ${row.tone}`}>{t(row.v)}</dd>
                    </div>
                  ))}
                </dl>
              </article>

              <div className="grid gap-4">
                <article className="panel p-6">
                  <Activity aria-hidden="true" className="h-5 w-5 text-trace" strokeWidth={1.75} />
                  <h3 className="mt-4 text-lg font-medium text-white">{t("landing.chiller.title")}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-slate-400">
                    {t("landing.chiller.body")}
                  </p>
                </article>
                <article className="panel p-6">
                  <Stethoscope aria-hidden="true" className="h-5 w-5 text-trace" strokeWidth={1.75} />
                  <h3 className="mt-4 text-lg font-medium text-white">{t("landing.doctor.title")}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-slate-400">
                    {t("landing.doctor.body")}
                  </p>
                </article>
              </div>
            </div>

            {/* SIDANG MESIN, shown as the transcript it produces. */}
            <article className="mt-4 grid gap-8 rounded-[var(--radius)] border border-border bg-[linear-gradient(135deg,rgb(124_140_255/0.08),rgb(13_19_34/0.7)_55%)] p-7 lg:grid-cols-[minmax(0,4fr)_minmax(0,6fr)]">
              <div>
                <Gavel aria-hidden="true" className="h-6 w-6 text-volt" strokeWidth={1.75} />
                <h3 className="mt-5 text-2xl font-semibold tracking-tight text-white">
                  {t("landing.trial.title")}
                </h3>
                <p className="mt-3 text-[15px] leading-relaxed text-slate-400">
                  {t("landing.trial.body")}
                </p>
              </div>
              <ol className="space-y-3">
                {TRIAL.map((entry) => (
                  <li key={entry.role} className="flex gap-3">
                    <span
                      aria-hidden="true"
                      className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${entry.tone}`}
                    >
                      {entry.mark}
                    </span>
                    <div className="min-w-0 flex-1 rounded-xl rounded-tl-sm border border-border bg-black/25 px-4 py-2.5">
                      <p className="text-xs text-slate-500">{t(entry.role)}</p>
                      <p className="mt-0.5 text-sm text-slate-100">{t(entry.line)}</p>
                    </div>
                  </li>
                ))}
              </ol>
            </article>
          </div>
        </section>

        {/* Demo path: the stage order, so it is a numbered sequence. */}
        <section id="tour" className="scroll-mt-20 border-t border-border/60">
          <div className="mx-auto grid max-w-[1200px] gap-10 px-5 py-20 sm:px-8 lg:grid-cols-[minmax(0,4fr)_minmax(0,8fr)]">
            <div>
              <h2 className="text-[32px] font-semibold leading-tight tracking-[-0.02em] text-white">
                {t("landing.tour.title")}
              </h2>
              <p className="mt-3 text-[15px] leading-relaxed text-slate-400">
                {t("landing.tour.body")}
              </p>
            </div>
            <ol className="divide-y divide-border/70 border-y border-border/70">
              {TOUR.map((step, index) => (
                <li key={step.label}>
                  <Link
                    href={step.href}
                    className="group flex items-center gap-5 py-4 transition-colors hover:bg-white/[0.02]"
                  >
                    <span className="w-6 text-sm tabular-nums text-slate-500">{index + 1}</span>
                    <span className="flex-1 text-[15px] text-slate-200 transition-colors group-hover:text-white">
                      {t(step.label)}
                    </span>
                    <span className="font-mono text-xs text-slate-500 transition-colors group-hover:text-volt">
                      {step.href}
                    </span>
                  </Link>
                </li>
              ))}
            </ol>
          </div>
        </section>
      </main>

      <footer className="border-t border-border/60">
        <div className="mx-auto flex max-w-[1200px] flex-wrap items-center gap-4 px-5 py-8 text-xs text-slate-500 sm:px-8">
          <BrandMark size={20} />
          <p className="max-w-2xl">{t("landing.footer")}</p>
          <p className="ml-auto">{t("app.simulatedNotice")}</p>
        </div>
      </footer>
    </div>
  );
}
