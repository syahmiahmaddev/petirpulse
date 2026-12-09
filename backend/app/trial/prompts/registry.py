"""Versioned system-prompt registry (FR-TR-01, section 3.2).

Prompts live in Markdown so they can be reviewed and versioned independently
of code. Only known versions are loadable; a config value cannot traverse the
filesystem.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from backend.app.trial.prompts.roles import AgentRole

PROMPTS_DIR = Path(__file__).resolve().parent
SUPPORTED_VERSIONS = ("v1", "v2")
_FILENAMES: dict[AgentRole, str] = {
    "PROSECUTOR": "prosecutor.md",
    "DEFENCE": "defence.md",
    "WITNESS": "sensor_witness.md",
    "JUDGE": "judge.md",
}


@lru_cache(maxsize=8)
def system_prompt(role: AgentRole, version: str) -> str:
    """Load the system prompt for a role and supported version."""
    if version not in SUPPORTED_VERSIONS:
        raise ValueError(f"unsupported prompt version {version!r}")
    path = PROMPTS_DIR / version / _FILENAMES[role]
    if not path.is_file():
        raise ValueError(f"prompt file missing for {role} {version}")
    return path.read_text(encoding="utf-8").strip()
