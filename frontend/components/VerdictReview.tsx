"use client";

/**
 * Operator review of a SIDANG MESIN verdict (FR-WO-05, FR-WO-06).
 *
 * Approve, reject, or override the cause. Every decision needs a reason, and
 * an override needs the corrected cause; the API enforces both and this form
 * says so before sending. The decision is stored by `POST
 * /api/issues/{id}/override`, which answers with the new override rate.
 */

import { Check, PenLine, X } from "lucide-react";
import { useState } from "react";

import { ApiError, postIssueOverride } from "@/lib/api";
import { t, tKey } from "@/lib/i18n";
import type { OverrideRate } from "@/lib/types";

type Action = "APPROVE" | "REJECT" | "OVERRIDE";

const CAUSES = [
  "LIGHTNING_DAMAGE",
  "NORMAL_WEAR_FOULING",
  "NORMAL_LOAD",
  "SENSOR_FAULT",
  "LINK_DOWN",
] as const;

const FIELD =
  "w-full rounded-lg border border-border bg-white/[0.04] px-3 py-2 text-sm text-white placeholder:text-slate-500 focus-visible:border-volt/60";

export default function VerdictReview({
  issueId,
  currentCause,
  onSaved,
}: {
  issueId: number;
  currentCause: string;
  onSaved?: () => void;
}) {
  const [action, setAction] = useState<Action | null>(null);
  const [reason, setReason] = useState("");
  const [newCause, setNewCause] = useState<string>("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<{ action: Action; rate: OverrideRate | null } | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (action === null) return;
    if (reason.trim() === "") {
      setError(t("review.needReason"));
      return;
    }
    if (action === "OVERRIDE" && (newCause === "" || newCause === currentCause)) {
      setError(t("review.needCause"));
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const result = (await postIssueOverride(issueId, {
        action,
        reason: reason.trim(),
        new_cause: action === "OVERRIDE" ? newCause : undefined,
      })) as { override_rate?: OverrideRate };
      setSaved({ action, rate: result.override_rate ?? null });
      setAction(null);
      setReason("");
      onSaved?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("review.failed"));
    } finally {
      setSaving(false);
    }
  }

  const choices: { key: Action; label: string; Icon: typeof Check }[] = [
    { key: "APPROVE", label: t("review.approve"), Icon: Check },
    { key: "REJECT", label: t("review.reject"), Icon: X },
    { key: "OVERRIDE", label: t("review.override"), Icon: PenLine },
  ];

  return (
    <div className="rounded-xl border border-border p-3.5">
      <p className="text-sm text-slate-300">{t("review.title")}</p>

      {saved ? (
        <p role="status" className="mt-2 text-sm text-emerald-300">
          {t(`review.saved.${saved.action}` as "review.saved.APPROVE")}
          {saved.rate && saved.rate.rate !== null
            ? ` ${t("review.rate", {
                pct: Math.round(saved.rate.rate * 100),
                overrides: saved.rate.overrides,
                verdicts: saved.rate.verdicts,
              })}`
            : null}
        </p>
      ) : null}

      <div className="mt-2 flex flex-wrap gap-2" role="group" aria-label={t("review.title")}>
        {choices.map(({ key, label, Icon }) => (
          <button
            key={key}
            type="button"
            aria-pressed={action === key}
            onClick={() => {
              setAction(action === key ? null : key);
              setError(null);
            }}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-sm transition-colors ${
              action === key
                ? "border-volt/60 bg-volt/10 text-white"
                : "border-border text-slate-300 hover:border-slate-500"
            }`}
          >
            <Icon aria-hidden="true" className="h-3.5 w-3.5" strokeWidth={2} />
            {label}
          </button>
        ))}
      </div>

      {action ? (
        <form onSubmit={(event) => void submit(event)} className="mt-3 space-y-2.5">
          {action === "OVERRIDE" ? (
            <label className="block space-y-1">
              <span className="text-xs text-slate-400">{t("review.newCause")}</span>
              <select
                value={newCause}
                onChange={(event) => setNewCause(event.target.value)}
                className={FIELD}
              >
                <option value="">{t("review.pickCause")}</option>
                {CAUSES.filter((cause) => cause !== currentCause).map((cause) => (
                  <option key={cause} value={cause}>
                    {tKey(`cause.${cause}`)}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <label className="block space-y-1">
            <span className="text-xs text-slate-400">{t("review.reason")}</span>
            <textarea
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              rows={2}
              maxLength={2000}
              placeholder={t("review.reasonHint")}
              className={FIELD}
            />
          </label>
          {error ? (
            <p role="alert" className="text-sm text-rose-300">
              {error}
            </p>
          ) : null}
          <button
            type="submit"
            disabled={saving}
            className="rounded-lg bg-volt px-4 py-2 text-sm font-semibold text-[#05070d] transition-opacity disabled:opacity-60"
          >
            {saving ? t("review.saving") : t(`review.submit.${action}` as "review.submit.APPROVE")}
          </button>
        </form>
      ) : null}
    </div>
  );
}
