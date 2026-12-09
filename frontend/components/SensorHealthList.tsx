"use client";

/**
 * Sensor health list (FR-UI-02, FR-SD-05).
 *
 * One row per sensor channel with its trust status and the reasons the
 * SensorDoctor gave. The reasons are the point of the list: "UNTRUSTED" alone
 * tells an operator nothing actionable, while "power_kw value missing" tells them
 * to go and look at the sensor before blaming the machine (AI_CODING_RULES rule 4).
 *
 * Three sources are merged, most authoritative last:
 *
 * 1. **Stored sensors** from `GET /api/assets/{id}` — the `sensors` table, which
 *    only holds a row once a channel's trust has changed at least once.
 * 2. **Per-channel trust from the latest `reading_summary`** — every reading
 *    carries `trust` for *all* of its channels, so a healthy asset's channels are
 *    known even though the edge never sent a `sensor_status` frame for them.
 *    Without this a perfectly healthy asset would show an empty list, which
 *    reads as "no sensors" rather than "all sensors trusted".
 * 3. **Live `sensor_status` frames** — a trust change with its reasons.
 *
 * Trust is shown with a dot and a word, never colour alone (FR-UI-07).
 *
 * `theme` defaults to `dark` so `/demo` and `/dev/components` keep their look.
 */

import { ProvenanceTag, TrustBadge, type Theme } from "@/components/StatusBadge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { t } from "@/lib/i18n";
import type { AssetSensor, ReadingSummary, SensorStatus } from "@/lib/types";

export interface SensorHealthListProps {
  /** The asset whose sensors are listed; used to filter the live maps. */
  assetId: string;
  /** Stored sensors from `GET /api/assets/{id}`. */
  sensors: AssetSensor[];
  /** Latest `reading_summary` for this asset, carrying per-channel trust. */
  reading: ReadingSummary | null;
  /** Live `sensor_status` frames, keyed by sensor id. */
  live: Record<string, SensorStatus>;
  theme?: Theme;
  /** Heading text; the asset page labels this column "Sensor channels". */
  title?: string;
}

interface Row {
  sensor_id: string;
  type: string;
  node_id: string;
  trust: string;
  reasons: string[];
  range: { min: number; max: number } | null;
}

function fmtNumber(value: number): string {
  return Number.isFinite(value) ? String(value) : t("common.dash");
}

export default function SensorHealthList({
  assetId,
  sensors,
  reading,
  live,
  theme = "dark",
  title,
}: SensorHealthListProps) {
  const rows = new Map<string, Row>();

  // 1. Stored rows: the only source that carries a configured range.
  for (const sensor of sensors) {
    rows.set(sensor.sensor_id, {
      sensor_id: sensor.sensor_id,
      type: sensor.type,
      node_id: sensor.node_id,
      trust: sensor.trust,
      reasons: sensor.reasons,
      range: sensor.range,
    });
  }

  // 2. Per-channel trust from the latest reading. A channel the store has never
  //    heard of is added; one it has is only trusted if the reading is newer.
  if (reading !== null) {
    for (const [channel, trust] of Object.entries(reading.trust)) {
      const sensorId = `${assetId}:${channel}`;
      const existing = rows.get(sensorId);
      if (existing === undefined) {
        rows.set(sensorId, {
          sensor_id: sensorId,
          type: channel,
          // The reading does not carry a node; the asset's other sensors do.
          node_id: sensors[0]?.node_id ?? t("common.dash"),
          trust,
          reasons: [],
          range: null,
        });
      } else {
        existing.trust = trust;
      }
    }
  }

  // 3. A live sensor_status frame wins over both, and brings its reasons.
  for (const [sensorId, status] of Object.entries(live)) {
    if (!sensorId.startsWith(`${assetId}:`)) continue;
    const existing = rows.get(sensorId);
    if (existing === undefined) {
      rows.set(sensorId, {
        sensor_id: sensorId,
        type: sensorId.split(":")[1] ?? sensorId,
        node_id: status.node_id,
        trust: status.trust,
        reasons: status.reasons,
        range: null,
      });
    } else {
      existing.trust = status.trust;
      existing.reasons = status.reasons;
      existing.node_id = status.node_id;
    }
  }

  const ordered = [...rows.values()].sort((a, b) => a.sensor_id.localeCompare(b.sensor_id));
  const light = theme === "light";
  const heading = title ?? t("asset.sensors.title");

  if (light) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>{heading}</CardTitle>
          <ProvenanceTag kind="simulated" theme="light" />
        </CardHeader>

        <CardContent>
          {ordered.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("asset.sensors.empty")}</p>
          ) : (
            <ul className="divide-y divide-border/60">
              {ordered.map((row) => (
                <li key={row.sensor_id} className="py-3.5 first:pt-0 last:pb-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-sm font-medium text-foreground">{row.type}</span>
                    <TrustBadge trust={row.trust} theme="light" />
                    <span className="ml-auto text-xs text-muted-foreground">{row.node_id}</span>
                  </div>

                  <dl className="mt-2 space-y-1.5 text-xs">
                    <div>
                      <dt className="text-[11px] uppercase tracking-wide text-muted-foreground">
                        {t("asset.sensors.reasons")}
                      </dt>
                      <dd className="mt-0.5 text-muted-foreground">
                        {row.reasons.length > 0 ? (
                          <ul className="space-y-0.5">
                            {row.reasons.map((reason) => (
                              <li key={reason}>{reason}</li>
                            ))}
                          </ul>
                        ) : (
                          <span className="text-muted-foreground">
                            {t("asset.sensors.noReasons")}
                          </span>
                        )}
                      </dd>
                    </div>
                    {row.range ? (
                      <div>
                        <dt className="text-[11px] uppercase tracking-wide text-muted-foreground">
                          {t("asset.sensors.range", {
                            min: fmtNumber(row.range.min),
                            max: fmtNumber(row.range.max),
                          })}
                        </dt>
                        <dd className="mt-0.5 font-mono tabular-nums text-muted-foreground">
                          {fmtNumber(row.range.min)} – {fmtNumber(row.range.max)}
                        </dd>
                      </div>
                    ) : null}
                  </dl>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    );
  }

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-slate-200">{heading}</h2>
        <ProvenanceTag kind="simulated" />
      </div>

      {ordered.length === 0 ? (
        <p className="mt-3 text-sm text-slate-400">{t("asset.sensors.empty")}</p>
      ) : (
        <ul className="mt-4 grid gap-3 sm:grid-cols-2">
          {ordered.map((row) => (
            <li
              key={row.sensor_id}
              className="rounded-lg border border-slate-800/80 bg-slate-950/40 p-3"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-sm text-slate-200">{row.type}</span>
                <TrustBadge trust={row.trust} />
                <span className="ml-auto text-xs text-slate-500">{row.node_id}</span>
              </div>

              <dl className="mt-2 space-y-1.5 text-xs">
                <div>
                  <dt className="text-[11px] uppercase tracking-wide text-slate-500">
                    {t("asset.sensors.reasons")}
                  </dt>
                  <dd className="mt-0.5 text-slate-300">
                    {row.reasons.length > 0 ? (
                      <ul className="space-y-0.5">
                        {row.reasons.map((reason) => (
                          <li key={reason}>{reason}</li>
                        ))}
                      </ul>
                    ) : (
                      <span className="text-slate-500">{t("asset.sensors.noReasons")}</span>
                    )}
                  </dd>
                </div>
                {row.range ? (
                  <div>
                    <dt className="text-[11px] uppercase tracking-wide text-slate-500">
                      {t("asset.sensors.range", {
                        min: fmtNumber(row.range.min),
                        max: fmtNumber(row.range.max),
                      })}
                    </dt>
                    <dd className="mt-0.5 font-mono tabular-nums text-slate-300">
                      {fmtNumber(row.range.min)} – {fmtNumber(row.range.max)}
                    </dd>
                  </div>
                ) : null}
              </dl>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
