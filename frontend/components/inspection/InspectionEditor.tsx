"use client";

/**
 * Correct or remove one saved inspection, in place in the history list.
 *
 * Saving sends only what changed (`PATCH /api/maintenance/{id}`); the API then
 * compares the corrected record with the asset's earlier ones again. Deleting
 * asks once for confirmation in the row itself (no browser dialog).
 */

import { Pencil, Trash2 } from "lucide-react";
import { useState } from "react";

import { ApiError, deleteMaintenance, patchMaintenance, type MaintenanceUpdate } from "@/lib/api";
import { t, tKey } from "@/lib/i18n";
import type { InspectionAction, InspectionCondition, MaintenanceRecord } from "@/lib/types";

const CONDITIONS: InspectionCondition[] = ["GOOD", "FAIR", "POOR"];
const ACTIONS: InspectionAction[] = ["INSPECTED", "CLEANED", "ADJUSTED", "REPAIRED", "REPLACED_PART"];
const NUMBERS = ["vibration_mm_s", "temp_c", "current_a"] as const;
const FIELD =
  "w-full rounded-lg border border-border bg-white/[0.04] px-2.5 py-1.5 text-sm text-white focus-visible:border-volt/60";

const asText = (value: number | null) => (value === null ? "" : String(value));

export default function InspectionEditor({
  record,
  onChanged,
}: {
  record: MaintenanceRecord;
  onChanged: () => void;
}) {
  const [mode, setMode] = useState<"idle" | "edit" | "confirmDelete">("idle");
  const [values, setValues] = useState<Record<(typeof NUMBERS)[number], string>>({
    vibration_mm_s: asText(record.vibration_mm_s),
    temp_c: asText(record.temp_c),
    current_a: asText(record.current_a),
  });
  const [condition, setCondition] = useState<InspectionCondition>(record.condition);
  const [action, setAction] = useState<InspectionAction>(record.action_taken);
  const [notes, setNotes] = useState(record.notes);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    const changes: MaintenanceUpdate = {};
    for (const field of NUMBERS) {
      const raw = values[field].trim();
      const next = raw === "" ? null : Number(raw);
      if (next !== null && !Number.isFinite(next)) {
        setError(t("insp.edit.badNumber"));
        return;
      }
      if (next !== record[field]) changes[field] = next;
    }
    if (condition !== record.condition) changes.condition = condition;
    if (action !== record.action_taken) changes.action_taken = action;
    if (notes !== record.notes) changes.notes = notes;
    if (Object.keys(changes).length === 0) {
      setMode("idle");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await patchMaintenance(record.id, changes);
      setMode("idle");
      onChanged();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await deleteMaintenance(record.id);
      onChanged();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : String(caught));
      setBusy(false);
    }
  }

  if (mode === "idle") {
    return (
      <div className="mt-2 flex gap-2">
        <button
          type="button"
          onClick={() => setMode("edit")}
          className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-0.5 text-xs text-slate-300 hover:text-white"
        >
          <Pencil aria-hidden="true" className="h-3 w-3" />
          {t("insp.edit.edit")}
        </button>
        <button
          type="button"
          onClick={() => setMode("confirmDelete")}
          className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-0.5 text-xs text-slate-300 hover:text-rose-300"
        >
          <Trash2 aria-hidden="true" className="h-3 w-3" />
          {t("insp.edit.delete")}
        </button>
      </div>
    );
  }

  if (mode === "confirmDelete") {
    return (
      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
        <span className="text-rose-300">{t("insp.edit.confirm")}</span>
        <button
          type="button"
          disabled={busy}
          onClick={() => void remove()}
          className="rounded-md bg-rose-500/80 px-2 py-0.5 font-medium text-white disabled:opacity-60"
        >
          {t("insp.edit.deleteYes")}
        </button>
        <button type="button" onClick={() => setMode("idle")} className="rounded-md border border-border px-2 py-0.5 text-slate-300">
          {t("insp.edit.cancel")}
        </button>
        {error ? <span className="text-rose-300">{error}</span> : null}
      </div>
    );
  }

  return (
    <form onSubmit={(event) => void save(event)} className="mt-3 space-y-2.5 rounded-lg border border-border p-3">
      <div className="grid grid-cols-3 gap-2">
        {NUMBERS.map((field) => (
          <label key={field} className="space-y-1">
            <span className="text-xs text-slate-400">{t(`insp.field.${field}`)}</span>
            <input
              inputMode="decimal"
              value={values[field]}
              onChange={(event) => setValues((prev) => ({ ...prev, [field]: event.target.value }))}
              className={`${FIELD} tabular-nums`}
            />
          </label>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-2">
        <label className="space-y-1">
          <span className="text-xs text-slate-400">{t("insp.condition")}</span>
          <select value={condition} onChange={(event) => setCondition(event.target.value as InspectionCondition)} className={FIELD}>
            {CONDITIONS.map((name) => (
              <option key={name} value={name}>
                {tKey(`insp.condition.${name}`)}
              </option>
            ))}
          </select>
        </label>
        <label className="space-y-1">
          <span className="text-xs text-slate-400">{t("insp.action")}</span>
          <select value={action} onChange={(event) => setAction(event.target.value as InspectionAction)} className={FIELD}>
            {ACTIONS.map((name) => (
              <option key={name} value={name}>
                {tKey(`insp.action.${name}`)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <label className="block space-y-1">
        <span className="text-xs text-slate-400">{t("insp.notes")}</span>
        <textarea value={notes} onChange={(event) => setNotes(event.target.value)} rows={2} maxLength={2000} className={FIELD} />
      </label>
      {error ? (
        <p role="alert" className="text-xs text-rose-300">
          {error}
        </p>
      ) : null}
      <div className="flex gap-2">
        <button type="submit" disabled={busy} className="rounded-lg bg-volt px-3 py-1.5 text-xs font-semibold text-[#05070d] disabled:opacity-60">
          {busy ? t("insp.edit.saving") : t("insp.edit.save")}
        </button>
        <button type="button" onClick={() => setMode("idle")} className="rounded-lg border border-border px-3 py-1.5 text-xs text-slate-300">
          {t("insp.edit.cancel")}
        </button>
      </div>
      <p className="text-[11px] text-slate-500">{t("insp.edit.hint")}</p>
    </form>
  );
}
