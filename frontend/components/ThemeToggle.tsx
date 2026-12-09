"use client";

/**
 * Light / dark switch. The choice is kept in this browser only (a convenience,
 * not shared state) and applied as the `light` class on <html>; `THEME_SCRIPT`
 * applies it before the first paint so a light-mode reader never sees a dark
 * flash.
 */

import { Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";

import { t } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const KEY = "petirpulse.theme";

/** Inline in <head>: runs before React, so the page paints in the stored theme. */
export const THEME_SCRIPT = `try{if(localStorage.getItem("${KEY}")==="light")document.documentElement.classList.add("light")}catch(e){}`;

export default function ThemeToggle({ className }: { className?: string }) {
  const [light, setLight] = useState(false);

  useEffect(() => {
    setLight(document.documentElement.classList.contains("light"));
  }, []);

  function toggle() {
    const next = !light;
    setLight(next);
    document.documentElement.classList.toggle("light", next);
    try {
      window.localStorage.setItem(KEY, next ? "light" : "dark");
    } catch {
      // Storage can be unavailable (private mode); the switch still works for this visit.
    }
  }

  const label = light ? t("theme.toDark") : t("theme.toLight");
  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={label}
      title={label}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs text-slate-300 transition-colors hover:text-white",
        className,
      )}
    >
      {light ? <Moon aria-hidden="true" className="h-3.5 w-3.5" /> : <Sun aria-hidden="true" className="h-3.5 w-3.5" />}
      <span>{light ? t("theme.dark") : t("theme.light")}</span>
    </button>
  );
}
