"""Shared fixtures: fake upstream services so tests never touch the network."""

from __future__ import annotations

import json
from typing import Any

import pytest

from app import create_app
from app.air import AIR_URL, GEOCODE_URL, AirQualityService
from app.cache import TTLCache
from app.config import Settings
from app.gemini import GeminiClient
from app.http_client import UpstreamError

GEO_RESPONSE = {
    "results": [{
        "name": "New Delhi", "country": "India", "admin1": "Delhi",
        "latitude": 28.6139, "longitude": 77.209, "timezone": "Asia/Kolkata",
    }]
}


def make_air_response(pm25: float = 180.0, pm10: float = 260.0) -> dict[str, Any]:
    """A realistic Open-Meteo air-quality payload with a 48-hour forecast."""
    times = [f"2026-11-29T{h:02d}:00" for h in range(24)] + [f"2026-11-30T{h:02d}:00" for h in range(24)]
    # Morning peak, cleaner afternoon: mimics winter inversion behaviour.
    shape = [1.4, 1.4, 1.5, 1.5, 1.6, 1.6, 1.7, 1.8, 1.6, 1.3, 1.0, 0.8,
             0.6, 0.5, 0.45, 0.5, 0.7, 0.9, 1.1, 1.2, 1.3, 1.3, 1.4, 1.4]
    values = [round(pm25 * s, 1) for s in shape * 2]
    return {
        "current": {
            "time": "2026-11-29T08:00", "pm2_5": pm25, "pm10": pm10,
            "nitrogen_dioxide": 60.2, "ozone": 20.1, "carbon_monoxide": 900.0, "us_aqi": 230,
        },
        "hourly": {"time": times, "pm2_5": values},
    }


class FakeFetcher:
    """Records calls and returns canned JSON per URL."""

    def __init__(self, responses: dict[str, Any] | None = None) -> None:
        self.responses = responses if responses is not None else {
            GEOCODE_URL: GEO_RESPONSE, AIR_URL: make_air_response(),
        }
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, url: str, **kwargs: Any) -> Any:
        self.calls.append((url, kwargs))
        for prefix, value in self.responses.items():
            if url.startswith(prefix):
                if isinstance(value, Exception):
                    raise value
                return value
        raise UpstreamError("no fake for " + url)


def gemini_reply(obj: Any) -> dict[str, Any]:
    """Wrap an object the way the Gemini REST API returns JSON output."""
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}}]}


VALID_BRIEF = {
    "summary": "Severe smog this morning; protect the kids and shift outdoor time to 2 pm.",
    "top_actions": [
        {"title": "Purifier in the bedroom", "why": "Kids sleep 10 hours", "impact": "Avoids ~200 µg PM2.5 nightly"},
        {"title": "Metro not car", "why": "Cuts local exhaust", "impact": "Saves 15 kg CO₂ weekly"},
    ],
    "encouragement": "Small steps add up.",
}


@pytest.fixture()
def fetcher() -> FakeFetcher:
    return FakeFetcher()


@pytest.fixture()
def gemini_fetcher() -> FakeFetcher:
    return FakeFetcher({"https://generativelanguage.googleapis.com": gemini_reply(VALID_BRIEF)})


@pytest.fixture()
def make_client(fetcher: FakeFetcher):
    """Build a Flask test client with optional Gemini fetcher and settings."""

    def _make(gemini_fetch: FakeFetcher | None = None, **overrides: Any):
        settings = Settings(gemini_api_key="test-key" if gemini_fetch else "", **overrides)
        cache: TTLCache[Any] = TTLCache(60, 100)
        air = AirQualityService(cache, fetcher=fetcher)
        ai = GeminiClient(settings.gemini_api_key, settings.gemini_model, TTLCache(60, 100),
                          fetcher=gemini_fetch or FakeFetcher({}))
        app = create_app(settings, air_service=air, gemini=ai)
        app.testing = True
        return app.test_client()

    return _make


@pytest.fixture()
def client(make_client):
    return make_client()
