"""LLM provider selection (TR-AI-02). Only this package may know a provider SDK."""

from __future__ import annotations

import os

from backend.app.config import AppConfig
from backend.app.trial.llm.base import LLMProvider, LLMProviderError, LLMUsage
from backend.app.trial.llm.mock import MockLLMProvider
from backend.app.trial.llm.openai_compatible import OpenAICompatibleProvider

__all__ = [
    "LLMProvider",
    "LLMProviderError",
    "LLMUsage",
    "MockLLMProvider",
    "OpenAICompatibleProvider",
    "build_provider",
]


def _tokens_per_minute(cfg: AppConfig) -> int | None:
    """Pacing limit: LLM_TOKENS_PER_MINUTE in the environment wins over config.

    The limit belongs to the provider plan, which is chosen in .env, so it can be
    set there too. Empty or 0 turns pacing off.
    """
    raw = os.environ.get("LLM_TOKENS_PER_MINUTE")
    if raw is None:
        raw = cfg.env.llm_tokens_per_minute  # the same name, read from .env
    if raw is None:
        return cfg.llm.tokens_per_minute
    raw = raw.strip()
    if raw in ("", "0"):
        return None
    try:
        return int(raw)
    except ValueError:
        return cfg.llm.tokens_per_minute


def build_provider(cfg: AppConfig) -> LLMProvider:
    """Build the configured provider without ever logging its credentials."""
    provider = os.getenv("LLM_PROVIDER") or cfg.llm.provider
    if provider == "mock":
        return MockLLMProvider(evidence_aware=True)
    if provider != "openai_compatible":
        raise LLMProviderError(f"unsupported LLM provider {provider!r}")
    return OpenAICompatibleProvider(
        api_key=os.getenv(cfg.llm.api_key_env) or cfg.env.llm_api_key,
        base_url=os.getenv(cfg.llm.base_url_env) or cfg.env.llm_base_url,
        model=os.getenv(cfg.llm.model_env) or cfg.env.llm_model,
        temperature=cfg.trial.temperature,
        max_retries=int(getattr(cfg.trial, "retries_per_call", 1)),
        reasoning_effort=cfg.llm.reasoning_effort,
        tokens_per_minute=_tokens_per_minute(cfg),
        output_token_reserve=cfg.llm.output_token_reserve,
    )
