# 🌫️ AirWise: Urban Air Quality Assistant

**A GenAI assistant that helps families and communities get through severe winter smog.** Enter your city and lifestyle. AirWise combines **live air-quality data** with **Google Gemini** to build a personalised plan: a low-emission daily routine, indoor air quality hacks and sustainable alternatives. **Every recommendation explains its direct impact**, in micrograms of PM2.5 you avoid inhaling or kilograms of CO₂ you avoid emitting.

> Built for **[Challenge 6] Urban Air Quality Assistant**.

---

## ✨ How it meets the problem statement

| Requirement | What AirWise does |
|---|---|
| Navigate severe winter smog | Live PM2.5, PM10, NO₂, O₃ and CO, the **India NAQI** (CPCB breakpoints) and US AQI, plus a 24-hour forecast that finds the **cleanest daytime window** and the **smog peak** |
| Low-emission daily routines | Move workouts indoors or into the clean window, air out the house at the best hour, plan errands around the peak, wear an N95 on bad days, take a WFH day on smog-alert (GRAP) days |
| Indoor air quality hacks | Make a HEPA "clean room" for sleep (with a DIY box-fan + MERV-13 option), kitchen ventilation, never burn coal or wood indoors (CO risk), wet-mopping, no incense or mosquito coils, honest myth-busting about houseplants |
| Sustainable alternatives | Switch commute to metro, bus or cycle, carpool, avoid idling, LPG/PNG/induction instead of biomass (with a PM Ujjwala pointer), report open burning |
| Tailored to location and lifestyle | City geocoding, household members (children, elderly, asthma/COPD, heart, pregnancy, outdoor workers), commute mode and distance, cooking fuel, heating, purifier ownership, exercise habits, **English or Hindi** |
| Clearly explain the impact | Deterministic impact engine: inhaled dose = concentration × breathing rate × time; weekly commute CO₂ from per-km factors; "today's air ≈ N cigarettes" (Berkeley Earth). Gemini explains these numbers and never invents them |

## 🤖 GenAI usage (Google Gemini)

| Where | How |
|---|---|
| `POST /api/plan` → `app/gemini.py::personalize` | Gemini 2.5 Flash gets the household profile, live air data and the computed impact figures. It returns a **structured JSON** briefing (`responseSchema`) of the 3–5 highest-impact actions for *this* family, each with "why" and "impact", in English or Hindi |
| `POST /api/ask` → `app/gemini.py::answer` | A grounded follow-up Q&A ("Can my baby go to the park this evening?") using the current AQI and the cleanest window as context |

**Guardrails:** a system instruction marks user data as untrusted (prompt-injection defence) and allows only the provided numbers. The JSON schema is enforced, then the output is re-validated and length-capped server-side. It is rendered with `textContent` only. Responses are cached (SHA-256 keyed), and the app **falls back to the rules engine** if Gemini is unavailable.

## 🏗️ Architecture

```
Browser (vanilla JS, no CDN)  ──►  Flask API (Cloud Run)
                                    ├─ validation.py   allow-list input validation
                                    ├─ air.py          Open-Meteo geocoding + air quality, NAQI, forecast windows
                                    ├─ advisor.py      rules engine + impact maths (works offline from AI)
                                    ├─ gemini.py       Gemini REST, structured output, fallbacks
                                    ├─ cache.py        thread-safe TTL/LRU cache
                                    └─ security.py     CSP & headers, rate limiting, gzip
```

## 🔐 Security

- Strict **Content-Security-Policy** (`script-src 'self'`, no inline JS/CSS, `frame-ancestors 'none'`), HSTS, nosniff, `X-Frame-Options`, Referrer-Policy, Permissions-Policy, COOP/CORP
- **Allow-list validation** of every field, unicode normalisation, control-character stripping, an 8 KB request size cap
- **Per-IP sliding-window rate limiting** (memory-bounded) with `Retry-After`
- API key kept **server-side only** (env var or Secret Manager), never sent to the browser
- HTTPS-only upstreams, timeouts, a 2 MB response cap, generic error messages (no stack traces or upstream details leaked)
- No `innerHTML` and no `eval`; prompt-injection hardening; non-root Docker user
- CI runs `bandit` and `pip-audit`. See [SECURITY.md](SECURITY.md)

## ⚡ Efficiency

- Only **two runtime dependencies** (Flask, gunicorn). The HTTP client is the standard library
- TTL/LRU caching of geocoding, air data and Gemini replies avoids repeated upstream calls and AI tokens
- Gzip compression and cache headers on static assets; no front-end framework or CDN (the page is under 10 KB gzipped)
- Gemini is asked for compact structured JSON, with output caps

## ♿ Accessibility (WCAG 2.2 AA)

- Semantic landmarks, a single `h1`, a skip link, labelled controls, `fieldset`/`legend`
- `aria-live` status, `role="alert"` errors, inline field errors with `aria-invalid`; focus moves to results
- The AQI category is always shown **as text as well as colour**. All badge colours pass a 4.5:1 contrast test, which runs automatically in the suite
- 44 px touch targets, visible `:focus-visible`, dark mode, `prefers-reduced-motion`, `forced-colors`, print styles
- **Hindi** output with a correct `lang` attribute, and **read-aloud** (Web Speech API) for low-literacy or low-vision users
- A data table alternative to the forecast bars

## 🧪 Testing

105 tests (pytest) cover NAQI breakpoints, forecast windows, impact maths, validation (including XSS and injection strings), Gemini request shape, malformed and failed AI responses, every API route, rate limiting, gzip, security headers, error hygiene, and static accessibility and contrast checks. All network calls are mocked.

```bash
pip install -r requirements-dev.txt
pytest --cov          # tests + coverage
mypy                  # strict type checking
ruff check .          # lint
```

## 🚀 Run locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export GEMINI_API_KEY=your-key      # optional: without it, the rules engine still works
python main.py                      # http://127.0.0.1:8080
```

## ☁️ Deploy to Google Cloud Run

```bash
gcloud run deploy airwise --source . --region asia-south1 --allow-unauthenticated \
  --set-env-vars GEMINI_MODEL=gemini-2.5-flash \
  --set-secrets GEMINI_API_KEY=gemini-api-key:latest
```

## 📡 API

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | Liveness and whether AI is enabled |
| GET | `/api/air?city=Delhi` | Location and current air report |
| POST | `/api/plan` | Profile → air report, rules plan, Gemini briefing |
| POST | `/api/ask` | `{question, city?, language?}` → grounded answer |

## 📚 Data & references

Air quality comes from [Open-Meteo Air Quality API](https://open-meteo.com/en/docs/air-quality-api) (Copernicus CAMS). NAQI uses CPCB breakpoints. Impact assumptions are listed in the app under "How we calculate impact".

*General guidance only, not medical advice.*

## License

MIT
