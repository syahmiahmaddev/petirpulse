"use client";

/**
 * The technician's inspection form: measurements, condition, what was done.
 *
 * Saves through `POST /api/assets/{id}/maintenance`, which compares the record
 * with the asset's earlier ones and answers with that comparison; the result is
 * shown in place. Numbers are optional, but a record needs at least one value
 * or a note (the API refuses an empty one, and the form says so first).
 *
 * The technician's name is remembered in this browser only, as a convenience.
 */

import { useEffect, useState } from "react";

import InspectionResult from "@/components/inspection/InspectionResult";
import { ApiError, postMaintenance } from "@/lib/api";
import { translatorFor, type Locale } from "@/lib/i18n";
import type {
  InspectionAction,
  InspectionCondition,
  MaintenanceRecord,
} from "@/lib/types";

const CONDITIONS: InspectionCondition[] = ["GOOD", "FAIR", "POOR"];
const ACTIONS: InspectionAction[] = ["INSPECTED", "CLEANED", "ADJUSTED", "REPAIRED", "REPLACED_PART"];
const NAME_KEY = "petirpulse.technician";

const FIELD =
  "w-full rounded-lg border border-border bg-white/[0.04] px-3 py-2.5 text-[15px] text-white placeholder:text-slate-500 focus-visible:border-volt/60";

function readName(): string {
  try {
    return window.localStorage.getItem(NAME_KEY) ?? "";
  } catch {
    return "";
  }
}

function saveName(name: string) {
  try {
    window.localStorage.setItem(NAME_KEY, name);
  } catch {
    // Storage can be off (private mode); the name is only a convenience.
  }
}

function toNumber(raw: string): number | null {
  const trimmed = raw.trim().replace(",", ".");
  if (trimmed === "") return null;
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : null;
}

export default function InspectionForm({
  assetIds,
  defaultAsset,
  workOrderId = null,
  locale = "en",
  onSaved,
  onCancel,
}: {
  assetIds: string[];
  defaultAsset?: string;
  workOrderId?: number | null;
  locale?: Locale;
  onSaved?: (record: MaintenanceRecord) => void;
  onCancel?: () => void;
}) {
  const { t, tKey } = translatorFor(locale);
  const [assetId, setAssetId] = useState(defaultAsset ?? assetIds[0] ?? "");
  const [technician, setTechnician] = useState("");
  const [vibration, setVibration] = useState("");
  const [temp, setTemp] = useState("");
  const [current, setCurrent] = useState("");
  const [condition, setCondition] = useState<InspectionCondition>("GOOD");
  const [action, setAction] = useState<InspectionAction>("INSPECTED");
  const [notes, setNotes] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<MaintenanceRecord | null>(null);

  useEffect(() => setTechnician(readName()), []);
  useEffect(() => {
    if (defaultAsset) setAssetId(defaultAsset);
    else if (!assetId && assetIds[0]) setAssetId(assetIds[0]);
  }, [defaultAsset, assetIds, assetId]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const values = {
      vibration_mm_s: toNumber(vibration),
      temp_c: toNumber(temp),
      current_a: toNumber(current),
    };
    if (Object.values(values).every((value) => value === null) && notes.trim() === "") {
      setError(t("insp.needValue"));
      return;
    }
    setPending(true);
    setError(null);
    try {
      const record = await postMaintenance(assetId, {
        technician: technician.trim() || "technician",
        condition,
        action_taken: action,
        notes: notes.trim(),
        work_order_id: workOrderId,
        ...values,
      });
      saveName(technician.trim());
      setSaved(record);
      setVibration("");
      setTemp("");
      setCurrent("");
      setNotes("");
      onSaved?.(record);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : String(caught));
    } finally {
      setPending(false);
    }
  };

  return (
    <form onSubmit={(event) => void submit(event)} className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="space-y-1.5">
          <span className="text-sm text-slate-300">{t("insp.asset")}</span>
          <select
            value={assetId}
            onChange={(event) => setAssetId(event.target.value)}
            className={`${FIELD} font-mono`}
            disabled={defaultAsset !== undefined && workOrderId !== null}
          >
            {assetIds.map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
        </label>
        <label className="space-y-1.5">
          <span className="text-sm text-slate-300">{t("insp.technician")}</span>
          <input
            value={technician}
            onChange={(event) => setTechnician(event.target.value)}
            autoComplete="name"
            maxLength={64}
            className={FIELD}
          />
        </label>
      </div>

      <div className="grid grid-cols-3 gap-3">
        {(
          [
            ["insp.vibration", vibration, setVibration],
            ["insp.temp", temp, setTemp],
            ["insp.current", current, setCurrent],
          ] as const
        ).map(([label, value, set]) => (
          <label key={label} className="space-y-1.5">
            <span className="text-xs text-slate-300 sm:text-sm">{t(label)}</span>
            <input
              value={value}
              onChange={(event) => set(event.target.value)}
              inputMode="decimal"
              className={`${FIELD} tabular-nums`}
            />
          </label>
        ))}
      </div>

      <fieldset className="space-y-1.5">
        <legend className="text-sm text-slate-300">{t("insp.condition")}</legend>
        <div className="grid grid-cols-3 gap-2">
          {CONDITIONS.map((option) => (
            <label
              key={option}
              className={`cursor-pointer rounded-lg border px-3 py-2.5 text-center text-sm transition-colors ${
                condition === option
                  ? option === "POOR"
                    ? "border-rose-400/60 bg-rose-500/15 text-white"
                    : option === "FAIR"
                      ? "border-amber-400/60 bg-amber-400/15 text-white"
                      : "border-emerald-400/60 bg-emerald-400/15 text-white"
                  : "border-border bg-white/[0.03] text-slate-300"
              }`}
            >
              <input
                type="radio"
                name="condition"
                value={option}
                checked={condition === option}
                onChange={() => setCondition(option)}
                className="sr-only"
              />
              {tKey(`insp.condition.${option}`)}
            </label>
          ))}
        </div>
      </fieldset>

      <label className="block space-y-1.5">
        <span className="text-sm text-slate-300">{t("insp.action")}</span>
        <select
          value={action}
          onChange={(event) => setAction(event.target.value as InspectionAction)}
          className={FIELD}
        >
          {ACTIONS.map((option) => (
            <option key={option} value={option}>
              {tKey(`insp.action.${option}`)}
            </option>
          ))}
        </select>
      </label>

      <label className="block space-y-1.5">
        <span className="text-sm text-slate-300">{t("insp.notes")}</span>
        <textarea
          value={notes}
          onChange={(event) => setNotes(event.target.value)}
          rows={3}
          maxLength={2000}
          placeholder={t("insp.notesHint")}
          className={FIELD}
        />
      </label>

      {error ? (
        <p role="alert" className="text-sm text-rose-300">
          {error}
        </p>
      ) : null}

      <div className="flex flex-wrap gap-2">
        <button
          type="submit"
          disabled={pending || !assetId}
          className="flex-1 rounded-lg bg-volt px-4 py-3 text-[15px] font-semibold text-[#05070d] transition-opacity disabled:opacity-60 sm:flex-none"
        >
          {pending ? t("insp.saving") : t("insp.save")}
        </button>
        {onCancel ? (
          <button
            type="button"
            onClick={onCancel}
            className="rounded-lg border border-border px-4 py-3 text-[15px] text-slate-300"
          >
            {t("insp.cancel")}
          </button>
        ) : null}
      </div>

      {saved ? <InspectionResult record={saved} locale={locale} /> : null}
    </form>
  );
}
