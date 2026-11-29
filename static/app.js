/* AirWise front-end. All server/AI text is rendered with textContent only (no HTML-string sinks) for XSS safety. */
(() => {
  "use strict";

  const STORAGE_KEY = "airwise:profile";
  const $ = (id) => document.getElementById(id);
  const form = $("plan-form");
  const statusEl = $("status");
  const errorEl = $("error");
  const results = $("results");
  let lastCity = "";
  let lastLanguage = "en";

  /** Create an element with optional text and attributes. */
  function el(tag, text, attrs = {}) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = String(text);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    return node;
  }

  const fmt = (n, digits = 0) =>
    Number(n).toLocaleString("en-IN", { maximumFractionDigits: digits });
  const hhmm = (iso) => (typeof iso === "string" && iso.length >= 16 ? iso.slice(11, 16) : "");

  function setStatus(message) { statusEl.textContent = message; }

  function showError(message) {
    errorEl.textContent = message;
    errorEl.hidden = !message;
  }

  function readProfile() {
    const data = new FormData(form);
    return {
      city: String(data.get("city") || "").trim(),
      members: data.getAll("members").map(String),
      commute_mode: data.get("commute_mode"),
      commute_km: Number(data.get("commute_km") || 0),
      commute_days: Number(data.get("commute_days") || 0),
      outdoor_exercise_minutes: Number(data.get("outdoor_exercise_minutes") || 0),
      cooking_fuel: data.get("cooking_fuel"),
      heating: data.get("heating"),
      language: data.get("language"),
      has_purifier: $("has_purifier").checked,
    };
  }

  function restoreProfile() {
    let saved;
    try { saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null"); } catch { saved = null; }
    if (!saved || typeof saved !== "object") return;
    for (const [key, value] of Object.entries(saved)) {
      if (key === "members" && Array.isArray(value)) {
        form.querySelectorAll('input[name="members"]').forEach((box) => { box.checked = value.includes(box.value); });
      } else if (key === "has_purifier") {
        $("has_purifier").checked = Boolean(value);
      } else if (form.elements[key] && typeof value !== "object") {
        form.elements[key].value = String(value);
      }
    }
  }

  function saveProfile(profile) {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(profile)); } catch { /* storage unavailable */ }
  }

  function setFieldError(field, message) {
    const input = $(field);
    const msg = $(`${field}-error`);
    if (!input) return;
    input.setAttribute("aria-invalid", message ? "true" : "false");
    if (msg) { msg.textContent = message || ""; msg.hidden = !message; }
  }

  async function postJSON(url, body) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 45000);
    try {
      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: controller.signal,
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        const error = new Error(data.error || "Request failed.");
        error.fields = data.fields || {};
        throw error;
      }
      return data;
    } finally {
      clearTimeout(timer);
    }
  }

  function renderAir(location, air) {
    const badge = $("aqi-badge");
    badge.dataset.category = air.category;
    badge.setAttribute("aria-label", `India AQI ${air.naqi}, ${air.category_label}`);
    $("aqi-value").textContent = air.naqi;
    $("aqi-label").textContent = air.category_label;
    const place = [location.name, location.region, location.country].filter(Boolean).join(", ");
    $("aqi-headline").textContent = `${place}: ${air.health_message}`;

    const stats = $("aqi-stats");
    stats.replaceChildren();
    const rows = [
      ["PM2.5", air.pm25, "µg/m³"], ["PM10", air.pm10, "µg/m³"], ["NO₂", air.no2, "µg/m³"],
      ["US AQI", air.us_aqi, ""], ["Main pollutant", air.dominant_pollutant, ""],
    ];
    for (const [label, value, unit] of rows) {
      if (value === null || value === undefined) continue;
      const wrap = el("div");
      wrap.append(el("dt", label), el("dd", `${value}${unit ? " " + unit : ""}`));
      stats.append(wrap);
    }

    const parts = [];
    if (air.best_window) parts.push(`Cleanest daytime window: ${hhmm(air.best_window.start)}–${hhmm(air.best_window.end)} (~${air.best_window.pm25} µg/m³).`);
    if (air.worst_window) parts.push(`Worst: around ${hhmm(air.worst_window.start)} (~${air.worst_window.pm25} µg/m³).`);
    $("aqi-windows").textContent = parts.join(" ");

    const body = $("forecast-body");
    body.replaceChildren();
    const max = Math.max(1, ...air.forecast.map((p) => p.pm25));
    for (const point of air.forecast) {
      const tr = el("tr");
      const bar = el("span", null, { class: "bar", "aria-hidden": "true" });
      bar.style.width = `${Math.round((point.pm25 / max) * 100)}%`;
      const barCell = el("td");
      barCell.append(bar);
      tr.append(el("td", hhmm(point.time)), el("td", point.pm25), barCell);
      body.append(tr);
    }
  }

  function renderImpact(plan) {
    const grid = $("impact-grid");
    grid.replaceChildren();
    const items = [
      [`${fmt(plan.cigarette_equivalent, 1)}`, "cigarettes' worth of PM2.5 from breathing today's outdoor air for 24 hours"],
      [`${fmt(plan.totals.pm25_dose_avoided_ug_per_day)} µg`, "of PM2.5 you can avoid inhaling each day"],
      [`${fmt(plan.totals.co2_saved_kg_per_week, 1)} kg`, "CO₂ you can cut each week by changing how you commute"],
    ];
    for (const [num, text] of items) {
      const li = el("li");
      li.append(el("span", num, { class: "impact-num" }), el("span", text));
      grid.append(li);
    }
  }

  function renderAI(ai, language) {
    const card = $("ai-card");
    const body = $("ai-body");
    body.replaceChildren();
    if (!ai) { card.hidden = true; return; }
    body.setAttribute("lang", language);
    body.append(el("p", ai.summary, { class: "lead" }));
    const list = el("ol", null, { class: "tips" });
    for (const action of ai.top_actions) {
      const li = el("li", null, { class: "tip", "data-priority": "high" });
      li.append(el("h4", action.title), el("p", action.why), el("p", `Impact: ${action.impact}`, { class: "impact" }));
      list.append(li);
    }
    body.append(list);
    if (ai.encouragement) body.append(el("p", ai.encouragement));
    card.hidden = false;
  }

  function renderSections(plan) {
    const container = $("sections");
    container.replaceChildren();
    for (const section of plan.sections) {
      if (!section.tips.length) continue;
      const card = el("article", null, { class: "card", "aria-labelledby": `sec-${section.id}` });
      card.append(el("h3", section.title, { id: `sec-${section.id}` }));
      const list = el("ul", null, { class: "tips" });
      for (const tip of section.tips) {
        const li = el("li", null, { class: "tip", "data-priority": tip.priority });
        li.append(
          el("span", `${tip.priority} priority`, { class: "priority" }),
          el("h4", tip.title),
          el("p", tip.action),
          el("p", `Why it matters: ${tip.impact}`, { class: "impact" }),
        );
        list.append(li);
      }
      card.append(list);
      container.append(card);
    }
    const assumptions = $("assumptions");
    assumptions.replaceChildren(...plan.assumptions.map((a) => el("li", a)));
  }

  async function onSubmit(event) {
    event.preventDefault();
    showError("");
    setFieldError("city", "");
    const profile = readProfile();
    if (profile.city.length < 2) {
      setFieldError("city", "Please enter your city.");
      $("city").focus();
      return;
    }
    const button = $("submit-btn");
    button.disabled = true;
    results.setAttribute("aria-busy", "true");
    setStatus("Fetching live air quality and building your plan…");
    try {
      const data = await postJSON("/api/plan", profile);
      saveProfile(profile);
      lastCity = profile.city;
      lastLanguage = profile.language;
      renderAir(data.location, data.air);
      renderImpact(data.plan);
      renderAI(data.ai, profile.language);
      renderSections(data.plan);
      results.hidden = false;
      setStatus(data.ai ? "Plan ready, personalised by Gemini." : "Plan ready.");
      $("results-title").focus();
    } catch (err) {
      const fields = (err && err.fields) || {};
      if (fields.city) { setFieldError("city", fields.city); $("city").focus(); }
      showError(err.name === "AbortError" ? "The request timed out. Please try again." : err.message);
      setStatus("");
    } finally {
      button.disabled = false;
      results.removeAttribute("aria-busy");
    }
  }

  async function onAsk(event) {
    event.preventDefault();
    const input = $("question");
    const answer = $("answer");
    const question = input.value.trim();
    if (question.length < 3) { input.focus(); return; }
    answer.textContent = "Thinking…";
    try {
      const data = await postJSON("/api/ask", { question, city: lastCity, language: lastLanguage });
      answer.setAttribute("lang", data.source === "gemini" ? lastLanguage : "en");
      answer.textContent = data.answer;
    } catch (err) {
      answer.textContent = err.message || "Could not get an answer.";
    }
  }

  function onSpeak() {
    const button = $("speak-btn");
    if (!("speechSynthesis" in window)) { setStatus("Read-aloud is not supported in this browser."); return; }
    if (window.speechSynthesis.speaking) {
      window.speechSynthesis.cancel();
      button.setAttribute("aria-pressed", "false");
      return;
    }
    const utterance = new SpeechSynthesisUtterance($("ai-body").textContent || "");
    utterance.lang = lastLanguage === "hi" ? "hi-IN" : "en-IN";
    utterance.onend = () => button.setAttribute("aria-pressed", "false");
    button.setAttribute("aria-pressed", "true");
    window.speechSynthesis.speak(utterance);
  }

  restoreProfile();
  form.addEventListener("submit", onSubmit);
  $("ask-form").addEventListener("submit", onAsk);
  $("speak-btn").addEventListener("click", onSpeak);
})();
