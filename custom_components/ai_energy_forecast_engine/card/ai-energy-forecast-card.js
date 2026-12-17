/**
 * Dashboard card of the AI Energy Forecast Engine.
 *
 * Shows the hourly forecast of today and tomorrow together with the measured
 * energy of today, and how well the day-ahead forecasts of the last days
 * matched the measurements. Plain web component without dependencies; the
 * integration serves this file and loads it in every browser.
 *
 *   type: custom:ai-energy-forecast-card
 *   target: pv            # or consumption
 *   device_id: ...        # optional, only with several entries
 *   title: ...            # optional
 *   days: 30              # optional, days of the accuracy chart (7-31)
 */

const DOMAIN = "ai_energy_forecast_engine";
const CARD_TYPE = "ai-energy-forecast-card";
const SVG_NS = "http://www.w3.org/2000/svg";
const HOUR_MS = 3600 * 1000;
const DAY_MS = 24 * HOUR_MS;

const TEXTS = {
  de: {
    pv: "PV-Prognose",
    consumption: "Verbrauchsprognose",
    today: "Heute",
    so_far: "Bisher gemessen",
    so_far_forecast: "Prognose bis jetzt",
    remaining: "Rest heute",
    tomorrow: "Morgen",
    forecast: "Prognose",
    measured: "Gemessen",
    now: "Jetzt",
    hourly: "Stundenwerte",
    accuracy: "Genauigkeit der Vortagesprognose",
    error_yesterday: "Fehler gestern",
    error_mean: "Ø Fehler {days} Tage",
    per_hour: "± {value} pro Stunde",
    evaluated: "{count} Tage ausgewertet",
    yesterday_vs: "Prognose {forecast} · gemessen {actual}",
    error: "Fehler",
    mae: "Ø Abweichung pro Stunde",
    no_history:
      "Noch keine Auswertung. Die erste gibt es, sobald ein ganzer Tag mit Vortagesprognose gemessen ist.",
    unavailable: "Noch keine Prognose. Sie erscheint nach der ersten vollen Stunde mit Messdaten.",
    not_found: "Keine Sensoren der AI Energy Forecast Engine für „{target}“ gefunden.",
    model_profile: "Baseline",
    model_ridge: "Regression",
    model_hint_profile: "Mittelwert gleicher Stunden der letzten Tage",
    model_hint_ridge: "Lernt aus Wetter, Sonnenstand und Tagtyp",
    trained: "Trainiert {time}",
    label_target: "Prognose",
    label_device: "Eintrag (nur bei mehreren)",
    label_title: "Titel",
    label_days: "Tage im Genauigkeitsdiagramm",
    card_description: "Stündliche Prognose mit Messwerten und Genauigkeit der letzten Tage.",
  },
  en: {
    pv: "PV forecast",
    consumption: "Consumption forecast",
    today: "Today",
    so_far: "Measured so far",
    so_far_forecast: "forecast so far",
    remaining: "Rest of today",
    tomorrow: "Tomorrow",
    forecast: "Forecast",
    measured: "Measured",
    now: "Now",
    hourly: "Hourly values",
    accuracy: "Accuracy of the day-ahead forecast",
    error_yesterday: "Error yesterday",
    error_mean: "Mean error {days} days",
    per_hour: "± {value} per hour",
    evaluated: "{count} days evaluated",
    yesterday_vs: "forecast {forecast} · measured {actual}",
    error: "Error",
    mae: "Mean deviation per hour",
    no_history:
      "Nothing evaluated yet. The first result appears once a whole day with a day-ahead forecast has been measured.",
    unavailable: "No forecast yet. It appears after the first full hour with measurements.",
    not_found: "No sensors of the AI Energy Forecast Engine found for “{target}”.",
    model_profile: "Baseline",
    model_ridge: "Regression",
    model_hint_profile: "Average of the same hours of the last days",
    model_hint_ridge: "Learns from weather, sun position and type of day",
    trained: "Trained {time}",
    label_target: "Forecast",
    label_device: "Entry (only with several)",
    label_title: "Title",
    label_days: "Days in the accuracy chart",
    card_description: "Hourly forecast with measurements and the accuracy of the last days.",
  },
};

function texts(hass) {
  const language = (hass?.locale?.language || hass?.language || "en").split("-")[0];
  return TEXTS[language] || TEXTS.en;
}

function fill(template, values) {
  return template.replace(/\{(\w+)\}/g, (_, key) => values[key] ?? "");
}

function escapeHtml(value) {
  return String(value).replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
}

function svg(tag, attributes = {}, text) {
  const element = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  if (text !== undefined) element.textContent = text;
  return element;
}

function numeric(value) {
  const number = Number.parseFloat(value);
  return Number.isFinite(number) ? number : null;
}

/** Round steps (1, 2, 2.5, 5 × 10^n) covering 0..max with about `count` ticks. */
function niceScale(max, count = 4) {
  if (!(max > 0)) return { top: 1, step: 0.25 };
  const raw = max / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw);
  return { top: Math.ceil(max / step) * step, step };
}

/** Path of a bar with rounded top corners, anchored at the baseline. */
function barPath(x, y, width, height) {
  if (height <= 0) return "";
  const r = Math.min(2, width / 2, height);
  return (
    `M${x},${y + height}V${y + r}Q${x},${y} ${x + r},${y}` +
    `H${x + width - r}Q${x + width},${y} ${x + width},${y + r}V${y + height}Z`
  );
}

/** Local wall-clock parts of an ISO string written by Home Assistant. */
function localParts(iso) {
  return { date: iso.slice(0, 10), hour: Number.parseInt(iso.slice(11, 13), 10) };
}

class AiEnergyForecastCard extends HTMLElement {
  static getStubConfig(hass) {
    const hasPv = Object.values(hass?.entities || {}).some(
      (e) => e.platform === DOMAIN && e.translation_key === "pv_today",
    );
    return { target: hasPv ? "pv" : "consumption" };
  }

  static getConfigForm() {
    return {
      schema: [
        {
          name: "target",
          required: true,
          selector: {
            select: {
              mode: "dropdown",
              options: [
                { value: "pv", label: "PV" },
                { value: "consumption", label: "Verbrauch / Consumption" },
              ],
            },
          },
        },
        { name: "device_id", selector: { device: { integration: DOMAIN } } },
        { name: "title", selector: { text: {} } },
        { name: "days", selector: { number: { min: 7, max: 31, mode: "box" } } },
      ],
      computeLabel: (schema, _data, { hass } = {}) =>
        texts(hass)[`label_${schema.name === "device_id" ? "device" : schema.name}`],
    };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._renderedKey = null;
    this._width = 0;
  }

  setConfig(config) {
    if (!config || !["pv", "consumption"].includes(config.target || "pv")) {
      throw new Error("target must be pv or consumption");
    }
    this._config = { target: "pv", days: 30, ...config };
    this._renderedKey = null;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return 9;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  connectedCallback() {
    this._resizeObserver ??= new ResizeObserver((entries) => {
      const width = Math.floor(entries[0].contentRect.width);
      if (width && width !== this._width) {
        this._width = width;
        this._renderedKey = null;
        this._render();
      }
    });
    this._resizeObserver.observe(this);
    // Move the "now" marker along even while the forecast does not change.
    this._timer = setInterval(() => {
      this._renderedKey = null;
      this._render();
    }, 5 * 60 * 1000);
  }

  disconnectedCallback() {
    this._resizeObserver?.disconnect();
    clearInterval(this._timer);
  }

  // ------------------------------------------------------------------ //
  // Data
  // ------------------------------------------------------------------ //

  _entities() {
    const { target, device_id: deviceId } = this._config;
    const found = {};
    for (const [entityId, entry] of Object.entries(this._hass.entities || {})) {
      if (entry.platform !== DOMAIN) continue;
      if (deviceId && entry.device_id !== deviceId) continue;
      const key = entry.translation_key || "";
      if (!key.startsWith(`${target}_`)) continue;
      found[key.slice(target.length + 1)] ??= entityId;
    }
    return found;
  }

  _state(entityId) {
    return entityId ? this._hass.states[entityId] : undefined;
  }

  _format(value, digits = 1) {
    return new Intl.NumberFormat(this._hass?.locale?.language || "en", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    }).format(value);
  }

  _energy(wh) {
    if (wh === null || wh === undefined) return "–";
    return Math.abs(wh) >= 1000
      ? `${this._format(wh / 1000, 2)} kWh`
      : `${this._format(wh, 0)} Wh`;
  }

  _kwh(kwh) {
    if (kwh === null || kwh === undefined) return "–";
    return `${this._format(kwh, kwh >= 100 ? 0 : kwh >= 10 ? 1 : 2)} kWh`;
  }

  _percent(value) {
    return value === null || value === undefined ? "–" : `${this._format(value, 0)} %`;
  }

  _dateLabel(isoDate, options) {
    const [y, m, d] = isoDate.split("-").map(Number);
    return new Intl.DateTimeFormat(this._hass?.locale?.language || "en", {
      ...options,
      timeZone: "UTC",
    }).format(new Date(Date.UTC(y, m - 1, d)));
  }

  // ------------------------------------------------------------------ //
  // Rendering
  // ------------------------------------------------------------------ //

  _render() {
    if (!this._config || !this._hass) return;
    const t = texts(this._hass);
    const entities = this._entities();
    const states = ["today", "tomorrow", "remaining_today", "error_yesterday"].map((k) =>
      this._state(entities[k]),
    );
    const key = [this._width, this._hass.themes?.darkMode, ...states.map((s) => s?.last_updated)].join("|");
    if (key === this._renderedKey) return;
    this._renderedKey = key;

    const [today, tomorrow, remaining, error] = states;
    const title = this._config.title || t[this._config.target];
    let body;
    if (!entities.today) {
      body = `<p class="message">${escapeHtml(fill(t.not_found, { target: this._config.target }))}</p>`;
    } else if (!today || Number.isNaN(Number.parseFloat(today.state))) {
      body = `<p class="message">${escapeHtml(t.unavailable)}</p>`;
    } else {
      body = this._bodyHtml(t, today, tomorrow, remaining, error);
    }

    const model = today?.attributes?.model;
    this.toggleAttribute("dark", Boolean(this._hass.themes?.darkMode));
    this.shadowRoot.innerHTML = `
      <style>${STYLES}</style>
      <ha-card>
        <div class="header">
          <div class="title">${escapeHtml(title)}</div>
          ${
            model
              ? `<div class="chip" title="${escapeHtml(t[`model_hint_${model}`] || "")}">${escapeHtml(
                  t[`model_${model}`] || model,
                )}</div>`
              : ""
          }
        </div>
        ${body}
      </ha-card>`;

    if (body.includes('class="chart hourly"')) {
      this._drawHourly(t, today, tomorrow);
      this._drawAccuracy(t, error);
    }
  }

  _bodyHtml(t, today, tomorrow, remaining, error) {
    const forecast = today.attributes.forecast || [];
    const actual = today.attributes.actual || [];
    const measured = actual.reduce((sum, h) => sum + h.energy_wh, 0);
    const measuredHours = new Set(actual.map((h) => h.start));
    const forecastSoFar = forecast
      .filter((h) => measuredHours.has(h.start))
      .reduce((sum, h) => sum + h.energy_wh, 0);

    const figure = (label, value, sub = "") => `
      <div class="figure">
        <div class="label">${escapeHtml(label)}</div>
        <div class="value">${escapeHtml(value)}</div>
        ${sub ? `<div class="sub">${escapeHtml(sub)}</div>` : ""}
      </div>`;

    const accuracy = this._accuracySummary(t, error);
    const trainedAt = error?.attributes?.trained_at;
    const trained = trainedAt
      ? fill(t.trained, {
          time: new Intl.DateTimeFormat(this._hass.locale?.language || "en", {
            day: "2-digit",
            month: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
            timeZone: this._hass.config?.time_zone,
          }).format(new Date(trainedAt)),
        })
      : "";

    return `
      <div class="figures">
        ${figure(t.today, this._kwh(numeric(today.state)))}
        ${figure(
          t.so_far,
          actual.length ? this._kwh(measured / 1000) : "–",
          actual.length ? `${t.so_far_forecast} ${this._kwh(forecastSoFar / 1000)}` : "",
        )}
        ${figure(t.remaining, this._kwh(numeric(remaining?.state)))}
        ${figure(t.tomorrow, this._kwh(numeric(tomorrow?.state)))}
      </div>
      <div class="section-head">
        <div class="section-title">${escapeHtml(t.hourly)}</div>
        <div class="legend">
          <span><i class="swatch line"></i>${escapeHtml(t.forecast)}</span>
          <span><i class="swatch bar"></i>${escapeHtml(t.measured)}</span>
        </div>
      </div>
      <div class="chart hourly"></div>
      <div class="section-head">
        <div class="section-title">${escapeHtml(t.accuracy)}</div>
      </div>
      ${accuracy}
      <div class="chart accuracy"></div>
      ${trained ? `<div class="footer">${escapeHtml(trained)}</div>` : ""}`;
  }

  _history(error) {
    const history = (error?.attributes?.history || []).filter((d) => d.wape_percent !== null);
    if (!history.length) return [];
    const last = history[history.length - 1].date;
    const cutoff = new Date(Date.parse(`${last}T00:00:00Z`) - (this._config.days - 1) * DAY_MS)
      .toISOString()
      .slice(0, 10);
    return history.filter((d) => d.date >= cutoff);
  }

  _accuracySummary(t, error) {
    const history = this._history(error);
    if (!history.length) return `<p class="message small">${escapeHtml(t.no_history)}</p>`;
    // Weighted like the daily value: total deviation over total measured energy.
    const deviation = history.reduce((s, d) => s + (d.wape_percent / 100) * d.actual_kwh, 0);
    const measured = history.reduce((s, d) => s + d.actual_kwh, 0);
    const mean = measured > 0 ? (100 * deviation) / measured : null;
    const yesterday = error.attributes.wape_percent ?? null;
    const mae = numeric(error.state);
    const figure = (label, value, sub) => `
      <div class="figure">
        <div class="label">${escapeHtml(label)}</div>
        <div class="value">${escapeHtml(value)}</div>
        <div class="sub">${escapeHtml(sub)}</div>
      </div>`;
    return `
      <div class="figures two">
        ${figure(
          t.error_yesterday,
          this._percent(yesterday),
          yesterday === null
            ? ""
            : `${fill(t.per_hour, { value: this._energy(mae) })} · ${fill(t.yesterday_vs, {
                forecast: this._kwh(error.attributes.forecast_kwh),
                actual: this._kwh(error.attributes.actual_kwh),
              })}`,
        )}
        ${figure(
          fill(t.error_mean, { days: this._config.days }),
          this._percent(mean),
          fill(t.evaluated, { count: history.length }),
        )}
      </div>`;
  }

  /** Common frame of both charts: SVG, y grid with labels, hover layer. */
  _frame(container, { slots, max, unit, ariaLabel }) {
    const width = Math.max(container.clientWidth || this._width - 32, 240);
    const height = 182;
    const pad = { left: 44, right: 6, top: 22, bottom: 22 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;
    const { top, step } = niceScale(max);
    const root = svg("svg", { width, height, role: "img", "aria-label": ariaLabel });
    const y = (value) => pad.top + plotH - (Math.max(0, value) / top) * plotH;
    const slotW = plotW / slots;
    const x = (index) => pad.left + index * slotW;

    const decimals = step < 1 ? 2 : step % 1 ? 1 : 0;
    for (let value = 0; value <= top + step / 2; value += step) {
      root.append(
        svg("line", { class: "grid", x1: pad.left, x2: width - pad.right, y1: y(value), y2: y(value) }),
        svg(
          "text",
          { class: "axis", x: pad.left - 6, y: y(value) + 4, "text-anchor": "end" },
          this._format(value, decimals),
        ),
      );
    }
    root.append(svg("text", { class: "axis", x: pad.left - 6, y: 10, "text-anchor": "end" }, unit));
    container.replaceChildren(root);
    return { root, x, y, slotW, pad, plotH, width, height };
  }

  /** Highlight the slot under the pointer and show a tooltip for it. */
  _hover(container, frame, slots, html) {
    const { root, x, slotW, pad, plotH } = frame;
    const highlight = svg("rect", {
      class: "hover",
      y: pad.top,
      height: plotH,
      width: slotW,
      visibility: "hidden",
    });
    root.insertBefore(highlight, root.firstChild);
    const tip = document.createElement("div");
    tip.className = "tip";
    container.append(tip);

    const show = (event) => {
      const bounds = root.getBoundingClientRect();
      const index = Math.floor((event.clientX - bounds.left - pad.left) / slotW);
      const content = index >= 0 && index < slots ? html(index) : null;
      if (!content) return hide();
      highlight.setAttribute("x", x(index));
      highlight.setAttribute("visibility", "visible");
      tip.innerHTML = content;
      tip.style.display = "block";
      const center = x(index) + slotW / 2;
      const left = Math.min(Math.max(center - tip.offsetWidth / 2, 0), bounds.width - tip.offsetWidth);
      tip.style.left = `${left}px`;
    };
    const hide = () => {
      highlight.setAttribute("visibility", "hidden");
      tip.style.display = "none";
    };
    root.addEventListener("pointermove", show);
    root.addEventListener("pointerdown", show);
    root.addEventListener("pointerleave", hide);
  }

  _drawHourly(t, today, tomorrow) {
    const container = this.shadowRoot.querySelector(".chart.hourly");
    const hours = [...(today.attributes.forecast || []), ...(tomorrow?.attributes?.forecast || [])];
    if (!hours.length) return;
    const actual = new Map((today.attributes.actual || []).map((h) => [h.start, h.energy_wh]));
    const max = Math.max(...hours.map((h) => h.energy_wh), ...actual.values(), 1);
    const kwh = max >= 1000;
    const frame = this._frame(container, {
      slots: hours.length,
      max: kwh ? max / 1000 : max,
      unit: kwh ? "kWh" : "Wh",
      ariaLabel: `${t.forecast} / ${t.measured}`,
    });
    const scale = kwh ? 1000 : 1;
    const { root, x, y, slotW, pad, plotH, height } = frame;
    const barW = Math.max(1, slotW - 2);

    // Measured energy as bars, the forecast as a line on top.
    hours.forEach((h, i) => {
      const value = actual.get(h.start);
      if (value === undefined) return;
      const top = y(value / scale);
      root.append(svg("path", { class: "bar", d: barPath(x(i) + 1, top, barW, pad.top + plotH - top) }));
    });
    const points = hours.map((h, i) => `${x(i) + slotW / 2},${y(h.energy_wh / scale)}`);
    root.append(svg("polyline", { class: "line", points: points.join(" ") }));

    // Hour labels, day boundary and the current time.
    const narrow = frame.width < 380;
    let lastDate = null;
    hours.forEach((h, i) => {
      const { date, hour } = localParts(h.start);
      if (date !== lastDate) {
        if (lastDate !== null) {
          root.append(svg("line", { class: "day", x1: x(i), x2: x(i), y1: pad.top, y2: pad.top + plotH }));
        }
        lastDate = date;
        root.append(
          svg(
            "text",
            { class: "axis strong", x: x(i) + 2, y: height - 6 },
            this._dateLabel(date, { weekday: "short" }),
          ),
        );
      } else if (hour % (narrow ? 12 : 6) === 0) {
        root.append(
          svg("text", { class: "axis", x: x(i), y: height - 6, "text-anchor": "middle" }, `${hour}:00`),
        );
      }
    });

    const now = Date.now();
    const current = hours.findIndex((h) => {
      const start = Date.parse(h.start);
      return start <= now && now < start + HOUR_MS;
    });
    if (current >= 0) {
      const nowX = x(current) + ((now - Date.parse(hours[current].start)) / HOUR_MS) * slotW;
      root.append(
        svg("line", { class: "now", x1: nowX, x2: nowX, y1: pad.top, y2: pad.top + plotH }),
        svg("text", { class: "axis now-label", x: nowX, y: pad.top - 4, "text-anchor": "middle" }, t.now),
      );
    }

    this._hover(container, frame, hours.length, (i) => {
      const h = hours[i];
      const { date, hour } = localParts(h.start);
      const measured = actual.get(h.start);
      return `
        <div class="tip-title">${escapeHtml(this._dateLabel(date, { weekday: "short" }))}
          ${hour}:00–${(hour + 1) % 24}:00</div>
        <div><i class="swatch line"></i>${escapeHtml(t.forecast)} <b>${this._energy(h.energy_wh)}</b></div>
        ${
          measured === undefined
            ? ""
            : `<div><i class="swatch bar"></i>${escapeHtml(t.measured)} <b>${this._energy(measured)}</b></div>`
        }`;
    });
  }

  _drawAccuracy(t, error) {
    const container = this.shadowRoot.querySelector(".chart.accuracy");
    const history = this._history(error);
    if (!history.length) return;
    // A fixed run of calendar days, so days without evaluation show as gaps.
    const days = this._config.days;
    const lastMs = Date.parse(`${history[history.length - 1].date}T00:00:00Z`);
    const dates = Array.from({ length: days }, (_, i) =>
      new Date(lastMs - (days - 1 - i) * DAY_MS).toISOString().slice(0, 10),
    );
    const byDate = new Map(history.map((d) => [d.date, d]));
    const max = Math.max(...history.map((d) => d.wape_percent), 10);
    const frame = this._frame(container, {
      slots: days,
      max,
      unit: "%",
      ariaLabel: t.accuracy,
    });
    const { root, x, y, slotW, pad, plotH, height } = frame;
    const barW = Math.max(1, slotW - 2);
    const labelEvery = Math.ceil(days / Math.max(2, Math.floor(frame.width / 70)));

    dates.forEach((date, i) => {
      const day = byDate.get(date);
      if (day) {
        const top = y(day.wape_percent);
        root.append(
          svg("path", { class: "bar error", d: barPath(x(i) + 1, top, barW, pad.top + plotH - top) }),
        );
      }
      if ((days - 1 - i) % labelEvery === 0) {
        root.append(
          svg(
            "text",
            { class: "axis", x: x(i) + slotW / 2, y: height - 6, "text-anchor": "middle" },
            this._dateLabel(date, { day: "numeric", month: "numeric" }),
          ),
        );
      }
    });

    this._hover(container, frame, days, (i) => {
      const day = byDate.get(dates[i]);
      if (!day) return null;
      return `
        <div class="tip-title">${escapeHtml(this._dateLabel(day.date, { weekday: "short", day: "numeric", month: "numeric" }))}</div>
        <div>${escapeHtml(t.error)} <b>${this._percent(day.wape_percent)}</b></div>
        <div>${escapeHtml(t.forecast)} <b>${this._kwh(day.forecast_kwh)}</b></div>
        <div>${escapeHtml(t.measured)} <b>${this._kwh(day.actual_kwh)}</b></div>
        <div>${escapeHtml(t.mae)} <b>${this._energy(day.mae_wh)}</b></div>`;
    });
  }
}

const STYLES = `
  :host {
    --aef-forecast: #257de0;
    --aef-actual: #f47230;
    --aef-error: #6a4ce2;
    display: block;
  }
  :host([dark]) {
    --aef-forecast: #338ced;
    --aef-actual: #e76624;
    --aef-error: #9887ef;
  }
  ha-card { padding: 16px; }
  .header { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .title { font-size: 1.25rem; font-weight: 500; color: var(--primary-text-color); }
  .chip {
    font-size: 0.75rem; padding: 2px 10px; border-radius: 12px; cursor: help;
    color: var(--secondary-text-color); border: 1px solid var(--divider-color);
  }
  .figures { display: grid; grid-template-columns: repeat(auto-fit, minmax(96px, 1fr)); gap: 12px; margin: 16px 0 8px; }
  .figures.two { grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); margin-top: 4px; }
  .figure .label { font-size: 0.8rem; color: var(--secondary-text-color); }
  .figure .value { font-size: 1.5rem; font-weight: 500; color: var(--primary-text-color); line-height: 1.3; }
  .figure .sub { font-size: 0.75rem; color: var(--secondary-text-color); }
  .section-head { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 4px 12px; margin-top: 16px; }
  .section-title { font-size: 0.9rem; font-weight: 500; color: var(--primary-text-color); }
  .legend { display: flex; gap: 12px; font-size: 0.8rem; color: var(--secondary-text-color); }
  .swatch { display: inline-block; vertical-align: middle; margin-right: 6px; }
  .swatch.line { width: 14px; height: 2px; border-radius: 1px; background: var(--aef-forecast); }
  .swatch.bar { width: 8px; height: 10px; border-radius: 2px 2px 0 0; background: var(--aef-actual); }
  .chart { position: relative; margin-top: 8px; touch-action: pan-y; }
  .chart svg { display: block; overflow: visible; }
  .grid { stroke: var(--divider-color); stroke-width: 1; }
  .day { stroke: var(--secondary-text-color); stroke-width: 1; opacity: 0.5; }
  .axis { fill: var(--secondary-text-color); font-size: 11px; font-family: inherit; }
  .axis.strong { fill: var(--primary-text-color); font-weight: 500; }
  .bar { fill: var(--aef-actual); }
  .bar.error { fill: var(--aef-error); }
  .line { fill: none; stroke: var(--aef-forecast); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
  .now { stroke: var(--primary-text-color); stroke-width: 1; opacity: 0.6; }
  .now-label { fill: var(--primary-text-color); }
  .hover { fill: var(--primary-text-color); opacity: 0.08; pointer-events: none; }
  .tip {
    display: none; position: absolute; top: -8px; transform: translateY(-100%); pointer-events: none; z-index: 1;
    padding: 6px 10px; border-radius: 6px; font-size: 0.8rem; white-space: nowrap; line-height: 1.5;
    background: var(--card-background-color, #fff); color: var(--primary-text-color);
    border: 1px solid var(--divider-color); box-shadow: 0 2px 8px rgba(0, 0, 0, 0.2);
  }
  .tip-title { font-weight: 500; }
  .tip b { font-weight: 500; margin-left: 4px; }
  .message { color: var(--secondary-text-color); margin: 16px 0 0; }
  .message.small { font-size: 0.85rem; margin-top: 4px; }
  .footer { margin-top: 12px; font-size: 0.75rem; color: var(--secondary-text-color); text-align: right; }
`;

if (!customElements.get(CARD_TYPE)) {
  customElements.define(CARD_TYPE, AiEnergyForecastCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: CARD_TYPE,
    name: "AI Energy Forecast",
    description: texts(document.querySelector("home-assistant")?.hass).card_description,
    preview: true,
    documentationURL: "https://github.com/bmhorn/ai_energy_forecast_engine#dashboard-karte",
  });
}
