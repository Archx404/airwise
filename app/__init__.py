"""AirWise: a GenAI assistant that helps families navigate winter smog."""

from __future__ import annotations

import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any

from flask import Flask, Response, jsonify, request, send_from_directory
from flask.typing import ResponseReturnValue
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from .advisor import build_plan
from .air import AirQualityService, Location
from .cache import TTLCache
from .config import Settings
from .gemini import GeminiClient
from .http_client import UpstreamError
from .security import RateLimiter, apply_security_headers, compress_response
from .validation import ValidationError, parse_profile, parse_question, validate_city

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
LOGGER = logging.getLogger("airwise")


class CityNotFound(Exception):
    """Raised when geocoding returns no match."""


def _error(message: str, status: int, **extra: Any) -> tuple[Response, int]:
    return jsonify({"error": message, **extra}), status


def create_app(
    settings: Settings | None = None,
    air_service: AirQualityService | None = None,
    gemini: GeminiClient | None = None,
) -> Flask:
    """Application factory; dependencies are injectable for testing."""
    settings = settings or Settings.from_env()
    app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="/static")
    app.config.update(
        MAX_CONTENT_LENGTH=settings.max_request_bytes,
        JSON_SORT_KEYS=False,
        SEND_FILE_MAX_AGE_DEFAULT=3600,
    )
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)  # type: ignore[method-assign]

    cache: TTLCache[Any] = TTLCache(settings.cache_ttl_seconds, settings.cache_max_entries)
    air = air_service or AirQualityService(cache, timeout=settings.http_timeout)
    ai = gemini or GeminiClient(
        settings.gemini_api_key, settings.gemini_model, cache, timeout=settings.gemini_timeout
    )
    limiter = RateLimiter(settings.rate_limit_per_minute)

    @app.before_request
    def rate_limit() -> tuple[Response, int] | None:
        if not request.path.startswith("/api/") or request.path == "/api/health":
            return None
        allowed, retry_after = limiter.allow(request.remote_addr or "unknown")
        if allowed:
            return None
        response, status = _error("Too many requests. Please wait a moment.", 429)
        response.headers["Retry-After"] = str(retry_after)
        return response, status

    app.after_request(apply_security_headers)
    app.after_request(compress_response)

    @app.errorhandler(ValidationError)
    def handle_validation(exc: ValidationError) -> tuple[Response, int]:
        return _error("Please check your inputs.", 400, fields=exc.errors)

    @app.errorhandler(UpstreamError)
    def handle_upstream(exc: UpstreamError) -> tuple[Response, int]:
        LOGGER.warning("Upstream failure: %s", exc)
        return _error("Air quality data is temporarily unavailable. Please try again.", 502)

    @app.errorhandler(HTTPException)
    def handle_http(exc: HTTPException) -> ResponseReturnValue:
        if not request.path.startswith("/api/"):
            return exc.get_response()
        return _error(exc.description or exc.name, exc.code or 500)

    @app.errorhandler(Exception)
    def handle_unexpected(exc: Exception) -> tuple[Response, int]:
        LOGGER.exception("Unhandled error")
        return _error("Something went wrong. Please try again.", 500)

    def resolve(city: str) -> Location:
        location = air.geocode(city)
        if location is None:
            raise CityNotFound(city)
        return location

    @app.errorhandler(CityNotFound)
    def handle_missing_city(exc: CityNotFound) -> tuple[Response, int]:
        return _error("We couldn't find that city. Try a nearby larger city.", 404)

    @app.get("/")
    def index() -> Response:
        return send_from_directory(STATIC_DIR, "index.html", max_age=300)

    @app.get("/api/health")
    def health() -> Response:
        return jsonify({"status": "ok", "ai_enabled": ai.enabled, "model": ai.model if ai.enabled else None})

    @app.get("/api/air")
    def air_now() -> Response:
        location = resolve(validate_city(request.args.get("city")))
        report = air.report(location)
        return jsonify({"location": asdict(location), "air": report.to_dict()})

    @app.post("/api/plan")
    def plan() -> Response:
        profile = parse_profile(request.get_json(silent=True))
        location = resolve(profile.city)
        report = air.report(location)
        rules_plan = build_plan(profile, report)
        air_summary = {k: v for k, v in report.to_dict().items() if k != "forecast"}
        ai_brief = ai.personalize(
            {"household": profile.to_dict(), "air": air_summary, "plan": rules_plan},
            profile.language,
        )
        return jsonify({
            "location": asdict(location),
            "air": report.to_dict(),
            "plan": rules_plan,
            "ai": ai_brief,
            "source": "gemini+rules" if ai_brief else "rules",
        })

    @app.post("/api/ask")
    def ask() -> Response:
        payload = request.get_json(silent=True)
        question = parse_question(payload)
        language = payload.get("language") if isinstance(payload, dict) else "en"
        language = language if language in ("en", "hi") else "en"
        context: dict[str, Any] = {}
        if isinstance(payload, dict) and payload.get("city"):
            report = air.report(resolve(validate_city(payload["city"])))
            context = {
                "naqi": report.naqi, "category": report.category_label,
                "pm25": report.pm25, "best_window": report.best_window,
            }
        answer = ai.answer(question, context, language)
        if answer:
            return jsonify({"answer": answer, "source": "gemini"})
        fallback = (
            "The AI assistant is unavailable right now. "
            + (f"Current air is {context['category']} (NAQI {context['naqi']}). " if context else "")
            + "Follow the high-priority steps in your plan: limit outdoor exertion, use an N95 outside and a HEPA purifier indoors."
        )
        return jsonify({"answer": fallback, "source": "rules"})

    return app
