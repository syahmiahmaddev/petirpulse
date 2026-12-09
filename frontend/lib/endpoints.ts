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

const ENV_API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const ENV_WS = process.env.NEXT_PUBLIC_WS_URL ?? "ws://localhost:8000";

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
  const origin = derivedOrigin();
  if (!origin) return ENV_WS;
  const scheme = origin.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${origin.host}`;
}
