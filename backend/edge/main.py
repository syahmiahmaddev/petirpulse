"""PetirPulse Edge Service entrypoint (port 8001, TR-ARC-01, TR-ARC-02, TR-AI-01).

The edge service runs as a separate OS process and NEVER calls an LLM.
"""

from __future__ import annotations

from fastapi import FastAPI

app = FastAPI(title="PetirPulse Edge Service", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "edge"}
