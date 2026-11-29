"""Tests for input validation and sanitisation."""

from __future__ import annotations

import pytest

from app.validation import (
    ValidationError, clean_text, parse_profile, parse_question, validate_city,
)


def test_valid_profile_defaults_and_normalisation() -> None:
    profile = parse_profile({"city": "  New   Delhi ", "members": ["elderly", "children", "children"],
                             "commute_km": "12.5", "has_purifier": True})
    assert profile.city == "New Delhi"
    assert profile.members == ("children", "elderly")
    assert profile.commute_km == 12.5 and profile.has_purifier is True
    assert profile.to_dict()["members"] == ["children", "elderly"]


@pytest.mark.parametrize("city", ["São Paulo", "Thiruvananthapuram", "दिल्ली", "St. John's", "Gurugram (Haryana)"])
def test_unicode_and_punctuated_cities_allowed(city: str) -> None:
    assert validate_city(city) == city


@pytest.mark.parametrize("city", [None, "", "a", "<script>alert(1)</script>", "123", "x" * 81, "Delhi; DROP TABLE"])
def test_bad_cities_rejected(city: object) -> None:
    with pytest.raises(ValidationError):
        validate_city(city)


@pytest.mark.parametrize(
    ("field", "value"),
    [("commute_mode", "rocket"), ("commute_km", 999), ("commute_km", "far"), ("commute_days", 8),
     ("cooking_fuel", "coal"), ("heating", "fireplace"), ("language", "fr"), ("members", ["pets"]),
     ("members", "children"), ("has_purifier", "yes"), ("outdoor_exercise_minutes", True)],
)
def test_invalid_fields_reported(field: str, value: object) -> None:
    with pytest.raises(ValidationError) as info:
        parse_profile({"city": "Delhi", field: value})
    assert field in info.value.errors


def test_non_object_body_rejected() -> None:
    with pytest.raises(ValidationError):
        parse_profile(["Delhi"])
    with pytest.raises(ValidationError):
        parse_question("hi")


def test_clean_text_strips_control_characters() -> None:
    assert clean_text("a\x00b\nc​d", 50) == "a b c d"
    assert clean_text(42, 10) == ""
    assert clean_text("abcdef", 3) == "abc"


def test_question_rules() -> None:
    assert parse_question({"question": " Is a mask useful? "}) == "Is a mask useful?"
    assert len(parse_question({"question": "q" * 1000})) == 400
    with pytest.raises(ValidationError):
        parse_question({"question": "hi"})
