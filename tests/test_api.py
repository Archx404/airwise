"""End-to-end API tests through the Flask test client (network mocked)."""

from __future__ import annotations

import gzip

from app.air import AIR_URL, GEOCODE_URL

from .conftest import FakeFetcher

PLAN_BODY = {
    "city": "Delhi", "commute_mode": "car_petrol", "commute_km": 12, "commute_days": 5,
    "outdoor_exercise_minutes": 30, "members": ["children"], "language": "en",
}


def test_index_served_with_security_headers(client) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert b"<main" in response.data
    csp = response.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"


def test_health_reports_ai_status(client, make_client, gemini_fetcher) -> None:
    assert client.get("/api/health").get_json() == {"status": "ok", "ai_enabled": False, "model": None}
    assert make_client(gemini_fetcher).get("/api/health").get_json()["ai_enabled"] is True


def test_air_endpoint(client) -> None:
    response = client.get("/api/air?city=Delhi")
    data = response.get_json()
    assert response.status_code == 200
    assert data["location"]["name"] == "New Delhi"
    assert data["air"]["category"] == "very_poor"
    assert response.headers["Cache-Control"] == "no-store"


def test_air_endpoint_validates_city(client) -> None:
    response = client.get("/api/air?city=<script>")
    assert response.status_code == 400
    assert "city" in response.get_json()["fields"]


def test_unknown_city_returns_404(make_client, fetcher: FakeFetcher) -> None:
    fetcher.responses[GEOCODE_URL] = {"results": []}
    assert make_client().get("/api/air?city=Atlantis").status_code == 404


def test_upstream_failure_returns_502_without_details(make_client, fetcher: FakeFetcher) -> None:
    from app.http_client import UpstreamError
    fetcher.responses[AIR_URL] = UpstreamError("secret internal detail")
    response = make_client().get("/api/air?city=Delhi")
    assert response.status_code == 502
    assert "secret" not in response.get_data(as_text=True)


def test_plan_rules_only(client) -> None:
    data = client.post("/api/plan", json=PLAN_BODY).get_json()
    assert data["source"] == "rules" and data["ai"] is None
    assert len(data["plan"]["sections"]) == 3
    assert data["plan"]["totals"]["co2_saved_kg_per_week"] > 0


def test_plan_with_gemini(make_client, gemini_fetcher) -> None:
    data = make_client(gemini_fetcher).post("/api/plan", json=PLAN_BODY).get_json()
    assert data["source"] == "gemini+rules"
    assert data["ai"]["top_actions"][0]["title"]


def test_plan_validation_errors(client) -> None:
    response = client.post("/api/plan", json={"city": "Delhi", "commute_mode": "jetpack"})
    assert response.status_code == 400
    assert "commute_mode" in response.get_json()["fields"]
    assert client.post("/api/plan", data="not json", content_type="application/json").status_code == 400


def test_oversized_body_rejected(client) -> None:
    response = client.post("/api/plan", data="x" * 20_000, content_type="application/json")
    assert response.status_code == 413


def test_method_not_allowed_and_not_found_are_json(client) -> None:
    assert client.get("/api/plan").status_code == 405
    response = client.get("/api/nope")
    assert response.status_code == 404 and "error" in response.get_json()
    assert client.get("/missing-page").status_code == 404


def test_ask_fallback_and_gemini(client, make_client, gemini_fetcher) -> None:
    data = client.post("/api/ask", json={"question": "Can my child play outside?", "city": "Delhi"}).get_json()
    assert data["source"] == "rules" and "Very Poor" in data["answer"]
    gemini_fetcher.responses = {"https://generativelanguage.googleapis.com": {
        "candidates": [{"content": {"parts": [{"text": '{"answer": "Keep play indoors today."}'}]}}]}}
    data = make_client(gemini_fetcher).post("/api/ask", json={"question": "Can my child play?", "language": "xx"}).get_json()
    assert data == {"answer": "Keep play indoors today.", "source": "gemini"}


def test_ask_validation(client) -> None:
    assert client.post("/api/ask", json={"question": ""}).status_code == 400


def test_rate_limit(make_client) -> None:
    limited = make_client(rate_limit_per_minute=2)
    assert limited.get("/api/air?city=Delhi").status_code == 200
    assert limited.get("/api/air?city=Delhi").status_code == 200
    response = limited.get("/api/air?city=Delhi")
    assert response.status_code == 429 and int(response.headers["Retry-After"]) >= 1
    assert limited.get("/api/health").status_code == 200  # health exempt


def test_gzip_compression(client) -> None:
    response = client.post("/api/plan", json=PLAN_BODY, headers={"Accept-Encoding": "gzip"})
    assert response.headers["Content-Encoding"] == "gzip"
    assert b"sections" in gzip.decompress(response.data)
    plain = client.get("/api/health", headers={"Accept-Encoding": "gzip"})
    assert "Content-Encoding" not in plain.headers  # too small to bother


def test_static_assets_cached(client) -> None:
    response = client.get("/static/app.js")
    assert response.status_code == 200
    assert "max-age" in response.headers.get("Cache-Control", "")


def test_unexpected_errors_are_generic(make_client, fetcher: FakeFetcher) -> None:
    fetcher.responses[AIR_URL] = RuntimeError("boom")
    response = make_client().get("/api/air?city=Delhi")
    assert response.status_code == 500
    assert "boom" not in response.get_data(as_text=True)
