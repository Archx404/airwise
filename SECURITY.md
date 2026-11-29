# Security Policy

## Threat model & controls

| Threat | Control |
|---|---|
| XSS via user input or AI output | Strict CSP (`script-src 'self'`), all rendering through `textContent`, server-side output schema validation and length caps |
| Prompt injection | User data wrapped in `<household_data>` and declared untrusted in the system instruction; free text length-capped and normalised; output schema enforced |
| Abuse / cost exhaustion | Per-IP sliding-window rate limiting, response caching, request body cap (8 KB), upstream timeouts |
| Secret leakage | `GEMINI_API_KEY` read from environment / Secret Manager only; never logged or returned; `.env` git-ignored |
| SSRF | Upstream hosts are fixed constants; HTTPS enforced; user input only enters URL query parameters via `urlencode` |
| Information disclosure | Generic error messages; exceptions logged server-side only |
| Clickjacking / MIME sniffing | `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `nosniff` |
| Container escape impact | Non-root user in a slim image with minimal dependencies |

## Reporting a vulnerability

Please open a private security advisory on this repository rather than a public issue.
