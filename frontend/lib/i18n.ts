/**
 * User-visible strings (EIR-04).
 *
 * One flat dictionary per locale, keyed by short dot-separated names. `ms` is
 * typed as the exact key set of `en`, so adding an English string without a
 * Bahasa Melayu counterpart is a compile error, not a runtime `undefined`.
 *
 * Values never depend on a live translation service: the pilot is bilingual
 * English/Bahasa Melayu and ships both dictionaries in the bundle.
 */

export type Locale = "en" | "ms";

const en = {
  // -- provenance labels (feature-honesty rule) ----------------------------
  "label.simulated": "Simulated",
  "label.cached": "Cached",
  "label.mock": "Mock",
  "label.modelEstimate": "model estimate",
  "label.simulatedForecast": "Simulated forecast",

  // -- connection state ----------------------------------------------------
  "conn.connecting": "Connecting…",
  "conn.open": "Live",
  "conn.closed": "Connection lost, not a machine fault",
  "conn.retrying": "Reconnecting…",

  // -- storm (FR-STM-01..02) ----------------------------------------------
  "storm.headline.in": "Thunderstorm expected in {minutes} min",
  "storm.headline.active": "Thunderstorm in progress",
  "storm.headline.unknown": "Thunderstorm expected — time unknown",
  "storm.noPrecautions": "No precautions needed right now.",
  "storm.startedNote": "Storm has started — these precautions are for the next one.",
  "storm.window": "Storm window {start} to {end}",

  // -- dose and SPD (FR-SG-08) --------------------------------------------
  "dose.cumulative": "Cumulative, not a spot reading",
  "dose.used": "{pct}% used",
  "spd.remainingLife": "SPD {spdId} remaining life",
  "spd.warningAt": "Warning at {pct}%",
  "spd.criticalAt": "Critical at {pct}%",

  // -- SPD / status words (FR-UI-07: always paired with an icon) -----------
  "status.ok": "OK",
  "status.warning": "Warning",
  "status.critical": "Critical",
  "status.unknown": "Unknown",

  // -- triage --------------------------------------------------------------
  "triage.title": "Assets affected by the storm",
  "triage.empty": "No assets recorded dose in this storm.",
  "triage.dose": "{dose} dose",

  // -- actions -------------------------------------------------------------
  "action.switchToUps": "Switch servers to UPS",
  "action.prepareGenerators": "Prepare generators",
  "action.checkSpd": "Check {spdId} ({pct}% used)",

  // -- generic -------------------------------------------------------------
  "error.generic": "Something went wrong. Nothing was changed.",
  "error.offline": "Backend unreachable. Data on screen may be stale.",
  "empty.none": "Nothing to show yet.",
};

export type MessageKey = keyof typeof en;

const ms: Record<MessageKey, string> = {
  // -- provenance labels ---------------------------------------------------
  "label.simulated": "Simulasi",
  "label.cached": "Disimpan dalam cache",
  "label.mock": "Mock",
  "label.modelEstimate": "anggaran model",
  "label.simulatedForecast": "Ramalan simulasi",

  // -- connection state ----------------------------------------------------
  "conn.connecting": "Menyambung…",
  "conn.open": "Langsung",
  "conn.closed": "Sambungan terputus, bukan kerosakan mesin",
  "conn.retrying": "Menyambung semula…",

  // -- storm ---------------------------------------------------------------
  "storm.headline.in": "Ribut petir dijangka dalam {minutes} min",
  "storm.headline.active": "Ribut petir sedang berlaku",
  "storm.headline.unknown": "Ribut petir dijangka — masa belum diketahui",
  "storm.noPrecautions": "Tiada langkah berjaga-jaga diperlukan sekarang.",
  "storm.startedNote": "Ribut sudah bermula — langkah ini untuk ribut seterusnya.",
  "storm.window": "Tetingkap ribut {start} hingga {end}",

  // -- dose and SPD --------------------------------------------------------
  "dose.cumulative": "Terkumpul, bukan bacaan seketika",
  "dose.used": "{pct}% telah digunakan",
  "spd.remainingLife": "Baki hayat SPD {spdId}",
  "spd.warningAt": "Amaran pada {pct}%",
  "spd.criticalAt": "Kritikal pada {pct}%",

  // -- status words --------------------------------------------------------
  "status.ok": "Baik",
  "status.warning": "Amaran",
  "status.critical": "Kritikal",
  "status.unknown": "Tidak diketahui",

  // -- triage --------------------------------------------------------------
  "triage.title": "Aset terjejas oleh ribut",
  "triage.empty": "Tiada aset merekodkan dos dalam ribut ini.",
  "triage.dose": "{dose} dos",

  // -- actions -------------------------------------------------------------
  "action.switchToUps": "Tukar pelayan ke UPS",
  "action.prepareGenerators": "Sediakan penjana",
  "action.checkSpd": "Periksa {spdId} ({pct}% digunakan)",

  // -- generic -------------------------------------------------------------
  "error.generic": "Ralat berlaku. Tiada apa-apa diubah.",
  "error.offline": "Backend tidak dapat dihubungi. Data di skrin mungkin lapuk.",
  "empty.none": "Belum ada apa-apa untuk dipaparkan.",
};

export const dictionaries: Record<Locale, Record<MessageKey, string>> = { en, ms };

export const DEFAULT_LOCALE: Locale = "en";

export type MessageParams = Record<string, string | number>;

/**
 * Replace `{name}` placeholders with the matching param.
 *
 * A missing param leaves the placeholder visible on purpose: a half-rendered
 * sentence is easier to spot in review than a silently dropped value.
 */
export function interpolate(template: string, params?: MessageParams): string {
  if (params === undefined) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) => {
    const value = params[name];
    return value === undefined ? match : String(value);
  });
}

export function translate(
  key: MessageKey,
  params?: MessageParams,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const template = dictionaries[locale][key] ?? dictionaries[DEFAULT_LOCALE][key];
  return interpolate(template, params);
}

/**
 * `t` for the default locale.
 *
 * Deliberately not a module-level mutable "current locale": React 19 renders
 * the same tree on the server and the client, and a global would desynchronise
 * the two. Locale is passed in when it differs from the default.
 */
export function t(key: MessageKey, params?: MessageParams): string {
  return translate(key, params, DEFAULT_LOCALE);
}
