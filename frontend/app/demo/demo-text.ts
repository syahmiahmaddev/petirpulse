/**
 * Shared plumbing for the /demo control panel (FR-UI-06, FR-SIM-08).
 *
 * The page exists so a reviewer can drive the simulator from the browser
 * without a terminal. Two rules shape everything below:
 *
 * 1. Every button reports what actually happened. A write is `idle` until
 *    pressed, `pending` while the request is in flight, then `ok` or `error`
 *    with the backend's own message. Nothing optimistically flips to a success
 *    state — the panel is used to demonstrate the system, so a silent failure
 *    would be a lie in front of an audience.
 * 2. Two failures have fixed wording, because they are setup mistakes rather
 *    than application errors: demo mode disabled (403) and the core API not
 *    listening. Both are matched here so every button says the same thing.
 *
 * Page-local strings live in `DEMO_STRINGS` rather than `frontend/lib/i18n.ts`:
 * this branch may not touch the lib, and none of these keys belong in the
 * product UI anyway.
 */


import { ApiError } from "@/lib/api";
import { DEFAULT_LOCALE, dictionaries } from "@/lib/i18n";
import type { MessageKey, MessageParams } from "@/lib/i18n";

// -- page-local strings ------------------------------------------------------

type DemoKey = "demo.title" | "demo.subtitle" | "demo.openCoreApi" | "demo.simTagHint";

/**
 * Wording that only this page needs, declared in both locales.
 *
 * Typed as a full `Record<DemoKey, string>` per locale, so a new key without a
 * Malay string fails `tsc` instead of shipping an English leak.
 */
const DEMO_STRINGS: Record<"en" | "ms", Record<DemoKey, string>> = {
  en: {
    "demo.title": "Demo control panel",
    "demo.subtitle":
      "Drives the simulator directly. Not linked from any navigation — open it by URL.",
    "demo.openCoreApi": "Open the core API docs",
    "demo.simTagHint": "Every value on this page comes from the simulator, not field hardware.",
  },
  ms: {
    "demo.title": "Panel kawalan demo",
    "demo.subtitle":
      "Mengawal simulator secara terus. Tiada pautan dalam navigasi — buka melalui URL.",
    "demo.openCoreApi": "Buka dokumentasi API teras",
    "demo.simTagHint": "Semua nilai di halaman ini datang dari simulator, bukan perkakasan sebenar.",
  },
};

/**
 * `t` for the panel: product keys come from the shared dictionary, panel-only
 * keys from the local one. Local keys are prefixed `demo.` so the two sets
 * cannot collide. Same `{name}` placeholder syntax as the shared helper.
 */
export function tt(key: MessageKey | DemoKey, params?: MessageParams): string {
  const template = key.startsWith("demo.")
    ? DEMO_STRINGS[DEFAULT_LOCALE][key as DemoKey]
    : dictionaries[DEFAULT_LOCALE][key as MessageKey];
  if (template === undefined) return key;
  return template.replace(/\{(\w+)\}/g, (match, name: string) => {
    const value = params?.[name];
    return value === undefined ? match : String(value);
  });
}

// -- error wording -----------------------------------------------------------

export const DEMO_OFF = "Demo mode is off (set DEMO_MODE=true)";
export const API_DOWN = "Core API not reachable on NEXT_PUBLIC_API_URL";

/**
 * Turn a thrown value into the sentence shown under a button.
 *
 * `ApiError` is the typed client's failure, so its message is the backend's own
 * words and is preferred over anything invented here. A bare `TypeError` from
 * `fetch` means the request never left — the API is not listening.
 */
export function describeError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return DEMO_OFF;
    return error.message || `HTTP ${error.status} (${error.code})`;
  }
  if (error instanceof TypeError) return API_DOWN;
  if (error instanceof Error && error.message) return error.message;
  return tt("error.generic");
}

// -- action state ------------------------------------------------------------

