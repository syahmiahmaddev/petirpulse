"use client";

/**
 * A QR code for the technician phone page, so a judge can scan it and receive
 * the next work order on their own phone.
 *
 * The address is this page's own origin + `/phone`, worked out after mount (the
 * server does not know which host the browser used). On localhost the code
 * would be useless to another phone, so the card says so instead of hiding it.
 */

import { QrCode, X } from "lucide-react";
import QRCode from "qrcode";
import { useEffect, useState } from "react";

import { t } from "@/lib/i18n";

export default function PhoneQr({ inline = false }: { inline?: boolean }) {
  const [open, setOpen] = useState(inline);
  const [url, setUrl] = useState<string | null>(null);
  const [svg, setSvg] = useState<string | null>(null);

  useEffect(() => {
    setUrl(`${window.location.origin}/phone`);
  }, []);

  useEffect(() => {
    if (!url || !open) return;
    let cancelled = false;
    QRCode.toString(url, {
      type: "svg",
      margin: 1,
      errorCorrectionLevel: "M",
      color: { dark: "#05070d", light: "#eef1ff" },
    })
      .then((markup) => {
        if (!cancelled) setSvg(markup);
      })
      .catch(() => setSvg(null));
    return () => {
      cancelled = true;
    };
  }, [url, open]);

  const local = url !== null && /\/\/(localhost|127\.0\.0\.1)(:|\/)/.test(url);

  const card = (
    <div className="panel w-[280px] p-4">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-sm font-medium text-white">{t("qr.title")}</p>
          <p className="mt-0.5 text-xs text-slate-400">{t("qr.hint")}</p>
        </div>
        {inline ? null : (
          <button
            type="button"
            onClick={() => setOpen(false)}
            aria-label="Close"
            className="rounded-md p-1 text-slate-400 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>
      {svg ? (
        <div
          className="mx-auto mt-3 w-[200px] overflow-hidden rounded-lg"
          // The markup is generated locally by the qrcode library from our own URL.
          dangerouslySetInnerHTML={{ __html: svg }}
        />
      ) : null}
      {url ? <p className="mt-2 break-all text-center font-mono text-[11px] text-slate-400">{url}</p> : null}
      {local ? <p className="mt-2 text-xs text-amber-200">{t("qr.localhost")}</p> : null}
    </div>
  );

  if (inline) return card;

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="inline-flex items-center gap-1.5 rounded-full border border-border px-2.5 py-1 text-xs text-slate-200 transition-colors hover:border-volt/40 hover:text-white"
      >
        <QrCode aria-hidden="true" className="h-3.5 w-3.5" strokeWidth={1.75} />
        {t("qr.title")}
      </button>
      {open ? <div className="absolute right-0 top-9 z-30">{card}</div> : null}
    </div>
  );
}
