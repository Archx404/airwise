"""Deterministic recommendation engine with transparent impact estimates.

Every number shown to users is computed here from published rules of thumb,
so the GenAI layer explains and personalises figures rather than inventing
them, and the app still works when the AI service is unavailable.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .air import AirReport
from .validation import Profile

# Approximate lifecycle-free, per-passenger tailpipe/grid CO2 (kg per km), India.
EMISSION_KG_PER_KM: dict[str, float] = {
    "car_petrol": 0.17, "car_diesel": 0.18, "car_cng": 0.13, "car_ev": 0.09,
    "two_wheeler": 0.05, "auto_rickshaw": 0.07, "bus": 0.03, "metro": 0.02,
    "cycle": 0.0, "walk": 0.0, "work_from_home": 0.0,
}
AVERAGE_SPEED_KMH: dict[str, float] = {
    "car_petrol": 22, "car_diesel": 22, "car_cng": 22, "car_ev": 22,
    "two_wheeler": 26, "auto_rickshaw": 18, "bus": 16, "metro": 32,
    "cycle": 12, "walk": 5, "work_from_home": 1,
}
HIGH_EMISSION_MODES = {"car_petrol", "car_diesel", "car_cng", "two_wheeler", "auto_rickshaw"}
OPEN_AIR_MODES = {"two_wheeler", "auto_rickshaw", "cycle", "walk"}

BREATHING_REST_M3_H = 0.5        # adult at rest
BREATHING_LIGHT_M3_H = 1.0       # walking, commuting
BREATHING_VIGOROUS_M3_H = 3.0    # running, sports
INDOOR_RATIO_CLOSED = 0.6        # indoor/outdoor PM2.5, windows shut, no filtration
INDOOR_RATIO_HEPA = 0.25         # with a correctly sized HEPA purifier running
N95_REDUCTION = 0.8              # realistic real-world fit, not the 95% lab figure
PM25_PER_CIGARETTE = 22.0        # Berkeley Earth: 22 µg/m³ for 24 h ≈ 1 cigarette

VULNERABLE_NOTES: dict[str, str] = {
    "children": "Children breathe faster for their size: keep school-age kids' outdoor play to the cleanest window and skip it when AQI is Very Poor or worse.",
    "elderly": "Older adults should avoid early-morning walks, when winter smog is usually trapped near the ground; walk indoors or after noon.",
    "respiratory": "Keep prescribed inhalers within reach and follow your asthma/COPD action plan; contact your doctor if symptoms rise.",
    "heart": "Fine particles stress the heart: avoid exertion outdoors on Poor-or-worse days and seek care for chest pain or breathlessness.",
    "pregnant": "Pregnancy increases sensitivity to PM2.5: prioritise a purifier in the bedroom and a well-fitted N95 when outside.",
    "outdoor_worker": "Working outdoors: wear a well-fitted N95, take breaks indoors, and ask your employer about pollution-day protocols.",
}


@dataclass(frozen=True)
class Tip:
    """A single recommendation with its impact explained."""

    id: str
    title: str
    action: str
    impact: str
    priority: str  # "high" | "medium" | "low"

    def to_dict(self) -> dict[str, str]:
        """Serialise for JSON."""
        return asdict(self)


def inhaled_dose_ug(concentration: float, breathing_m3_h: float, hours: float) -> float:
    """Mass of PM2.5 inhaled: concentration × ventilation rate × time."""
    return max(concentration, 0.0) * breathing_m3_h * max(hours, 0.0)


def weekly_commute_co2_kg(mode: str, km_one_way: float, days: int) -> float:
    """Round-trip weekly CO2 for a commute."""
    return EMISSION_KG_PER_KM.get(mode, 0.0) * km_one_way * 2 * days


def cigarette_equivalent(pm25: float) -> float:
    """Express a full day at this PM2.5 level as equivalent cigarettes."""
    return round(max(pm25, 0.0) / PM25_PER_CIGARETTE, 1)


def _fmt_time(iso: str) -> str:
    return iso[11:16] if len(iso) >= 16 else iso


def _routine(profile: Profile, air: AirReport) -> tuple[list[Tip], float]:
    tips: list[Tip] = []
    avoided = 0.0
    bad = air.naqi > 100
    best = air.best_window

    if profile.outdoor_exercise_minutes > 0 and bad:
        hours = profile.outdoor_exercise_minutes / 60
        outdoor = inhaled_dose_ug(air.pm25, BREATHING_VIGOROUS_M3_H, hours)
        ratio = INDOOR_RATIO_HEPA if profile.has_purifier else INDOOR_RATIO_CLOSED
        saved = outdoor * (1 - ratio)
        avoided += saved
        when = (
            f" If you must go out, the cleanest slot is {_fmt_time(best['start'])}–{_fmt_time(best['end'])} "
            f"(~{best['pm25']:g} µg/m³)."
            if best else ""
        )
        tips.append(Tip(
            "exercise-indoors", "Move your workout indoors",
            f"Swap your {profile.outdoor_exercise_minutes}-minute outdoor workout for an indoor session.{when}",
            f"Hard exercise multiplies breathing ~6×. Indoors you avoid about {saved:,.0f} µg of PM2.5 per session.",
            "high",
        ))

    if best:
        tips.append(Tip(
            "ventilate-window", "Air out the house at the cleanest hour",
            f"Open windows for 10–15 minutes around {_fmt_time(best['start'])}, when PM2.5 is forecast at ~{best['pm25']:g} µg/m³, then close them.",
            "Clears cooking fumes and stale CO₂ while letting in the least smog of the day.",
            "medium",
        ))
    if air.worst_window and bad:
        tips.append(Tip(
            "avoid-peak", "Plan errands around the smog peak",
            f"Avoid outdoor errands around {_fmt_time(air.worst_window['start'])}, when PM2.5 may reach ~{air.worst_window['pm25']:g} µg/m³.",
            "Shifting the same errand to the cleanest slot cuts what you inhale roughly in proportion to the drop in concentration.",
            "medium",
        ))

    if air.naqi > 200 and profile.commute_mode != "work_from_home" and profile.commute_km > 0:
        hours = profile.commute_km * 2 / AVERAGE_SPEED_KMH[profile.commute_mode]
        exposure = 1.0 if profile.commute_mode in OPEN_AIR_MODES else 0.7
        dose = inhaled_dose_ug(air.pm25 * exposure, BREATHING_LIGHT_M3_H, hours)
        saved = dose * N95_REDUCTION
        avoided += saved
        tips.append(Tip(
            "n95-commute", "Wear a well-fitted N95 on your commute",
            "Use an N95/FFP2 that seals around the nose and chin; cloth and surgical masks do little against PM2.5.",
            f"Your ~{hours * 60:.0f} min round trip would inhale ~{dose:,.0f} µg of PM2.5; a good fit blocks about {saved:,.0f} µg of it.",
            "high",
        ))

    for member in profile.members:
        if air.naqi > 100 or member in {"respiratory", "heart"}:
            tips.append(Tip(
                f"care-{member}", f"Extra care: {member.replace('_', ' ')}",
                VULNERABLE_NOTES[member],
                "Sensitive groups feel health effects at lower pollution levels than healthy adults.",
                "high",
            ))
    return tips, avoided


def _indoor(profile: Profile, air: AirReport) -> tuple[list[Tip], float]:
    tips: list[Tip] = []
    avoided = 0.0
    sleep_hours = 8

    if not profile.has_purifier and air.naqi > 100:
        saved = inhaled_dose_ug(air.pm25 * (INDOOR_RATIO_CLOSED - INDOOR_RATIO_HEPA), BREATHING_REST_M3_H, sleep_hours)
        avoided += saved
        tips.append(Tip(
            "hepa-bedroom", "Create one clean room for sleeping",
            "Run a true-HEPA purifier (CADR ≥ 200 m³/h for a ~15 m² bedroom) with the door shut. "
            "Budget option: tape a MERV-13 filter to a box fan.",
            f"Cuts indoor PM2.5 from ~{air.pm25 * INDOOR_RATIO_CLOSED:.0f} to ~{air.pm25 * INDOOR_RATIO_HEPA:.0f} µg/m³, "
            f"avoiding ~{saved:,.0f} µg each night of sleep.",
            "high",
        ))
    elif profile.has_purifier:
        tips.append(Tip(
            "hepa-maintain", "Get the most from your purifier",
            "Run it on high in the room you're using, keep doors and windows shut, and replace the filter on schedule (often every 6–12 months in Indian winters).",
            "A clogged filter can halve clean-air delivery; a sealed room keeps indoor PM2.5 near a quarter of outdoor levels.",
            "medium",
        ))

    if profile.cooking_fuel in {"biomass", "kerosene"}:
        tips.append(Tip(
            "clean-cooking", "Switch to LPG, PNG or induction cooking",
            "Replace wood, dung or kerosene with LPG/PNG or an induction plate; under PM Ujjwala Yojana, eligible households can get LPG connections.",
            "Solid-fuel and kerosene stoves can push kitchen PM2.5 into the hundreds or thousands of µg/m³ and are a leading cause of household air pollution illness (WHO).",
            "high",
        ))
    else:
        tips.append(Tip(
            "kitchen-exhaust", "Vent the kitchen while cooking",
            "Run the chimney or exhaust fan during and 10 minutes after cooking, use lids, and avoid deep-frying on smoggy days.",
            "Even clean-fuel cooking can briefly spike indoor PM2.5 and NO₂ above outdoor levels.",
            "medium",
        ))

    if profile.heating in {"coal_angithi", "wood"}:
        tips.append(Tip(
            "no-indoor-fire", "Never burn coal or wood indoors",
            "Replace the angithi or wood fire with an oil-filled electric heater, and never sleep in a closed room with burning fuel.",
            "Indoor fires release carbon monoxide, which can be fatal in closed rooms, plus heavy PM2.5.",
            "high",
        ))
    elif profile.heating == "gas":
        tips.append(Tip(
            "gas-heater", "Ventilate gas heaters",
            "Keep a window slightly open while a gas heater runs and switch it off before sleeping.",
            "Gas heaters emit NO₂ and carbon monoxide that build up in closed rooms.",
            "medium",
        ))

    tips.append(Tip(
        "cleaning-habits", "Trap dust instead of stirring it",
        "Wet-mop rather than sweep, skip incense and mosquito coils on bad days, and seal window gaps with weather strips.",
        "One mosquito coil can emit as much fine particulate as dozens of cigarettes. Note that houseplants do not measurably clean indoor air.",
        "low",
    ))
    return tips, avoided


def _alternatives(profile: Profile) -> tuple[list[Tip], float]:
    tips: list[Tip] = []
    saved_total = 0.0
    mode, km, days = profile.commute_mode, profile.commute_km, profile.commute_days
    current = weekly_commute_co2_kg(mode, km, days)

    if mode in HIGH_EMISSION_MODES and km > 0 and days > 0:
        alt = "cycle" if km <= 5 else "metro"
        saved = current - weekly_commute_co2_kg(alt, km, days)
        saved_total = max(saved_total, saved)
        label = "cycling or walking" if alt == "cycle" else "metro or bus"
        tips.append(Tip(
            "switch-commute", f"Commute by {label}",
            f"Take {label} for your {km:g} km trip at least on the worst-AQI days.",
            f"Saves about {saved:.1f} kg CO₂ a week (from {current:.1f} kg). Vehicle exhaust is one of the biggest local winter PM2.5 sources in Indian cities.",
            "high",
        ))
        if mode.startswith("car"):
            tips.append(Tip(
                "carpool", "Carpool when you must drive",
                "Share rides with one or more colleagues and switch off the engine at red lights longer than 10 seconds.",
                f"Two people sharing halves each person's emissions, saving ~{current / 2:.1f} kg CO₂ a week for you.",
                "medium",
            ))
    if mode != "work_from_home" and km > 0 and days > 0:
        per_day = weekly_commute_co2_kg(mode, km, 1)
        if per_day > 0:
            tips.append(Tip(
                "wfh-day", "Ask for a work-from-home day on smog alerts",
                "Work from home on days your city's pollution response plan (such as Delhi's GRAP) escalates.",
                f"Each day at home saves ~{per_day:.1f} kg CO₂ and keeps you off the roads at peak smog.",
                "medium",
            ))
    tips.append(Tip(
        "no-burning", "Never burn leaves or waste, and report it",
        "Compost garden waste and report open burning through your city's pollution complaint channel (e.g. the Green Delhi app).",
        "Open burning releases large amounts of PM2.5 right at street level, where people breathe it in.",
        "medium",
    ))
    return tips, saved_total


def build_plan(profile: Profile, air: AirReport) -> dict[str, Any]:
    """Produce the full, explainable action plan for a household."""
    routine, dose_a = _routine(profile, air)
    indoor, dose_b = _indoor(profile, air)
    alternatives, co2 = _alternatives(profile)
    return {
        "headline": f"Air in {profile.city} is {air.category_label} (NAQI {air.naqi}). {air.health_message}",
        "cigarette_equivalent": cigarette_equivalent(air.pm25),
        "sections": [
            {"id": "routine", "title": "Low-emission daily routine", "tips": [t.to_dict() for t in routine]},
            {"id": "indoor", "title": "Indoor air quality hacks", "tips": [t.to_dict() for t in indoor]},
            {"id": "alternatives", "title": "Sustainable alternatives", "tips": [t.to_dict() for t in alternatives]},
        ],
        "totals": {
            "pm25_dose_avoided_ug_per_day": round(dose_a + dose_b),
            "co2_saved_kg_per_week": round(co2, 1),
            "current_commute_co2_kg_per_week": round(weekly_commute_co2_kg(profile.commute_mode, profile.commute_km, profile.commute_days), 1),
        },
        "assumptions": [
            "Breathing: 0.5 m³/h at rest, 1 m³/h commuting, 3 m³/h exercising.",
            "Indoor PM2.5 ≈ 60% of outdoor with windows shut, ≈ 25% with a sized HEPA purifier.",
            "Real-world N95 fit blocks ~80% of particles.",
            "CO₂ factors are approximate per-passenger values for Indian vehicles and grid power.",
            "Cigarette equivalence: 22 µg/m³ of PM2.5 for 24 h ≈ 1 cigarette (Berkeley Earth).",
        ],
    }
