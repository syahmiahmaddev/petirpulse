import type { Metadata } from "next";
import { Nunito_Sans } from "next/font/google";
import "./globals.css";

/**
 * Nunito Sans: a humanist sans with rounded terminals.
 *
 * Chosen over the geometric defaults (Inter, Roboto) because the brief asked for
 * a more human face. It stays legible at the 12–14px sizes this dashboard uses
 * and keeps tabular figures, which the ranked table and the summary cards rely
 * on.
 *
 * `next/font` downloads and self-hosts the files at build time, so the running
 * app needs no network — the offline demo requirement (NFR-REL-01) still holds.
 */
const nunitoSans = Nunito_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  display: "swap",
  variable: "--font-nunito-sans",
});

export const metadata: Metadata = {
  title: "PetirPulse",
  description: "Predictive maintenance & lightning-surge exposure dashboard for building plant rooms.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={nunitoSans.variable}>
      {/* The dark body is the default for /demo and /dev/components; the two
          dashboard pages set their own light surface. */}
      <body className="min-h-screen bg-slate-950 font-sans text-slate-100 antialiased">
        {children}
      </body>
    </html>
  );
}
