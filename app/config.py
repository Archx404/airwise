"""Application settings loaded from environment variables (12-factor style)."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _int_env(name: str, default: int, minimum: int = 0) -> int:
    """Read a non-negative integer from the environment, falling back safely."""
    raw = os.environ.get(name, "")
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= minimum else default


def _float_env(name: str, default: float) -> float:
    """Read a positive float from the environment, falling back safely."""
    raw = os.environ.get(name, "")
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


@dataclass(frozen=True)
class Settings:
    """Immutable runtime configuration. Secrets never leave the server."""

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout: float = 20.0
    http_timeout: float = 8.0
    cache_ttl_seconds: int = 600
    cache_max_entries: int = 512
    rate_limit_per_minute: int = 30
    max_request_bytes: int = 8 * 1024

    @property
    def ai_enabled(self) -> bool:
        """True when a Gemini API key is configured."""
        return bool(self.gemini_api_key)

    @classmethod
    def from_env(cls) -> "Settings":
        """Build settings from environment variables."""
        return cls(
            gemini_api_key=os.environ.get("GEMINI_API_KEY", "").strip(),
            gemini_model=os.environ.get("GEMINI_MODEL", cls.gemini_model).strip()
            or cls.gemini_model,
            gemini_timeout=_float_env("GEMINI_TIMEOUT", cls.gemini_timeout),
            http_timeout=_float_env("HTTP_TIMEOUT", cls.http_timeout),
            cache_ttl_seconds=_int_env("CACHE_TTL_SECONDS", cls.cache_ttl_seconds, 1),
            cache_max_entries=_int_env("CACHE_MAX_ENTRIES", cls.cache_max_entries, 1),
            rate_limit_per_minute=_int_env(
                "RATE_LIMIT_PER_MINUTE", cls.rate_limit_per_minute, 1
            ),
        )
