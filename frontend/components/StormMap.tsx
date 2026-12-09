"use client";

/**
 * Strike map (FR-STM-03): recent strikes placed around the building.
 *
 * The building sits at the centre. The dashed ring is the correlation radius
 * (`surge.correlation_radius_km`): a strike inside it can be matched to a surge
 * on the building's supply. Dots are sized by strength and fade with age; the
 * newest one pulses. Positions are the API's east/north offsets in km, drawn to
 * scale. Every strike is simulated and the card says so.
 */

import { useEffect, useState } from "react";

import { ProvenanceTag } from "@/components/StatusBadge";
import { getStrikeMap } from "@/lib/api";
import { t } from "@/lib/i18n";
import type { StrikeMap as StrikeMapData } from "@/lib/types";

const POLL_MS = 5_000;
const SIZE = 320;

export default function StormMap() {
  const [data, setData] = useState<StrikeMapData | null>(null);

  useEffect(() => {
    let controller = new AbortController();
    const load = () => {
      controller.abort();
      controller = new AbortController();
      getStrikeMap(controller.signal)
        .then(setData)
        .catch(() => undefined);
    };
    load();
    const timer = setInterval(load, POLL_MS);
    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, []);

  const radius = data?.correlation_radius_km ?? 5;
  const furthest = Math.max(
    radius * 1.6,
    ...(data?.strikes ?? []).map((strike) => Math.hypot(strike.east_km, strike.north_km) * 1.1),
  );
  const scale = SIZE / 2 / furthest;
  const centre = SIZE / 2;
  const strikes = data?.strikes ?? [];
  const newest = strikes[0]?.ts;

  return (
    <section className="panel p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-[15px] font-medium text-white">{t("map.title")}</h3>
          <p className="mt-0.5 max-w-md text-xs text-slate-500">{t("map.subtitle")}</p>
        </div>
        <ProvenanceTag kind="simulated" />
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-6">
        <svg
          viewBox={`0 0 ${SIZE} ${SIZE}`}
          className="h-auto w-full max-w-[320px]"
          role="img"
          aria-label={t("map.legend", { count: strikes.length, km: radius })}
        >
          <defs>
            <radialGradient id="map-bg">
              <stop offset="0" stopColor="#7c8cff" stopOpacity="0.12" />
              <stop offset="1" stopColor="#7c8cff" stopOpacity="0" />
            </radialGradient>
          </defs>
          <circle cx={centre} cy={centre} r={centre} fill="url(#map-bg)" />
          {[0.5, 1].map((fraction) => (
            <circle
              key={fraction}
              cx={centre}
              cy={centre}
              r={radius * scale * fraction * 2 > centre ? centre : radius * scale * fraction * 2}
              fill="none"
              stroke="rgb(124 140 255 / 0.08)"
            />
          ))}
          <circle
            cx={centre}
            cy={centre}
            r={radius * scale}
            fill="rgb(251 191 36 / 0.05)"
            stroke="rgb(251 191 36 / 0.5)"
            strokeDasharray="4 4"
          />
          <line x1={centre} y1="8" x2={centre} y2={SIZE - 8} stroke="rgb(124 140 255 / 0.08)" />
          <line x1="8" y1={centre} x2={SIZE - 8} y2={centre} stroke="rgb(124 140 255 / 0.08)" />
          <text x={centre + 4} y="18" fill="#6b7490" fontSize="10">
            N
          </text>
          {strikes
            .slice()
            .reverse()
            .map((strike, index, all) => {
              const age = (all.length - 1 - index) / Math.max(all.length - 1, 1);
              const x = centre + strike.east_km * scale;
              const y = centre - strike.north_km * scale;
              const r = 2.5 + Math.min(strike.strength_ka, 60) / 12;
              const isNewest = strike.ts === newest;
              return (
                <g key={`${strike.ts}-${index}`}>
                  {isNewest ? (
                    <circle cx={x} cy={y} r={r + 6} fill="none" stroke="#eef1ff" strokeOpacity="0.6">
                      <animate attributeName="r" from={r} to={r + 14} dur="1.6s" repeatCount="indefinite" />
                      <animate attributeName="stroke-opacity" from="0.7" to="0" dur="1.6s" repeatCount="indefinite" />
                    </circle>
                  ) : null}
                  <circle
                    cx={x}
                    cy={y}
                    r={r}
                    fill={strike.distance_km <= radius ? "#fbbf24" : "#7c8cff"}
                    fillOpacity={0.25 + 0.75 * (1 - age)}
                  />
                </g>
              );
            })}
          <rect x={centre - 7} y={centre - 7} width="14" height="14" rx="3" fill="#eef1ff" />
          <rect x={centre - 4} y={centre - 4} width="8" height="8" rx="1.5" fill="#05070d" />
        </svg>
        <div className="space-y-2 text-xs text-slate-400">
          <p className="flex items-center gap-2">
            <span className="inline-block h-3 w-3 rounded-sm bg-flash" /> {t("map.building")}
          </p>
          <p>{strikes.length > 0 ? t("map.legend", { count: strikes.length, km: radius }) : t("map.empty")}</p>
        </div>
      </div>
    </section>
  );
}
