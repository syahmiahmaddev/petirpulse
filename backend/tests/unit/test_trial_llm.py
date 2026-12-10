"""LLM provider tests, offline only (TR-AI-02, TR-AI-09, section 3.5)."""

from __future__ import annotations

import pytest

from backend.app.config import AppConfig, LLMConfig
from backend.app.trial.llm import build_provider
from backend.app.trial.llm.base import LLMProviderError
from backend.app.trial.llm.mock import MockLLMProvider
from backend.app.trial.llm.openai_compatible import OpenAICompatibleProvider
from backend.app.trial.schemas import Argument, Verdict, Witness

PROMPTS = {
    "PROSECUTOR": "You are the Prosecutor in SIDANG MESIN.",
    "DEFENCE": "You are the Defence in SIDANG MESIN.",
    "WITNESS": "You are the Sensor Witness in SIDANG MESIN.",
    "JUDGE": "You are the Judge in SIDANG MESIN.",
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("role", "model"),
    [
        ("PROSECUTOR", Argument),
        ("DEFENCE", Argument),
        ("WITNESS", Witness),
        ("JUDGE", Verdict),
    ],
)
async def test_mock_defaults_are_schema_valid(role: str, model: type) -> None:
    payload, usage = await MockLLMProvider().complete_json(PROMPTS[role], "packet", {}, 5)
    parsed = model.model_validate(payload)
    assert parsed is not None
    assert usage.model == "mock-v1"
    assert usage.tokens_in > 0


@pytest.mark.asyncio
async def test_mock_script_can_fail_then_succeed() -> None:
    valid = {
        "role": "PROSECUTOR",
        "claims": [{"text": "damage", "evidence_ids": ["E4"], "strength": 0.7}],
    }
    provider = MockLLMProvider(responses={"PROSECUTOR": ["not json", valid]})
    with pytest.raises(LLMProviderError):
        await provider.complete_json(PROMPTS["PROSECUTOR"], "packet", {}, 5)
    payload, _ = await provider.complete_json(PROMPTS["PROSECUTOR"], "packet", {}, 5)
    assert payload == valid


@pytest.mark.asyncio
async def test_mock_script_can_raise_provider_errors() -> None:
    provider = MockLLMProvider(responses={"JUDGE": [LLMProviderError("timeout")]})
    with pytest.raises(LLMProviderError, match="timeout"):
        await provider.complete_json(PROMPTS["JUDGE"], "packet", {}, 5)


@pytest.mark.asyncio
async def test_mock_rejects_unknown_role() -> None:
    with pytest.raises(LLMProviderError, match="role"):
        await MockLLMProvider().complete_json("You are a poet.", "packet", {}, 5)


def test_factory_builds_mock_from_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    provider = build_provider(AppConfig(llm=LLMConfig(provider="mock")))
    assert isinstance(provider, MockLLMProvider)
    assert provider.is_mock is True


def test_openai_compatible_requires_credentials() -> None:
    with pytest.raises(LLMProviderError, match="LLM_API_KEY"):
        OpenAICompatibleProvider(api_key="", base_url="https://example.test/v1", model="m")
    with pytest.raises(LLMProviderError, match="LLM_BASE_URL"):
        OpenAICompatibleProvider(api_key="key", base_url="", model="m")
    with pytest.raises(LLMProviderError, match="LLM_MODEL"):
        OpenAICompatibleProvider(api_key="key", base_url="https://example.test/v1", model="")


def test_wait_hint_is_read_from_the_429_message() -> None:
    from backend.app.trial.llm.openai_compatible import _wait_hint_s

    body = '{"error":{"message":"Rate limit reached ... Please try again in 16.2824s. Need more"}}'
    assert _wait_hint_s(body) == pytest.approx(16.2824)
    assert _wait_hint_s("Please try again in 1m2.5s.") == pytest.approx(62.5)
    assert _wait_hint_s("no hint here") == 0.0


@pytest.mark.asyncio
async def test_rate_limit_waits_as_long_as_the_provider_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    from backend.app.trial.llm import openai_compatible as module

    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    ok = {"choices": [{"message": {"content": '{"a": 1}'}}], "usage": {}, "model": "m"}
    replies = [
        httpx.Response(429, text='{"error":{"message":"Please try again in 20.5s."}}'),
        httpx.Response(200, json=ok),
    ]
    sent: list[dict] = []

    async def fake_post(self, body, headers, timeout):
        sent.append(dict(body))
        return replies.pop(0)

    monkeypatch.setattr(module.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(module.OpenAICompatibleProvider, "_post_chat", fake_post)
    provider = module.OpenAICompatibleProvider(
        api_key="k", base_url="https://x", model="m", reasoning_effort="low"
    )
    payload, _ = await provider.complete_json("s", "u", {}, 5.0)
    assert payload == {"a": 1}
    assert slept == [pytest.approx(21.5)]
    assert sent[0]["reasoning_effort"] == "low"


@pytest.mark.asyncio
async def test_pacer_waits_for_room_in_the_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app.trial.llm import openai_compatible as module

    clock = {"now": 1000.0}
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)
        clock["now"] += seconds

    monkeypatch.setattr(module.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(module.asyncio, "sleep", fake_sleep)
    pacer = module.TokenPacer(8000)
    await pacer.reserve(4000)
    await pacer.reserve(3500)
    assert slept == []
    await pacer.reserve(3000)  # would exceed 8000: waits for the first to age out
    assert len(slept) == 1 and slept[0] >= 59


@pytest.mark.asyncio
async def test_a_failed_call_gives_its_tokens_back(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    from backend.app.trial.llm import openai_compatible as module

    async def refuse(self, body, headers, timeout):
        raise httpx.ConnectError("refused")

    async def no_sleep(seconds: float) -> None:
        return None

    monkeypatch.setattr(module.OpenAICompatibleProvider, "_post_chat", refuse)
    monkeypatch.setattr(module.asyncio, "sleep", no_sleep)
    module._PACERS.clear()
    provider = module.OpenAICompatibleProvider(
        api_key="k", base_url="https://y", model="m", tokens_per_minute=8000
    )
    with pytest.raises(module.LLMProviderError):
        await provider.complete_json("s", "u", {}, 1.0)
    assert provider.pacer is not None and provider.pacer._used(module.time.monotonic()) == 0


def test_gemini_retry_hint_is_read_too() -> None:
    from backend.app.trial.llm.openai_compatible import _wait_hint_s

    assert _wait_hint_s("Quota exceeded. Please retry in 23.4s.") == pytest.approx(23.4)


def test_pacing_limit_can_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app.config import load_config
    from backend.app.trial.llm import _tokens_per_minute

    cfg = load_config()
    monkeypatch.setenv("LLM_TOKENS_PER_MINUTE", "250000")
    assert _tokens_per_minute(cfg) == 250000
    monkeypatch.setenv("LLM_TOKENS_PER_MINUTE", "0")
    assert _tokens_per_minute(cfg) is None
    monkeypatch.delenv("LLM_TOKENS_PER_MINUTE")
    assert _tokens_per_minute(cfg) == cfg.llm.tokens_per_minute
