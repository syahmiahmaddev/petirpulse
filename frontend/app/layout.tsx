import type { Metadata } from "next";
import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import { THEME_SCRIPT } from "@/components/ThemeToggle";
import "./globals.css";

/**
 * Geist, shipped from the `geist` npm package rather than Google Fonts.
 *
 * The files are bundled at build time from node_modules, so neither the build
 * nor the running app needs the network — the offline demo requirement
 * (NFR-REL-01) holds even on a venue Wi-Fi that blocks font CDNs.
 *
 * `suppressHydrationWarning` sits on <body> only: browser extensions (grammar
 * checkers, antivirus link scanners) add attributes to it before React
 * hydrates, and that is not a bug in this app.
 */
export const metadata: Metadata = {
  title: "PetirPulse",
  description:
    "Predictive maintenance and lightning-surge exposure for building plant rooms.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${GeistSans.variable} ${GeistMono.variable}`} suppressHydrationWarning>
      <head>
        {/* Applies the stored light/dark choice before the first paint. */}
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body
        suppressHydrationWarning
        className="min-h-screen bg-background font-sans text-foreground antialiased"
      >
        <div aria-hidden="true" className="storm-backdrop" />
        {children}
      </body>
    </html>
  );
}
