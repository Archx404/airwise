"""Minimal JSON-over-HTTPS client built on the standard library (no extra deps)."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Mapping

MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # refuse unexpectedly large upstream bodies
USER_AGENT = "AirWise/1.0 (+urban air quality assistant)"


class UpstreamError(RuntimeError):
    """Raised when an upstream service fails or returns invalid data."""


def fetch_json(
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    body: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    timeout: float = 8.0,
) -> Any:
    """GET (or POST when ``body`` is given) ``url`` and decode the JSON reply.

    Only ``https`` URLs are allowed, responses are size-capped, and every
    failure is normalised into :class:`UpstreamError` so callers never leak
    low-level exception details to end users.
    """
    if not url.startswith("https://"):
        raise UpstreamError("Only HTTPS upstreams are allowed")
    if params:
        url = f"{url}?{urllib.parse.urlencode(params, doseq=True)}"

    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(  # noqa: S310  # nosec B310 - scheme validated above
        url,
        data=data,
        method="POST" if data is not None else "GET",
        headers={
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            **({"Content-Type": "application/json"} if data is not None else {}),
            **(dict(headers) if headers else {}),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310  # nosec B310
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise UpstreamError(f"Upstream returned HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpstreamError("Upstream unreachable") from exc

    if len(raw) > MAX_RESPONSE_BYTES:
        raise UpstreamError("Upstream response too large")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpstreamError("Upstream returned invalid JSON") from exc
