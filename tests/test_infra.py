"""Tests for cache, rate limiter, config and HTTP client guards."""

from __future__ import annotations

import pytest

from app.cache import TTLCache
from app.config import Settings
from app.http_client import UpstreamError, fetch_json
from app.security import RateLimiter


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_cache_expiry_and_lru() -> None:
    clock = Clock()
    cache: TTLCache[int] = TTLCache(10, max_entries=2, clock=clock)
    cache.set("a", 1)
    cache.set("b", 2)
    assert cache.get("a") == 1  # a is now most recent
    cache.set("c", 3)           # evicts b
    assert cache.get("b") is None and len(cache) == 2
    clock.now = 11
    assert cache.get("a") is None
    assert cache.get_or_compute("d", lambda: 4) == 4
    assert cache.get_or_compute("d", lambda: 5) == 4


def test_cache_rejects_bad_config() -> None:
    with pytest.raises(ValueError):
        TTLCache(0)


def test_rate_limiter_window_and_pruning() -> None:
    clock = Clock()
    limiter = RateLimiter(2, window_seconds=60, clock=clock, max_clients=2)
    assert limiter.allow("a") == (True, 0)
    assert limiter.allow("a") == (True, 0)
    allowed, retry = limiter.allow("a")
    assert not allowed and 1 <= retry <= 61
    clock.now = 61
    assert limiter.allow("a")[0]
    limiter.allow("b")
    assert limiter.allow("c")[0]  # forces prune without crashing


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", " abc ")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "not-a-number")
    monkeypatch.setenv("HTTP_TIMEOUT", "-3")
    monkeypatch.setenv("GEMINI_MODEL", "")
    settings = Settings.from_env()
    assert settings.gemini_api_key == "abc" and settings.ai_enabled
    assert settings.rate_limit_per_minute == 30
    assert settings.http_timeout == 8.0
    assert settings.gemini_model == "gemini-2.5-flash"


def test_fetch_json_refuses_plain_http() -> None:
    with pytest.raises(UpstreamError):
        fetch_json("http://example.com")


def test_fetch_json_wraps_network_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.request

    def boom(*_args, **_kwargs):
        raise OSError("no network")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(UpstreamError):
        fetch_json("https://example.com", params={"a": 1})


def test_fetch_json_decodes_and_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.request

    class Resp:
        def __init__(self, body: bytes) -> None:
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self, _n: int) -> bytes:
            return self.body

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: Resp(b'{"ok": true}'))
    assert fetch_json("https://example.com", body={"x": 1}) == {"ok": True}
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: Resp(b"<html>"))
    with pytest.raises(UpstreamError):
        fetch_json("https://example.com")
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: Resp(b"x" * (2 * 1024 * 1024 + 2)))
    with pytest.raises(UpstreamError):
        fetch_json("https://example.com")
