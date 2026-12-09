"""The one LLM interface used by every SIDANG MESIN agent (TR-AI-02, TR-ARC-03).

No provider SDK may be imported outside ``backend/app/trial/llm/``. Agents only
see this protocol, so the provider can be swapped from configuration.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict


class LLMUsage(BaseModel):
    """Token usage and timing recorded with every trial (TR-AI-07, TR-OBS-02)."""

    model_config = ConfigDict(extra="forbid")

    model: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: float = 0.0


class LLMProviderError(RuntimeError):
    """A provider call failed or returned something that was not JSON."""


class LLMValidationError(RuntimeError):
    """The returned JSON did not match the requested schema."""


@runtime_checkable
class LLMProvider(Protocol):
    """Provider-independent JSON completion interface (TR-AI-02)."""

    name: str
    model: str

    async def complete_json(
        self,
        system: str,
        user: str,
        json_schema: dict[str, Any],
        timeout: float,
    ) -> tuple[dict[str, Any], LLMUsage]:
        """Return parsed JSON and usage, or raise LLMProviderError."""
        ...
