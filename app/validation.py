"""Strict allow-list validation of every user-supplied field."""

from __future__ import annotations

import unicodedata
from dataclasses import asdict, dataclass
from typing import Any, Mapping

COMMUTE_MODES = (
    "car_petrol", "car_diesel", "car_cng", "car_ev", "two_wheeler",
    "auto_rickshaw", "bus", "metro", "cycle", "walk", "work_from_home",
)
COOKING_FUELS = ("lpg", "png", "induction", "biomass", "kerosene")
HEATING = ("none", "electric", "gas", "coal_angithi", "wood")
LANGUAGES = ("en", "hi")
MEMBERS = ("children", "elderly", "respiratory", "heart", "pregnant", "outdoor_worker")

# Letters and combining marks in any script (e.g. Devanagari), spaces and a few
# punctuation marks that appear in real place names. Nothing else is accepted.
CITY_PUNCTUATION = frozenset(" .,'()-")
CITY_MIN, CITY_MAX = 2, 80
MAX_QUESTION_CHARS = 400


class ValidationError(ValueError):
    """Raised with a mapping of field name -> human readable problem."""

    def __init__(self, errors: Mapping[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = dict(errors)


@dataclass(frozen=True)
class Profile:
    """A household's location and lifestyle, used to tailor advice."""

    city: str
    commute_mode: str = "metro"
    commute_km: float = 10.0
    commute_days: int = 5
    cooking_fuel: str = "lpg"
    heating: str = "none"
    outdoor_exercise_minutes: int = 0
    has_purifier: bool = False
    members: tuple[str, ...] = ()
    language: str = "en"

    def to_dict(self) -> dict[str, Any]:
        """Serialise for prompts and responses."""
        data = asdict(self)
        data["members"] = list(self.members)
        return data


def clean_text(value: Any, max_len: int) -> str:
    """Normalise unicode, drop control characters and collapse whitespace."""
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value)
    text = "".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in text)
    return " ".join(text.split())[:max_len]


def validate_city(value: Any) -> str:
    """Return a safe city name or raise :class:`ValidationError`."""
    city = clean_text(value, CITY_MAX + 1)
    allowed = all(
        ch in CITY_PUNCTUATION or unicodedata.category(ch)[0] in ("L", "M")
        for ch in city
    )
    if not allowed or not CITY_MIN <= len(city) <= CITY_MAX or not any(ch.isalpha() for ch in city):
        raise ValidationError({"city": "Enter a valid city name (2-80 letters)."})
    return city


def _choice(data: Mapping[str, Any], name: str, allowed: tuple[str, ...], default: str, errors: dict[str, str]) -> str:
    value = data.get(name, default)
    if value not in allowed:
        errors[name] = f"Must be one of: {', '.join(allowed)}."
        return default
    return str(value)


def _number(
    data: Mapping[str, Any], name: str, default: float, low: float, high: float, errors: dict[str, str]
) -> float:
    value = data.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        try:
            value = float(str(value))
        except ValueError:
            errors[name] = "Must be a number."
            return default
    if not low <= float(value) <= high:
        errors[name] = f"Must be between {low:g} and {high:g}."
        return default
    return float(value)


def parse_profile(data: Any) -> Profile:
    """Validate a JSON payload into a :class:`Profile`."""
    if not isinstance(data, Mapping):
        raise ValidationError({"body": "Expected a JSON object."})
    errors: dict[str, str] = {}
    try:
        city = validate_city(data.get("city"))
    except ValidationError as exc:
        errors.update(exc.errors)
        city = ""

    members_raw = data.get("members", [])
    if not isinstance(members_raw, list) or any(m not in MEMBERS for m in members_raw):
        errors["members"] = f"Must be a list drawn from: {', '.join(MEMBERS)}."
        members: tuple[str, ...] = ()
    else:
        members = tuple(sorted(set(members_raw)))

    purifier = data.get("has_purifier", False)
    if not isinstance(purifier, bool):
        errors["has_purifier"] = "Must be true or false."
        purifier = False

    profile = Profile(
        city=city,
        commute_mode=_choice(data, "commute_mode", COMMUTE_MODES, "metro", errors),
        commute_km=round(_number(data, "commute_km", 10, 0, 200, errors), 1),
        commute_days=int(_number(data, "commute_days", 5, 0, 7, errors)),
        cooking_fuel=_choice(data, "cooking_fuel", COOKING_FUELS, "lpg", errors),
        heating=_choice(data, "heating", HEATING, "none", errors),
        outdoor_exercise_minutes=int(_number(data, "outdoor_exercise_minutes", 0, 0, 300, errors)),
        has_purifier=purifier,
        members=members,
        language=_choice(data, "language", LANGUAGES, "en", errors),
    )
    if errors:
        raise ValidationError(errors)
    return profile


def parse_question(data: Any) -> str:
    """Validate a free-text follow-up question."""
    if not isinstance(data, Mapping):
        raise ValidationError({"body": "Expected a JSON object."})
    question = clean_text(data.get("question"), MAX_QUESTION_CHARS)
    if len(question) < 3:
        raise ValidationError({"question": "Ask a question of at least 3 characters."})
    return question
