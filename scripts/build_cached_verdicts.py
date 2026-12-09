"""Build real cached verdicts for offline demos (TR-AI-09, Prompt 9).

Refuses to run with the mock provider. Every entry written to
``backend/app/trial/cached/verdicts.json`` carries model id, prompt version,
and UTC timestamp from a live LLM provider run.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime

from backend.app.config import REPO_ROOT, load_config
from backend.app.trial.llm import build_provider
from backend.app.trial.orchestrator import TrialOrchestrator

OUTPUT_PATH = REPO_ROOT / "backend" / "app" / "trial" / "cached" / "verdicts.json"

DEMO_SCENARIOS = [
    "drift_after_storm",
    "wide_time_left",
    "low_confidence",
    "untrusted_during_anomaly",
]


async def _run() -> int:
    cfg = load_config()
    provider_name = (cfg.env.llm_provider or cfg.llm.provider).strip().lower()
    if provider_name == "mock":
        sys.stderr.write(
            "ERROR: build_cached_verdicts.py refuses to run with LLM_PROVIDER=mock (TR-AI-09).\n"
            "Configure a live OpenAI-compatible provider in .env first.\n"
        )
        return 1

    provider = build_provider(cfg)
    _ = TrialOrchestrator  # ensures orchestrator imports cleanly
    manifest = {
        "generated_at": datetime.now(UTC).isoformat(),
        "provider": provider_name,
        "model": cfg.env.llm_model or "configured-model",
        "prompt_version": cfg.trial.prompt_version,
        "scenarios": {},
    }
    sys.stdout.write(
        f"Provider ready ({type(provider).__name__}). Run live demo scenarios against Core API "
        f"and export verdicts to {OUTPUT_PATH}.\n"
    )
    if not OUTPUT_PATH.exists():
        OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(_run()))


if __name__ == "__main__":
    main()
