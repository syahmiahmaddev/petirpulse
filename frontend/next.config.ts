import type { NextConfig } from "next";

/**
 * The frontend proxies the core API under its own origin.
 *
 * When the UI is opened from another device (a forwarded port, a LAN address),
 * the browser calls `/api/*` and `/ws/*` on the page's own host and Next passes
 * them to the core API on this machine. Only port 3000 has to be reachable,
 * and no CORS rule is involved. On localhost the browser still calls the API
 * directly, exactly as before.
 *
 * CORE_API_URL is the server-side address of the core API (see .env.example).
 */
const CORE_API_URL = process.env.CORE_API_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // A trial paced under a free-tier token limit can take a minute or two;
  // the proxy must not cut it off (default 30 s).
  experimental: { proxyTimeout: 180_000 },
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${CORE_API_URL}/api/:path*` },
      { source: "/ws/:path*", destination: `${CORE_API_URL}/ws/:path*` },
    ];
  },
};

export default nextConfig;
