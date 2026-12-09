/**
 * Where the browser finds the core API.
 *
 * `NEXT_PUBLIC_API_URL` / `NEXT_PUBLIC_WS_URL` still win when they point at a
 * real host. When they are unset or say `localhost`, the address is worked out
 * from the page's own URL, so the dashboard keeps working when it is opened
 * from another device:
 *
 * from any other address (a forwarded port, a LAN IP) the browser calls the
 * page's own origin and Next proxies `/api/*` and `/ws/*` to the core API.
 *
 * On the server (SSR) there is no page URL, so the env value is used as is.
 */

function sanitizeOrigin(raw: string, ws: boolean): string {
  const cleaned = raw
    .trim()
    // Recover from accidental double-scheme pastes like "wss://https//host" or "https://https://host"
    .replace(/^(wss?|https?):\/\/(https?:?\/\/)/i, "$1://")
    .replace(/^(wss?|https?):\/\/(wss?:?\/\/)/i, "$1://");
  try {
    const parsed = new URL(cleaned);
    const protocol = ws
      ? parsed.protocol === "https:" || parsed.protocol === "wss:"
        ? "wss:"
        : "ws:"
      : parsed.protocol === "wss:"
        ? "https:"
        : parsed.protocol === "ws:"
          ? "http:"
          : parsed.protocol;
    // Always keep only scheme + host (never trailing slashes or /ws/* path suffixes).
    return `${protocol}//${parsed.host}`;
  } catch {
    return ws ? "ws://localhost:8000" : "http://localhost:8000";
  }
}

const ENV_API = sanitizeOrigin(process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000", false);
const ENV_WS = sanitizeOrigin(process.env.NEXT_PUBLIC_WS_URL ?? "ws://localhost:8000", true);

function isLocal(url: string): boolean {
  try {
    const host = new URL(url).hostname;
    return host === "localhost" || host === "127.0.0.1";
  } catch {
    return true;
  }
}

/**
 * The page's own origin when it is opened from another device, or `null` on
 * localhost. Requests then go to this origin and Next proxies them to the core
 * API (see next.config.ts), so only the UI port needs to be reachable.
 */
function derivedOrigin(): URL | null {
  if (typeof window === "undefined") return null;
  const page = window.location;
  if (page.hostname === "localhost" || page.hostname === "127.0.0.1") return null;
  return new URL(page.origin);
}

/** True when the page is served through a dev tunnel host. */
export function isTunnel(): boolean {
  return typeof window !== "undefined" && window.location.hostname.endsWith(".devtunnels.ms");
}

export function apiUrl(): string {
  if (!isLocal(ENV_API)) return ENV_API;
  const origin = derivedOrigin();
  return origin ? origin.origin : ENV_API;
}

export function wsUrl(): string {
  if (!isLocal(ENV_WS)) return ENV_WS;
  // If API URL points at a remote backend, derive WebSocket URL from it automatically.
  if (!isLocal(ENV_API)) return sanitizeOrigin(ENV_API, true);
  const origin = derivedOrigin();
  if (!origin) return ENV_WS;
  const scheme = origin.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${origin.host}`;
}
