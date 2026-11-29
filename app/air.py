"""Location lookup and live air-quality data from Open-Meteo (free, keyless).

Also implements India's National Air Quality Index (NAQI, CPCB) so families
see the scale their local news and government advisories use.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Sequence

from .cache import TTLCache
from .http_client import UpstreamError, fetch_json

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

# CPCB NAQI breakpoints: (conc_low, conc_high, index_low, index_high), µg/m³.
PM25_BREAKPOINTS: tuple[tuple[float, float, int, int], ...] = (
    (0, 30, 0, 50),
    (30, 60, 50, 100),
    (60, 90, 100, 200),
    (90, 120, 200, 300),
    (120, 250, 300, 400),
    (250, 500, 400, 500),
)
PM10_BREAKPOINTS: tuple[tuple[float, float, int, int], ...] = (
    (0, 50, 0, 50),
    (50, 100, 50, 100),
    (100, 250, 100, 200),
    (250, 350, 200, 300),
    (350, 430, 300, 400),
    (430, 600, 400, 500),
)
# (upper index bound, category key, label, health message)
CATEGORIES: tuple[tuple[int, str, str, str], ...] = (
    (50, "good", "Good", "Minimal impact. A great day to be outdoors."),
    (100, "satisfactory", "Satisfactory", "Minor discomfort for very sensitive people."),
    (200, "moderate", "Moderate", "Breathing discomfort for people with asthma, heart disease, children and older adults."),
    (300, "poor", "Poor", "Breathing discomfort for most people on prolonged exposure."),
    (400, "very_poor", "Very Poor", "Respiratory illness likely on prolonged exposure. Limit time outdoors."),
    (500, "severe", "Severe", "Affects healthy people and seriously impacts those with existing conditions. Stay indoors."),
)

FetchJson = Callable[..., Any]


@dataclass(frozen=True)
class Location:
    """A resolved place."""

    name: str
    country: str
    region: str
    latitude: float
    longitude: float
    timezone: str


@dataclass(frozen=True)
class AirReport:
    """Current air quality plus a short forecast-derived insight."""

    pm25: float
    pm10: float
    no2: float | None
    ozone: float | None
    carbon_monoxide: float | None
    us_aqi: int | None
    naqi: int
    category: str
    category_label: str
    health_message: str
    dominant_pollutant: str
    observed_at: str
    best_window: dict[str, Any] | None = None
    worst_window: dict[str, Any] | None = None
    forecast: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialise for JSON responses."""
        return asdict(self)


def sub_index(concentration: float, breakpoints: Sequence[tuple[float, float, int, int]]) -> int:
    """Linear-interpolate a pollutant concentration into an index value (0-500)."""
    if concentration <= 0:
        return 0
    for c_lo, c_hi, i_lo, i_hi in breakpoints:
        if concentration <= c_hi:
            return round(i_lo + (i_hi - i_lo) * (concentration - c_lo) / (c_hi - c_lo))
    return 500


def categorise(index: int) -> tuple[str, str, str]:
    """Return (key, label, health message) for an NAQI value."""
    for upper, key, label, message in CATEGORIES:
        if index <= upper:
            return key, label, message
    _, key, label, message = CATEGORIES[-1]
    return key, label, message


def naqi(pm25: float, pm10: float) -> tuple[int, str]:
    """Return the NAQI value and the dominant pollutant."""
    pm25_index = sub_index(pm25, PM25_BREAKPOINTS)
    pm10_index = sub_index(pm10, PM10_BREAKPOINTS)
    if pm25_index >= pm10_index:
        return pm25_index, "PM2.5"
    return pm10_index, "PM10"


def _window(
    times: Sequence[str],
    values: Sequence[float | None],
    start_after: str,
    hours: int = 2,
    horizon: int = 24,
    pick: Callable[[float, float], bool] = lambda a, b: a < b,
    daytime_only: bool = True,
) -> dict[str, Any] | None:
    """Find the ``hours``-long window with the best (by ``pick``) mean PM2.5."""
    points = [
        (t, float(v))
        for t, v in zip(times, values, strict=False)
        if v is not None and t >= start_after
    ][:horizon]
    best: dict[str, Any] | None = None
    for i in range(len(points) - hours + 1):
        chunk = points[i : i + hours]
        hour = int(chunk[0][0][11:13]) if len(chunk[0][0]) >= 13 else 12
        if daytime_only and not 6 <= hour <= 20:
            continue
        mean = sum(v for _, v in chunk) / hours
        if best is None or pick(mean, best["pm25"]):
            best = {"start": chunk[0][0], "end": chunk[-1][0], "pm25": round(mean, 1)}
    return best


def best_and_worst_windows(
    times: Sequence[str], values: Sequence[float | None], now: str
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Cleanest daytime 2-hour slot and dirtiest slot in the next 24 hours."""
    now_hour = now[:13]
    best = _window(times, values, now_hour)
    worst = _window(times, values, now_hour, pick=lambda a, b: a > b, daytime_only=False)
    return best, worst


class AirQualityService:
    """Resolve cities and fetch air quality, with caching of upstream calls."""

    def __init__(
        self,
        cache: TTLCache[Any],
        timeout: float = 8.0,
        fetcher: FetchJson = fetch_json,
    ) -> None:
        self._cache = cache
        self._timeout = timeout
        self._fetch = fetcher

    def geocode(self, city: str) -> Location | None:
        """Resolve a city name to coordinates (cached)."""
        key = ("geo", city.casefold())

        def compute() -> Location | None:
            data = self._fetch(
                GEOCODE_URL,
                params={"name": city, "count": 1, "language": "en", "format": "json"},
                timeout=self._timeout,
            )
            results = data.get("results") if isinstance(data, dict) else None
            if not results:
                return None
            top = results[0]
            try:
                return Location(
                    name=str(top["name"]),
                    country=str(top.get("country", "")),
                    region=str(top.get("admin1", "")),
                    latitude=float(top["latitude"]),
                    longitude=float(top["longitude"]),
                    timezone=str(top.get("timezone", "auto")),
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise UpstreamError("Malformed geocoding response") from exc

        cached = self._cache.get(key)
        if cached is not None:
            return cached  # type: ignore[no-any-return]
        location = compute()
        if location is not None:
            self._cache.set(key, location)
        return location

    def report(self, location: Location) -> AirReport:
        """Fetch current conditions and a 24-hour PM2.5 outlook (cached)."""
        key = ("air", round(location.latitude, 2), round(location.longitude, 2))
        return self._cache.get_or_compute(key, lambda: self._fetch_report(location))  # type: ignore[no-any-return]

    def _fetch_report(self, location: Location) -> AirReport:
        data = self._fetch(
            AIR_URL,
            params={
                "latitude": location.latitude,
                "longitude": location.longitude,
                "current": "pm2_5,pm10,nitrogen_dioxide,ozone,carbon_monoxide,us_aqi",
                "hourly": "pm2_5",
                "forecast_days": 2,
                "timezone": "auto",
            },
            timeout=self._timeout,
        )
        try:
            current = data["current"]
            pm25 = float(current["pm2_5"])
            pm10 = float(current["pm10"])
            observed_at = str(current["time"])
            hourly = data.get("hourly", {})
            times: list[str] = [str(t) for t in hourly.get("time", [])]
            values: list[float | None] = list(hourly.get("pm2_5", []))
        except (KeyError, TypeError, ValueError) as exc:
            raise UpstreamError("Malformed air quality response") from exc

        index, dominant = naqi(pm25, pm10)
        key, label, message = categorise(index)
        best, worst = best_and_worst_windows(times, values, observed_at)
        forecast = [
            {"time": t, "pm25": round(float(v), 1)}
            for t, v in zip(times, values, strict=False)
            if v is not None and t[:13] >= observed_at[:13]
        ][:24]

        def opt(name: str) -> float | None:
            value = current.get(name)
            return round(float(value), 1) if isinstance(value, (int, float)) else None

        us = current.get("us_aqi")
        return AirReport(
            pm25=round(pm25, 1),
            pm10=round(pm10, 1),
            no2=opt("nitrogen_dioxide"),
            ozone=opt("ozone"),
            carbon_monoxide=opt("carbon_monoxide"),
            us_aqi=int(us) if isinstance(us, (int, float)) else None,
            naqi=index,
            category=key,
            category_label=label,
            health_message=message,
            dominant_pollutant=dominant,
            observed_at=observed_at,
            best_window=best,
            worst_window=worst,
            forecast=forecast,
        )
