"""Tests for the Gemini client: request shape, output validation, fallbacks."""

from __future__ import annotations

from typing import Any

from app.cache import TTLCache
from app.gemini import API_ROOT, GeminiClient, sanitize_plan
from app.http_client import UpstreamError

from .conftest import VALID_BRIEF, FakeFetcher, gemini_reply

GEMINI = "https://generativelanguage.googleapis.com"


def client(fake: FakeFetcher, key: str = "k") -> GeminiClient:
    return GeminiClient(key, "gemini-2.5-flash", TTLCache(60), fetcher=fake)


def test_personalize_sends_grounded_structured_request() -> None:
    fake = FakeFetcher({GEMINI: gemini_reply(VALID_BRIEF)})
    result = client(fake).personalize({"household": {"city": "Delhi"}}, "hi")
    assert result is not None and len(result["top_actions"]) == 2
    url, kwargs = fake.calls[0]
    assert url == f"{API_ROOT}/gemini-2.5-flash:generateContent"
    assert kwargs["headers"] == {"x-goog-api-key": "k"}
    body: dict[str, Any] = kwargs["body"]
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert "Hindi" in body["systemInstruction"]["parts"][0]["text"]
    assert "<household_data>" in body["contents"][0]["parts"][0]["text"]


def test_personalize_is_cached() -> None:
    fake = FakeFetcher({GEMINI: gemini_reply(VALID_BRIEF)})
    ai = client(fake)
    ai.personalize({"a": 1}, "en")
    ai.personalize({"a": 1}, "en")
    assert len(fake.calls) == 1


def test_disabled_without_key_makes_no_calls() -> None:
    fake = FakeFetcher({GEMINI: gemini_reply(VALID_BRIEF)})
    ai = client(fake, key="")
    assert not ai.enabled
    assert ai.personalize({}, "en") is None and ai.answer("q?", {}, "en") is None
    assert fake.calls == []


def test_failures_fall_back_to_none() -> None:
    for response in (UpstreamError("down"), {"candidates": []}, {"candidates": [{"content": {"parts": [{"text": "not json"}]}}]}):
        assert client(FakeFetcher({GEMINI: response})).personalize({}, "en") is None
        assert client(FakeFetcher({GEMINI: response})).answer("q?", {}, "en") is None


def test_answer_returns_capped_text() -> None:
    fake = FakeFetcher({GEMINI: gemini_reply({"answer": "x" * 5000})})
    answer = client(fake).answer("Is jogging ok?", {"naqi": 300}, "en")
    assert answer is not None and len(answer) == 1200


def test_answer_rejects_wrong_shape() -> None:
    assert client(FakeFetcher({GEMINI: gemini_reply(["nope"])})).answer("q?", {}, "en") is None


def test_sanitize_plan_drops_bad_items_and_caps_length() -> None:
    raw = {
        "summary": "s" * 2000,
        "top_actions": [{"title": "t", "why": "w", "impact": "i"}, {"title": "", "why": "w", "impact": "i"},
                        "junk", {"title": "<b>x</b>", "why": 5, "impact": "i"}] + [{"title": "t", "why": "w", "impact": "i"}] * 10,
        "encouragement": None,
        "injected": "ignore me",
    }
    result = sanitize_plan(raw)
    assert result is not None
    assert len(result["summary"]) == 800
    assert len(result["top_actions"]) == 2  # only first 5 considered; 3 of those invalid
    assert "injected" not in result and result["encouragement"] == ""


def test_sanitize_plan_rejects_invalid() -> None:
    assert sanitize_plan(None) is None
    assert sanitize_plan({"summary": "", "top_actions": []}) is None
    assert sanitize_plan({"summary": "s", "top_actions": "x"}) is None
    assert sanitize_plan({"summary": "s", "top_actions": [{"title": ""}]}) is None
