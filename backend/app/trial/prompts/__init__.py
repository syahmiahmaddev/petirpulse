"""Versioned prompts for the four SIDANG MESIN agents."""

from __future__ import annotations

from backend.app.trial.prompts.registry import SUPPORTED_VERSIONS, system_prompt
from backend.app.trial.prompts.roles import AgentRole
from backend.app.trial.prompts.v1 import PROMPT_VERSION, build_user_prompt

__all__ = [
    "PROMPT_VERSION",
    "SUPPORTED_VERSIONS",
    "AgentRole",
    "build_user_prompt",
    "system_prompt",
]
