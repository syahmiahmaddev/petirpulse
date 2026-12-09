"""Technician summaries (FR-WO-08, TDD 4.6).

The Judge's reason and actions are rendered as a short plain-language summary
in English and in Bahasa Melayu. One LLM call is made per work order; the
result is cached in the ``work_orders`` table (``summary_en`` / ``summary_ms``).
If the LLM call fails or is unavailable, a deterministic template fallback is
used instead.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel

from backend.app.config import AppConfig, load_config
from backend.app.models import Issue, WorkOrder
from backend.app.trial.llm.base import LLMProvider, LLMProviderError
from backend.app.trial.schemas import Verdict

SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary_en": {"type": "string"},
        "summary_ms": {"type": "string"},
    },
    "required": ["summary_en", "summary_ms"],
    "additionalProperties": False,
}


class SummaryPayload(BaseModel):
    summary_en: str
    summary_ms: str


def _as_verdict(verdict: Any) -> Verdict | None:
    if verdict is None:
        return None
    if isinstance(verdict, Verdict):
        return verdict
    if isinstance(verdict, dict):
        try:
            return Verdict.model_validate(verdict)
        except (ValueError, TypeError):
            return None
    return None


def template_summary(
    issue: Issue | None = None,
    verdict: Any = None,
) -> tuple[str, str]:
    """Deterministic fallback summary (English + Bahasa Melayu)."""
    v = _as_verdict(verdict)
    reason = (v.reason if v is not None else "").strip()
    actions = v.actions if v is not None else []
    action_text = "; ".join(str(a) for a in (actions or [])).strip()
    asset = getattr(issue, "asset_id", None) if issue is not None else None

    en_parts: list[str] = []
    if reason:
        en_parts.append(reason)
    if action_text:
        en_parts.append(f"Actions: {action_text}.")
    if asset:
        en_parts.append(f"Asset: {asset}.")
    en = " ".join(en_parts).strip() or "Inspect the asset and follow the recommended actions."

    ms_parts: list[str] = []
    if reason:
        ms_parts.append(f"Ringkasan: {reason}")
    if action_text:
        ms_parts.append(f"Tindakan: {action_text}.")
    if asset:
        ms_parts.append(f"Aset: {asset}.")
    ms = " ".join(ms_parts).strip() or "Periksa aset dan ikut tindakan yang disyorkan."

    return en, ms


async def generate_technician_summary(
    provider: LLMProvider,
    cfg: AppConfig | None = None,
    *,
    issue: Issue | None = None,
    work_order: WorkOrder | None = None,
    verdict: Any = None,
) -> tuple[str, str]:
    """Make one LLM call for a summary, falling back to the template on failure."""
    cfg = cfg or load_config()
    v = _as_verdict(verdict)
    timeout = float(cfg.trial.per_call_timeout_s)

    reason = v.reason if v is not None else ""
    actions = v.actions if v is not None else []
    cause = v.cause.value if v is not None else ""
    confidence = v.confidence if v is not None else None

    system = (
        "You are a technician summary writer for PetirPulse. "
        "Render the Judge's reason and actions as a short plain-language summary "
        "in English and in Bahasa Melayu. Return JSON only with keys "
        "summary_en and summary_ms."
    )
    user = json.dumps(
        {
            "asset_id": getattr(issue, "asset_id", None) if issue is not None else None,
            "work_order_id": getattr(work_order, "id", None) if work_order is not None else None,
            "cause": cause,
            "confidence": confidence,
            "reason": reason,
            "actions": actions,
        },
        ensure_ascii=False,
    )

    try:
        payload, _usage = await provider.complete_json(system, user, SUMMARY_SCHEMA, timeout)
        parsed = SummaryPayload.model_validate(payload)
        en = parsed.summary_en.strip()
        ms = parsed.summary_ms.strip()
        if not en or not ms:
            raise ValueError("empty summary")
        return en, ms
    except (LLMProviderError, ValueError, TypeError, RuntimeError):
        return template_summary(issue, verdict)


async def ensure_work_order_summary(
    session: Any,
    work_order: WorkOrder,
    *,
    issue: Issue | None = None,
    verdict: Any = None,
    provider: LLMProvider | None = None,
    cfg: AppConfig | None = None,
) -> WorkOrder:
    """Populate and persist cached summaries for a work order (idempotent)."""
    if work_order.summary_en and work_order.summary_ms:
        return work_order

    cfg = cfg or load_config()
    if provider is None:
        en, ms = template_summary(issue, verdict)
    else:
        en, ms = await generate_technician_summary(
            provider, cfg, issue=issue, work_order=work_order, verdict=verdict
        )

    work_order.summary_en = en
    work_order.summary_ms = ms
    session.add(work_order)
    session.commit()
    session.refresh(work_order)
    return work_order
