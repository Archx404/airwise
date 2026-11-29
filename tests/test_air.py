"""Tests for NAQI maths, forecast windows and the Open-Meteo client."""

from __future__ import annotations

import pytest

from app.air import (
    AIR_URL, GEOCODE_URL, PM10_BREAKPOINTS, PM25_BREAKPOINTS, AirQualityService,
    best_and_worst_windows, categorise, naqi, sub_index,
)
from app.cache import TTLCache
from app.http_client import UpstreamError

from .conftest import FakeFetcher, make_air_response


@pytest.mark.parametrize(
    ("pm25", "expected"),
    [(0, 0), (-5, 0), (15, 25), (30, 50), (45, 75), (60, 100), (75, 150), (90, 200),
     (105, 250), (120, 300), (185, 350), (250, 400), (375, 450), (900, 500)],
)
def test_pm25_sub_index_matches_cpcb_breakpoints(pm25: float, expected: int) -> None:
    assert sub_index(pm25, PM25_BREAKPOINTS) == expected


def test_pm10_sub_index() -> None:
    assert sub_index(100, PM10_BREAKPOINTS) == 100
    assert sub_index(430, PM10_BREAKPOINTS) == 400


@pytest.mark.parametrize(
    ("index", "key"),
    [(10, "good"), (50, "good"), (51, "satisfactory"), (150, "moderate"), (250, "poor"),
     (350, "very_poor"), (450, "severe"), (999, "severe")],
)
def test_categorise(index: int, key: str) -> None:
    assert categorise(index)[0] == key


def test_naqi_reports_dominant_pollutant() -> None:
    assert naqi(200, 100) == (sub_index(200, PM25_BREAKPOINTS), "PM2.5")
    assert naqi(20, 400)[1] == "PM10"


def test_best_window_is_daytime_and_cleanest() -> None:
    data = make_air_response(200)
    best, worst = best_and_worst_windows(data["hourly"]["time"], data["hourly"]["pm2_5"], "2026-11-29T08:00")
    assert best is not None and worst is not None
    assert best["start"] == "2026-11-29T13:00"
    assert best["pm25"] < worst["pm25"]
    assert 6 <= int(best["start"][11:13]) <= 20


def test_windows_skip_missing_values_and_past_hours() -> None:
    times = ["2026-11-29T05:00", "2026-11-29T10:00", "2026-11-29T11:00", "2026-11-29T12:00"]
    best, _ = best_and_worst_windows(times, [1.0, None, 50.0, 60.0], "2026-11-29T09:30")
    assert best == {"start": "2026-11-29T11:00", "end": "2026-11-29T12:00", "pm25": 55.0}


def test_windows_empty_forecast() -> None:
    assert best_and_worst_windows([], [], "2026-11-29T08:00") == (None, None)


def test_report_parses_and_caches(fetcher: FakeFetcher) -> None:
    service = AirQualityService(TTLCache(60), fetcher=fetcher)
    location = service.geocode("Delhi")
    assert location is not None and location.country == "India"
    report = service.report(location)
    assert report.pm25 == 180.0 and report.category == "very_poor"
    assert report.us_aqi == 230 and len(report.forecast) == 24
    service.geocode("DELHI")
    service.report(location)
    assert [url for url, _ in fetcher.calls] == [GEOCODE_URL, AIR_URL]


def test_geocode_no_results_is_not_cached() -> None:
    fake = FakeFetcher({GEOCODE_URL: {"results": []}})
    service = AirQualityService(TTLCache(60), fetcher=fake)
    assert service.geocode("Nowhere") is None
    assert service.geocode("Nowhere") is None
    assert len(fake.calls) == 2


def test_malformed_payloads_raise_upstream_error() -> None:
    fake = FakeFetcher({GEOCODE_URL: {"results": [{"name": "X"}]}, AIR_URL: {"current": {}}})
    service = AirQualityService(TTLCache(60), fetcher=fake)
    with pytest.raises(UpstreamError):
        service.geocode("X")
    from app.air import Location
    with pytest.raises(UpstreamError):
        service.report(Location("X", "", "", 1.0, 2.0, "UTC"))
