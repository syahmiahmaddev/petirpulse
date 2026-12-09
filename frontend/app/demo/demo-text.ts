/**
 * Error wording for the /demo control panel (FR-UI-06).
 *
 * Two failures have fixed wording, because they are setup mistakes rather than
 * application errors: demo mode disabled (403) and the core API not listening.
 * Both are matched here so every button says the same thing.
 *
 * Strings come from `lib/i18n.ts` (TR-INT-06: all user-visible text in one
 * dictionary). The panel deliberately has no dictionary of its own — an earlier
 * revision kept a page-local one, which is exactly the drift the requirement
 * forbids.
 */

import { ApiError } from "@/lib/api";
import { t } from "@/lib/i18n";

export const DEMO_OFF = "Demo mode is off (set DEMO_MODE=true)";
export const API_DOWN = "Core API not reachable on NEXT_PUBLIC_API_URL";
export const RATE_LIMITED = "Rate limit reached — wait a moment and try again";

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
    if (error.status === 429) return RATE_LIMITED;
    return error.message || `HTTP ${error.status} (${error.code})`;
  }
  if (error instanceof TypeError) return API_DOWN;
  if (error instanceof Error && error.message) return error.message;
  return t("error.generic");
}
