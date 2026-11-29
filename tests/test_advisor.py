"""Tests for the recommendation engine and impact maths."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.advisor import (
    build_plan, cigarette_equivalent, inhaled_dose_ug, weekly_commute_co2_kg,
)
from app.air import AirQualityService
from app.cache import TTLCache
from app.validation import Profile

from .conftest import FakeFetcher, make_air_response


def report_for(pm25: float, pm10: float = 50.0):
    from app.air import AIR_URL, GEOCODE_URL
    from .conftest import GEO_RESPONSE
    service = AirQualityService(TTLCache(60), fetcher=FakeFetcher({
        GEOCODE_URL: GEO_RESPONSE, AIR_URL: make_air_response(pm25, pm10),
    }))
    location = service.geocode("Delhi")
    assert location is not None
    return service.report(location)


def tip_ids(plan: dict) -> set[str]:
    return {tip["id"] for section in plan["sections"] for tip in section["tips"]}


def test_dose_and_emission_helpers() -> None:
    assert inhaled_dose_ug(100, 3.0, 1) == 300
    assert inhaled_dose_ug(-1, 3.0, 1) == 0
    assert weekly_commute_co2_kg("car_petrol", 10, 5) == pytest.approx(17.0)
    assert weekly_commute_co2_kg("unknown", 10, 5) == 0
    assert cigarette_equivalent(220) == 10.0


def test_severe_day_driver_with_kids_gets_high_impact_plan() -> None:
    profile = Profile(city="Delhi", commute_mode="car_petrol", commute_km=12, commute_days=5,
                      outdoor_exercise_minutes=45, members=("children",), cooking_fuel="biomass",
                      heating="coal_angithi")
    plan = build_plan(profile, report_for(300))
    ids = tip_ids(plan)
    assert {"exercise-indoors", "n95-commute", "hepa-bedroom", "clean-cooking", "no-indoor-fire",
            "switch-commute", "carpool", "wfh-day", "care-children"} <= ids
    assert [s["id"] for s in plan["sections"]] == ["routine", "indoor", "alternatives"]
    assert plan["totals"]["co2_saved_kg_per_week"] == pytest.approx(18.0)  # (0.17 - 0.02) kg/km × 24 km × 5 days
    assert plan["totals"]["pm25_dose_avoided_ug_per_day"] > 0
    assert all(t["impact"] for s in plan["sections"] for t in s["tips"])


def test_clean_day_metro_user_gets_light_plan() -> None:
    profile = Profile(city="Shimla", commute_mode="metro", outdoor_exercise_minutes=30, has_purifier=True)
    plan = build_plan(profile, report_for(10, 20))
    ids = tip_ids(plan)
    assert "exercise-indoors" not in ids and "n95-commute" not in ids and "switch-commute" not in ids
    assert "hepa-maintain" in ids and "kitchen-exhaust" in ids
    assert plan["totals"]["co2_saved_kg_per_week"] == 0
    assert "Good" in plan["headline"]


def test_short_trip_suggests_cycling_and_gas_heater_tip() -> None:
    profile = Profile(city="Pune", commute_mode="two_wheeler", commute_km=4, heating="gas")
    ids = tip_ids(build_plan(profile, report_for(80)))
    assert "gas-heater" in ids
    plan = build_plan(profile, report_for(80))
    switch = next(t for s in plan["sections"] for t in s["tips"] if t["id"] == "switch-commute")
    assert "cycling" in switch["title"]


def test_work_from_home_skips_commute_tips() -> None:
    profile = Profile(city="Delhi", commute_mode="work_from_home")
    ids = tip_ids(build_plan(profile, report_for(300)))
    assert not ids & {"n95-commute", "switch-commute", "wfh-day"}


def test_sensitive_members_always_get_care_note() -> None:
    profile = replace(Profile(city="Goa"), members=("heart", "respiratory"))
    ids = tip_ids(build_plan(profile, report_for(10, 20)))
    assert {"care-heart", "care-respiratory"} <= ids
