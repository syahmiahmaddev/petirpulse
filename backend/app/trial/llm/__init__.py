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
        tokens_per_minute=cfg.llm.tokens_per_minute,
        output_token_reserve=cfg.llm.output_token_reserve,
    )
