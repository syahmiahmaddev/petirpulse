"""OpenAI-compatible JSON completion provider (TR-AI-02, TR-AI-06).

Uses httpx only; no provider SDK is imported. Provider, base URL, API key and
model all come from configuration/environment (AI_CODING_RULES section 3.6).
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

import httpx

from backend.app.trial.llm.base import LLMProviderError, LLMUsage

_JSON_SCHEMA_FORMAT = "json_schema"
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
_SCHEMA_UNSUPPORTED_STATUS = frozenset({400, 404, 422})
_MAX_BACKOFF_S = 30.0
# Groq and OpenAI say how long to wait in the 429 body ("try again in 16.28s",
# "in 1m2.5s"), Gemini "Please retry in 23.4s"; Retry-After is often missing.
_WAIT_HINT = re.compile(r"(?:try again|retry) in (?:(\d+)m)?([\d.]+)s", re.IGNORECASE)
# Added to the provider's own wait hint, so the retry lands after the window.
_WAIT_MARGIN_S = 1.0


# Free tiers limit tokens per minute (Groq gpt-oss: 8000). A four-agent trial
# needs more than that, so the calls are paced on our side: each call waits
# until the last minute's usage leaves room for it, instead of being rejected.
PACING_WINDOW_S = 60.0
# chars per token when estimating a request before it is sent (JSON-heavy text).
_CHARS_PER_TOKEN = 3.2


class TokenPacer:
    """Sliding one-minute token budget shared by every call to one model."""

    def __init__(self, tokens_per_minute: int) -> None:
        self.limit = tokens_per_minute
        self._spent: list[tuple[float, int]] = []
        self._lock = asyncio.Lock()

    def _used(self, now: float) -> int:
        self._spent = [(t, n) for t, n in self._spent if now - t < PACING_WINDOW_S]
        return sum(n for _, n in self._spent)

    async def reserve(self, tokens: int) -> int:
        """Wait until ``tokens`` fit in the last minute's budget; returns its slot."""
        tokens = min(tokens, self.limit)
        async with self._lock:
            while True:
                now = time.monotonic()
                if self._used(now) + tokens <= self.limit:
                    self._spent.append((now, tokens))
                    return len(self._spent) - 1
                oldest = self._spent[0][0]
                await asyncio.sleep(max(0.5, PACING_WINDOW_S - (now - oldest) + 0.5))

    def settle(self, estimated: int, actual: int) -> None:
        """Replace an estimate with what the provider reported it used.

        ``actual`` 0 releases the reservation: a call that was refused or never
        reached the provider spent nothing.
        """
        for index in range(len(self._spent) - 1, -1, -1):
            when, tokens = self._spent[index]
            if tokens == min(estimated, self.limit):
                if actual <= 0:
                    del self._spent[index]
                else:
                    self._spent[index] = (when, actual)
                return


_PACERS: dict[tuple[str, str], TokenPacer] = {}


def pacer_for(base_url: str, model: str, tokens_per_minute: int | None) -> TokenPacer | None:
    if not tokens_per_minute:
        return None
    key = (base_url, model)
    pacer = _PACERS.get(key)
    if pacer is None or pacer.limit != tokens_per_minute:
        pacer = _PACERS[key] = TokenPacer(tokens_per_minute)
    return pacer


def _wait_hint_s(text: str) -> float:
    """Seconds the provider asked us to wait, from its 429 message (0 if none)."""
    match = _WAIT_HINT.search(text or "")
    if match is None:
        return 0.0
    minutes = float(match.group(1) or 0)
    return minutes * 60 + float(match.group(2))


def _is_transient_transport_error(exc: httpx.HTTPError) -> bool:
    """Transient network/timeout failures are worth retrying."""
    return isinstance(exc, (httpx.TransportError, httpx.TimeoutException))


def _backoff_delay(attempt: int) -> float:
    """Exponential backoff: 0.5s, 1s, 2s, ... capped at 8s."""
    return min(0.5 * (2**attempt), _MAX_BACKOFF_S)


class OpenAICompatibleProvider:
    """Call an OpenAI-compatible ``/chat/completions`` endpoint."""

    is_mock = False

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        temperature: float = 0.1,
        max_retries: int = 1,
        reasoning_effort: str | None = None,
        tokens_per_minute: int | None = None,
        output_token_reserve: int = 800,
    ) -> None:
        if not api_key:
            raise LLMProviderError("LLM_API_KEY is not configured")
        if not base_url:
            raise LLMProviderError("LLM_BASE_URL is not configured")
        if not model:
            raise LLMProviderError("LLM_MODEL is not configured")
        if max_retries < 0:
            raise LLMProviderError("max_retries must be >= 0")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.temperature = temperature
        # For reasoning models (gpt-oss on Groq): "low" spends far fewer output
        # tokens, which keeps a four-agent trial inside a free-tier token limit.
        self.reasoning_effort = reasoning_effort or None
        self.output_token_reserve = output_token_reserve
        self.pacer = pacer_for(self.base_url, self.model, tokens_per_minute)
        self.max_retries = max_retries
        self.name = "openai_compatible"

    async def _post_chat(
        self, body: dict[str, Any], headers: dict[str, str], timeout: float
    ) -> httpx.Response:
        """Perform a single ``POST /chat/completions`` request."""
        async with httpx.AsyncClient(timeout=timeout) as client:
            return await client.post(
                f"{self.base_url}/chat/completions", json=body, headers=headers
            )

    async def complete_json(
        self,
        system: str,
        user: str,
        json_schema: dict[str, Any],
        timeout: float,
    ) -> tuple[dict[str, Any], LLMUsage]:
        body: dict[str, Any] = {
            "model": self.model,
            "temperature": self.temperature,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": _JSON_SCHEMA_FORMAT,
                "json_schema": {
                    "name": "sidang_mesin_output",
                    "schema": json_schema,
                    "strict": True,
                },
            },
        }
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        estimate = (
            int((len(system) + len(user) + len(json.dumps(json_schema))) / _CHARS_PER_TOKEN)
            + self.output_token_reserve
        )
        if self.pacer is not None:
            await self.pacer.reserve(estimate)
        try:
            return await self._complete(body, estimate, timeout)
        except BaseException:
            if self.pacer is not None:
                self.pacer.settle(estimate, 0)
            raise

    async def _complete(
        self, body: dict[str, Any], estimate: int, timeout: float
    ) -> tuple[dict[str, Any], LLMUsage]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        max_attempts = max(1, self.max_retries + 1)
        started = time.perf_counter()
        response: httpx.Response | None = None
        use_schema = True
        for attempt in range(max_attempts):
            try:
                response = await self._post_chat(body, headers, timeout)
            except httpx.HTTPError as exc:
                if attempt + 1 < max_attempts and _is_transient_transport_error(exc):
                    await asyncio.sleep(_backoff_delay(attempt))
                    continue
                raise LLMProviderError(f"LLM provider request failed: {exc}") from exc
            status = response.status_code
            if status in _RETRYABLE_STATUS:
                if attempt + 1 < max_attempts:
                    retry_after = 0.0
                    try:
                        retry_after = float(response.headers.get("Retry-After", "0") or 0)
                    except (TypeError, ValueError):
                        retry_after = 0.0
                    # 429 is a token-rate limit: the provider asks us to wait
                    # several seconds, and its Retry-After header is often absent,
                    # so default to a fixed cool-down that outlasts the window.
                    if status == 429:
                        hinted = _wait_hint_s(response.text)
                        delay = max(12.0, retry_after, hinted + _WAIT_MARGIN_S if hinted else 0.0)
                    else:
                        delay = max(_backoff_delay(attempt), retry_after)
                    delay = min(delay, _MAX_BACKOFF_S)
                    await asyncio.sleep(delay)
                    continue
                detail = response.text[:300]
                raise LLMProviderError(
                    f"LLM provider returned HTTP {status} after {max_attempts} attempts: {detail}"
                )
            if (
                status in _SCHEMA_UNSUPPORTED_STATUS
                and "reasoning_effort" in body
                and "reasoning" in response.text.lower()
            ):
                # A model without reasoning controls: ask again without the hint.
                body.pop("reasoning_effort", None)
                continue
            if status in _SCHEMA_UNSUPPORTED_STATUS and use_schema:
                # Some compatible providers reject structured-output mode.
                use_schema = False
                body.pop("response_format", None)
                continue
            break
        if response is None or response.status_code >= 400:
            status = response.status_code if response is not None else None
            detail = response.text[:300] if response is not None else ""
            raise LLMProviderError(f"LLM provider returned HTTP {status}: {detail}")
        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
            payload = json.loads(content)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise LLMProviderError(f"LLM provider returned invalid JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise LLMProviderError("LLM provider returned a non-object JSON value")

        usage_block = data.get("usage") or {}
        if self.pacer is not None:
            self.pacer.settle(
                estimate,
                int(usage_block.get("prompt_tokens") or 0)
                + int(usage_block.get("completion_tokens") or 0),
            )
        usage = LLMUsage(
            model=str(data.get("model") or self.model),
            tokens_in=int(usage_block.get("prompt_tokens") or 0),
            tokens_out=int(usage_block.get("completion_tokens") or 0),
            latency_ms=round((time.perf_counter() - started) * 1000.0, 3),
        )
        return payload, usage
