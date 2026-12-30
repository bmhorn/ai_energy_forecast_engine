/**
 * Dashboard card of the AI Energy Forecast Engine.
 *
 * Shows the hourly forecast of today and/or tomorrow together with the
 * measured energy of today, and how well the day-ahead forecasts of the last
 * days matched the measurements. Plain web component without dependencies;
 * the integration serves this file and loads it in every browser.
 *
 *   type: custom:ai-energy-forecast-card
 *   target: pv            # pv, consumption or both
 *   period: both          # today, tomorrow or both
 *   battery: true         # optional, adds the battery forecast
 *   battery_load: true    # optional, consumption forecast in the battery chart
 *   device_id: ...        # optional, only with several entries
 *   title: ...            # optional
 *   days: 30              # optional, days of the accuracy chart (7-31)
 */

const DOMAIN = "ai_energy_forecast_engine";
const CARD_TYPE = "ai-energy-forecast-card";
const SVG_NS = "http://www.w3.org/2000/svg";
const HOUR_MS = 3600 * 1000;
const DAY_MS = 24 * HOUR_MS;
const TARGETS = ["pv", "consumption"];
const PERIODS = ["both", "today", "tomorrow"];

const TEXTS = {
  de: {
    title_pv: "PV-Prognose",
    title_consumption: "Verbrauchsprognose",
    title_both: "Energieprognose",
    pv: "PV",
    consumption: "Verbrauch",
    both: "PV und Verbrauch",
    period_both: "Heute und morgen",
    period_today: "Nur heute",
    period_tomorrow: "Nur morgen",
    today: "Heute",
    so_far: "Bisher gemessen",
    so_far_forecast: "Prognose",
    remaining: "Rest heute",
    tomorrow: "Morgen",
    forecast: "Prognose",
    measured: "Gemessen",
    legend_marks: "Linie: Prognose · Balken: gemessen",
    range: "Spanne",
    legend_range: "Fläche: wahrscheinliche Spanne (PV)",
    range_hint: "Etwa 3 von 4 Tagen liegen in dieser Spanne",
    now: "Jetzt",
    hourly: "Stundenwerte",
    accuracy: "Genauigkeit der Vortagesprognose",
    error_yesterday: "Fehler gestern",
    error_mean: "Ø Fehler {days} Tage",
    per_hour: "± {value} pro Stunde",
    evaluated: "{count} Tage ausgewertet",
    error: "Fehler",
    mae: "Ø Abweichung pro Stunde",
    no_history:
      "Noch keine Auswertung. Die erste gibt es, sobald ein ganzer Tag mit Vortagesprognose gemessen ist.",
    unavailable: "Noch keine Prognose. Sie erscheint nach der ersten vollen Stunde mit Messdaten.",
    not_found: "Keine Sensoren der AI Energy Forecast Engine für „{target}“ gefunden.",
    model_profile: "Baseline",
    model_ridge: "Regression",
    model_radiation: "Strahlungsmodell",
    model_hint_profile: "Mittelwert gleicher Stunden der letzten Tage",
    model_hint_ridge: "Lernt aus Wetter, Sonnenstand und Tagtyp",
    model_hint_radiation: "Lernt aus direkter und diffuser Sonnenstrahlung",
    trained: "Trainiert {time}",
    label_target: "Prognose",
    label_period: "Zeitraum",
    label_device: "Eintrag (nur bei mehreren)",
    label_title: "Titel",
    label_days: "Tage im Genauigkeitsdiagramm",
    label_battery: "Akkuprognose anzeigen",
    label_battery_load: "Verbrauchsprognose im Akku-Diagramm anzeigen",
    battery: "Akku",
    battery_next_hour: "Nächste Stunde",
    battery_midnight: "Mitternacht",
    battery_full_at: "Voll um",
    battery_empty_at: "Leer um",
    battery_grid_import: "Netzbezug morgen",
    battery_grid_export: "Einspeisung morgen",
    battery_soc: "Akkustand",
    battery_soc_at: "Akkustand um {time}",
    battery_legend: "Linie: Prognose · Balken: gemessen",
    battery_legend_range: "Fläche: wahrscheinliche Spanne",
    battery_range_hint: "Meist liegt der Akkustand in dieser Spanne",
    battery_probability: "{percent} wahrscheinlich",
    battery_not_found: "Keine Akkuprognose eingerichtet. Sie lässt sich unter „Konfigurieren“ der Integration einrichten.",
    battery_unavailable: "Akkustand oder Kapazität sind gerade unbekannt.",
    charge: "Laden",
    discharge: "Entladen",
    grid_import: "Netzbezug",
    grid_export: "Einspeisung",
    card_description: "Stündliche Prognose mit Messwerten und Genauigkeit der letzten Tage.",
  },
  en: {
    title_pv: "PV forecast",
    title_consumption: "Consumption forecast",
    title_both: "Energy forecast",
    pv: "PV",
    consumption: "Consumption",
    both: "PV and consumption",
    period_both: "Today and tomorrow",
    period_today: "Today only",
    period_tomorrow: "Tomorrow only",
    today: "Today",
    so_far: "Measured so far",
    so_far_forecast: "forecast",
    remaining: "Rest of today",
    tomorrow: "Tomorrow",
    forecast: "Forecast",
    measured: "Measured",
    legend_marks: "Line: forecast · bars: measured",
    range: "Range",
    legend_range: "Area: likely range (PV)",
    range_hint: "About 3 of 4 days lie within this range",
    now: "Now",
    hourly: "Hourly values",
    accuracy: "Accuracy of the day-ahead forecast",
    error_yesterday: "Error yesterday",
    error_mean: "Mean error {days} days",
    per_hour: "± {value} per hour",
    evaluated: "{count} days evaluated",
    error: "Error",
    mae: "Mean deviation per hour",
    no_history:
      "Nothing evaluated yet. The first result appears once a whole day with a day-ahead forecast has been measured.",
    unavailable: "No forecast yet. It appears after the first full hour with measurements.",
    not_found: "No sensors of the AI Energy Forecast Engine found for “{target}”.",
    model_profile: "Baseline",
    model_ridge: "Regression",
    model_radiation: "Radiation model",
    model_hint_profile: "Average of the same hours of the last days",
    model_hint_ridge: "Learns from weather, sun position and type of day",
    model_hint_radiation: "Learns from direct and diffuse solar radiation",
    trained: "Trained {time}",
    label_target: "Forecast",
    label_period: "Period",
    label_device: "Entry (only with several)",
    label_title: "Title",
    label_days: "Days in the accuracy chart",
    label_battery: "Show battery forecast",
    label_battery_load: "Show consumption forecast in the battery chart",
    battery: "Battery",
    battery_next_hour: "Next hour",
    battery_midnight: "Midnight",
    battery_full_at: "Full at",
    battery_empty_at: "Empty at",
    battery_grid_import: "Grid import tomorrow",
    battery_grid_export: "Grid export tomorrow",
    battery_soc: "State of charge",
    battery_soc_at: "State of charge at {time}",
    battery_legend: "Line: forecast · bars: measured",
    battery_legend_range: "Area: likely range",
    battery_range_hint: "The state of charge is mostly within this range",
    battery_probability: "{percent} likely",
    battery_not_found: "No battery forecast set up. It can be added under “Configure” of the integration.",
    battery_unavailable: "State of charge or capacity are unknown right now.",
    charge: "Charge",
    discharge: "Discharge",
    grid_import: "Grid import",
    grid_export: "Grid export",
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

function sumWh(hours) {
  return hours.reduce((sum, h) => sum + h.energy_wh, 0);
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
    const keys = new Set(
      Object.values(hass?.entities || {})
        .filter((e) => e.platform === DOMAIN)
        .map((e) => e.translation_key),
    );
    const found = TARGETS.filter((target) => keys.has(`${target}_today`));
    return {
      target: found.length === 1 ? found[0] : "both",
      period: "both",
      battery: keys.has("battery_soc_next_hour"),
    };
  }

  static getConfigForm() {
    // The form is built once when the editor opens; its texts follow the
    // language of the Home Assistant frontend.
    const t = texts(document.querySelector("home-assistant")?.hass);
    const select = (options) => ({
      select: { mode: "dropdown", options: options.map(([value, label]) => ({ value, label })) },
    });
    return {
      schema: [
        {
          name: "target",
          required: true,
          selector: select([
            ["both", t.both],
            ["pv", t.pv],
            ["consumption", t.consumption],
          ]),
        },
        {
          name: "period",
          required: true,
          selector: select([
            ["both", t.period_both],
            ["today", t.period_today],
            ["tomorrow", t.period_tomorrow],
          ]),
        },
        { name: "battery", selector: { boolean: {} } },
        { name: "battery_load", selector: { boolean: {} } },
        { name: "device_id", selector: { device: { integration: DOMAIN } } },
        { name: "title", selector: { text: {} } },
        { name: "days", selector: { number: { min: 7, max: 31, mode: "box" } } },
      ],
      computeLabel: (schema) => t[`label_${schema.name === "device_id" ? "device" : schema.name}`],
    };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._renderedKey = null;
    this._width = 0;
  }

  setConfig(config) {
    const merged = { target: "pv", period: "both", days: 30, ...config };
    if (![...TARGETS, "both"].includes(merged.target)) {
      throw new Error("target must be pv, consumption or both");
    }
    if (!PERIODS.includes(merged.period)) {
      throw new Error("period must be today, tomorrow or both");
    }
    merged.days = Math.min(31, Math.max(7, Number.parseInt(merged.days, 10) || 30));
    this._config = merged;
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
    // As wide as the section, also if it spans several columns.
    return { columns: "full", min_columns: 6, rows: "auto" };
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

  get _targets() {
    return this._config.target === "both" ? TARGETS : [this._config.target];
  }

  get _showToday() {
    return this._config.period !== "tomorrow";
  }

  get _showTomorrow() {
    return this._config.period !== "today";
  }

  /** Entity ids of one target (or "battery") by sensor key (today, ...). */
  _entities(target) {
    const deviceId = this._config.device_id;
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

  /** States of every shown target that has sensors. */
  _series() {
    return this._targets
      .map((target) => {
        const ids = this._entities(target);
        if (!ids.today) return null;
        const state = (key) => (ids[key] ? this._hass.states[ids[key]] : undefined);
        return {
          target,
          today: state("today"),
          tomorrow: state("tomorrow"),
          remaining: state("remaining_today"),
          error: state("error_yesterday"),
        };
      })
      .filter(Boolean);
  }

  /** States of the battery sensors, null when the card does not show them. */
  _battery() {
    if (!this._config.battery) return null;
    const ids = this._entities("battery");
    const state = (key) => (ids[key] ? this._hass.states[ids[key]] : undefined);
    return {
      found: Boolean(ids.soc_next_hour),
      next: state("soc_next_hour"),
      midnight: state("soc_end_of_day"),
      full: state("full_at"),
      empty: state("empty_at"),
      gridImport: state("grid_import_tomorrow"),
      gridExport: state("grid_export_tomorrow"),
      ...this._batteryLoad(),
    };
  }

  /** Consumption sensors for the battery chart, if it shows them. */
  _batteryLoad() {
    if (!this._config.battery_load) return {};
    const ids = this._entities("consumption");
    const state = (id) => (numeric(this._hass.states[id]?.state) === null ? undefined : this._hass.states[id]);
    const today = state(ids.today);
    return today ? { loadToday: today, loadTomorrow: state(ids.tomorrow) } : {};
  }

  /** Hour starts of the shown days; all targets share the same hours. */
  _hours(series) {
    return series
      .map((s) => this._forecastOf(s))
      .reduce((a, b) => (b.length > a.length ? b : a), [])
      .map((h) => h.start);
  }

  _forecastOf(s) {
    return [
      ...(this._showToday ? s.today.attributes.forecast || [] : []),
      ...(this._showTomorrow ? s.tomorrow?.attributes?.forecast || [] : []),
    ];
  }

  /** Time of a timestamp state, with the weekday when it is not today. */
  _time(state) {
    const when = state && Date.parse(state.state);
    if (!Number.isFinite(when)) return "–";
    const language = this._hass.locale?.language || "en";
    const timeZone = this._hass.config?.time_zone;
    const day = (ms) => new Intl.DateTimeFormat("en-CA", { timeZone }).format(new Date(ms));
    const sameDay = day(when) === day(Date.now());
    return new Intl.DateTimeFormat(language, {
      ...(sameDay ? {} : { weekday: "short" }),
      hour: "2-digit",
      minute: "2-digit",
      timeZone,
    }).format(new Date(when));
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

  /** Likely range of a day, empty while the integration has not learned one. */
  _range(state) {
    const { low_kwh: low, high_kwh: high } = state?.attributes || {};
    if (!Number.isFinite(low) || !Number.isFinite(high)) return "";
    return `${this._format(low, 1)}–${this._format(high, 1)} kWh`;
  }

  /** Likely range of a state of charge, empty while it is unknown. */
  _socRange({ low_soc: low, high_soc: high } = {}) {
    if (!Number.isFinite(low) || !Number.isFinite(high)) return "";
    return `${this._format(low, 0)}–${this._format(high, 0)} %`;
  }

  /** How likely the battery becomes full or empty by tomorrow night. */
  _probability(t, state) {
    const value = state?.attributes?.probability;
    return Number.isFinite(value) ? fill(t.battery_probability, { percent: this._percent(value) }) : "";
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

  _history(error) {
    const history = (error?.attributes?.history || []).filter((d) => d.wape_percent !== null);
    if (!history.length) return [];
    const last = history[history.length - 1].date;
    const cutoff = new Date(Date.parse(`${last}T00:00:00Z`) - (this._config.days - 1) * DAY_MS)
      .toISOString()
      .slice(0, 10);
    return history.filter((d) => d.date >= cutoff);
  }

  // ------------------------------------------------------------------ //
  // Rendering
  // ------------------------------------------------------------------ //

  _render() {
    if (!this._config || !this._hass) return;
    const t = texts(this._hass);
    const all = this._series();
    const battery = this._battery();
    const key = [
      this._width,
      this._hass.themes?.darkMode,
      ...all.flatMap((s) => [s.today, s.tomorrow, s.remaining, s.error].map((x) => x?.last_updated)),
      ...Object.values(battery || {}).map((x) => x?.last_updated),
    ].join("|");
    if (key === this._renderedKey) return;
    this._renderedKey = key;

    const series = all.filter((s) => numeric(s.today?.state) !== null);
    const title = this._config.title || t[`title_${this._config.target}`];
    let body;
    if (!all.length) {
      body = `<p class="message">${escapeHtml(fill(t.not_found, { target: t[this._config.target] }))}</p>`;
    } else if (!series.length) {
      body = `<p class="message">${escapeHtml(t.unavailable)}</p>`;
    } else {
      body = this._bodyHtml(t, series, battery);
    }

    const chips = series
      .filter((s) => s.today.attributes.model)
      .map((s) => {
        const model = s.today.attributes.model;
        const name = t[`model_${model}`] || model;
        const label = series.length > 1 ? `${t[s.target]}: ${name}` : name;
        return `<div class="chip" title="${escapeHtml(t[`model_hint_${model}`] || "")}">${escapeHtml(label)}</div>`;
      })
      .join("");

    this.toggleAttribute("dark", Boolean(this._hass.themes?.darkMode));
    this.shadowRoot.innerHTML = `
      <style>${STYLES}</style>
      <ha-card>
        <div class="header">
          <div class="title">${escapeHtml(title)}</div>
          <div class="chips">${chips}</div>
        </div>
        ${body}
      </ha-card>`;

    if (series.length) {
      this._drawHourly(t, series, battery);
      this._drawBattery(t, series, battery);
      this._drawAccuracy(t, series);
    }
  }

  /** Row header of a table: a color swatch and the target's name. */
  _rowHead(t, target, multiple) {
    return multiple
      ? `<div class="row-head"><i class="dot ${target}"></i>${escapeHtml(t[target])}</div>`
      : "";
  }

  _cell(value, sub = "") {
    // The unit in smaller type keeps four columns of values on one line.
    const [, number, unit] = value.match(/^(.*?)\s(kWh|Wh|%)$/) || [null, value, ""];
    return `
      <div class="cell">
        <div class="value">${escapeHtml(number)}${unit ? `<span class="unit">${unit}</span>` : ""}</div>
        ${sub ? `<div class="sub">${escapeHtml(sub)}</div>` : ""}
      </div>`;
  }

  /** A table of figures: one column per figure, one row per target. */
  _table(t, series, columns) {
    const multiple = series.length > 1;
    const template = `${multiple ? "minmax(72px, auto) " : ""}repeat(${columns.length}, minmax(0, 1fr))`;
    const head = `${multiple ? "<div></div>" : ""}${columns
      .map((c) => `<div class="label">${escapeHtml(c.label)}</div>`)
      .join("")}`;
    const rows = series
      .map(
        (s) =>
          this._rowHead(t, s.target, multiple) +
          columns
            .map((c) => {
              const [value, sub] = c.cell(s);
              return this._cell(value, sub);
            })
            .join(""),
      )
      .join("");
    return `<div class="table" style="grid-template-columns: ${template}">${head}${rows}</div>`;
  }

  _bodyHtml(t, series, battery) {
    const columns = [];
    if (this._showToday) {
      columns.push(
        { label: t.today, cell: (s) => [this._kwh(numeric(s.today.state)), this._range(s.today)] },
        {
          label: t.so_far,
          cell: (s) => {
            const actual = s.today.attributes.actual || [];
            if (!actual.length) return ["–"];
            const measured = new Set(actual.map((h) => h.start));
            const forecast = (s.today.attributes.forecast || []).filter((h) => measured.has(h.start));
            return [
              this._kwh(sumWh(actual) / 1000),
              `${t.so_far_forecast} ${this._kwh(sumWh(forecast) / 1000)}`,
            ];
          },
        },
        { label: t.remaining, cell: (s) => [this._kwh(numeric(s.remaining?.state))] },
      );
    }
    if (this._showTomorrow) {
      columns.push({
        label: t.tomorrow,
        cell: (s) => [this._kwh(numeric(s.tomorrow?.state)), this._range(s.tomorrow)],
      });
    }

    const legend = series
      .map((s) => `<span><i class="dot ${s.target}"></i>${escapeHtml(t[s.target])}</span>`)
      .join("");
    const hasRange = series.some((s) => this._forecastOf(s).some((h) => h.high_wh !== undefined));
    const trainedAt = series.map((s) => s.error?.attributes?.trained_at).find(Boolean);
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
      ${this._table(t, series, columns)}
      <div class="section-head">
        <div class="section-title">${escapeHtml(t.hourly)}</div>
        <div class="legend">
          ${series.length > 1 ? legend : ""}
          <span>${escapeHtml(this._showToday ? t.legend_marks : t.forecast)}</span>
          ${hasRange ? `<span title="${escapeHtml(t.range_hint)}">${escapeHtml(t.legend_range)}</span>` : ""}
        </div>
      </div>
      <div class="chart hourly"></div>
      ${battery ? this._batteryHtml(t, battery) : ""}
      <div class="section-head">
        <div class="section-title">${escapeHtml(t.accuracy)}</div>
      </div>
      ${this._accuracySummary(t, series)}
      <div class="chart accuracy"></div>
      ${trained ? `<div class="footer">${escapeHtml(trained)}</div>` : ""}`;
  }

  _batteryHtml(t, battery) {
    const hasRange = this._socRange(battery.next?.attributes) !== "";
    const head = `
      <div class="section-head">
        <div class="section-title">${escapeHtml(t.battery)}</div>
        ${
          battery.found
            ? `<div class="legend">${
              battery.loadToday
                ? `<span><i class="dot battery"></i>${escapeHtml(t.battery)}</span>
                   <span><i class="dot consumption"></i>${escapeHtml(t.consumption)}</span>`
                : ""
            }<span>${escapeHtml(t.battery_legend)}</span>
                ${hasRange ? `<span title="${escapeHtml(t.battery_range_hint)}">${escapeHtml(t.battery_legend_range)}</span>` : ""}</div>`
            : ""
        }
      </div>`;
    if (!battery.found) return `${head}<p class="message small">${escapeHtml(t.battery_not_found)}</p>`;
    if (!battery.next || numeric(battery.next.state) === null) {
      return `${head}<p class="message small">${escapeHtml(t.battery_unavailable)}</p>`;
    }
    const figures = [
      [t.battery_next_hour, this._percent(numeric(battery.next.state)), this._socRange(battery.next.attributes)],
      [
        t.battery_midnight,
        this._percent(numeric(battery.midnight?.state)),
        this._socRange(battery.midnight?.attributes),
      ],
      [t.battery_full_at, this._time(battery.full), this._probability(t, battery.full)],
      [t.battery_empty_at, this._time(battery.empty), this._probability(t, battery.empty)],
    ];
    if (this._showTomorrow) {
      figures.push(
        [t.battery_grid_import, this._kwh(numeric(battery.gridImport?.state))],
        [t.battery_grid_export, this._kwh(numeric(battery.gridExport?.state))],
      );
    }
    const cells = figures
      .map(([label, value, sub]) => `<div><div class="label">${escapeHtml(label)}</div>${this._cell(value, sub)}</div>`)
      .join("");
    return `${head}<div class="figures">${cells}</div><div class="chart battery"></div>`;
  }

  _accuracySummary(t, series) {
    const rated = series.filter((s) => this._history(s.error).length);
    if (!rated.length) return `<p class="message small">${escapeHtml(t.no_history)}</p>`;
    return this._table(t, rated, [
      {
        label: t.error_yesterday,
        cell: (s) => {
          const yesterday = s.error.attributes.wape_percent ?? null;
          return [
            this._percent(yesterday),
            yesterday === null ? "" : fill(t.per_hour, { value: this._energy(numeric(s.error.state)) }),
          ];
        },
      },
      {
        label: fill(t.error_mean, { days: this._config.days }),
        cell: (s) => {
          const history = this._history(s.error);
          // Weighted like the daily value: total deviation over total energy.
          const deviation = history.reduce((sum, d) => sum + (d.wape_percent / 100) * d.actual_kwh, 0);
          const measured = history.reduce((sum, d) => sum + d.actual_kwh, 0);
          return [
            this._percent(measured > 0 ? (100 * deviation) / measured : null),
            fill(t.evaluated, { count: history.length }),
          ];
        },
      },
    ]);
  }

  /** Common frame of both charts: SVG, y grid with labels. */
  _frame(container, { slots, max, unit, ariaLabel, right = 6 }) {
    const width = Math.max(container.clientWidth || this._width - 32, 240);
    const height = 182;
    const pad = { left: 44, right, top: 22, bottom: 22 };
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

  /** Bars of several targets side by side within one slot. */
  _bars(frame, index, values, extraClass = "") {
    const { root, x, y, slotW, pad, plotH } = frame;
    const width = Math.max(1, (slotW - 2) / values.length);
    values.forEach(({ target, value }, k) => {
      if (value === undefined || value === null) return;
      const top = y(value);
      root.append(
        svg("path", {
          class: `bar ${target} ${extraClass}`,
          d: barPath(x(index) + 1 + k * width, top, width, pad.top + plotH - top),
        }),
      );
    });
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

    const hide = () => {
      highlight.setAttribute("visibility", "hidden");
      tip.style.display = "none";
    };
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
    root.addEventListener("pointermove", show);
    root.addEventListener("pointerdown", show);
    root.addEventListener("pointerleave", hide);
  }

  _drawHourly(t, series, battery) {
    const container = this.shadowRoot.querySelector(".chart.hourly");
    const forecastOf = (s) => this._forecastOf(s);
    const hours = this._hours(series);
    if (!hours.length) return;
    const lookup = series.map((s) => ({
      target: s.target,
      forecast: new Map(forecastOf(s).map((h) => [h.start, h.energy_wh])),
      range: new Map(
        forecastOf(s)
          .filter((h) => h.high_wh !== undefined)
          .map((h) => [h.start, [h.low_wh, h.high_wh]]),
      ),
      actual: new Map(
        (this._showToday ? s.today.attributes.actual || [] : []).map((h) => [h.start, h.energy_wh]),
      ),
    }));
    const max = Math.max(
      1,
      ...lookup.flatMap((l) => [
        ...l.forecast.values(),
        ...l.actual.values(),
        ...[...l.range.values()].map(([, high]) => high),
      ]),
    );
    const kwh = max >= 1000;
    const scale = kwh ? 1000 : 1;
    const frame = this._frame(container, {
      slots: hours.length,
      max: max / scale,
      unit: kwh ? "kWh" : "Wh",
      ariaLabel: `${t.forecast} / ${t.measured}`,
      // Keep the hours of both charts below each other.
      right: battery?.found && battery.loadToday ? 44 : 6,
    });
    const { root, x, y, slotW } = frame;

    // The likely range as an area behind everything else.
    for (const l of lookup) {
      const shown = hours.map((start, i) => [i, l.range.get(start)]).filter(([, range]) => range);
      if (!shown.length) continue;
      const edge = (side) => shown.map(([i, range]) => `${x(i) + slotW / 2},${y(range[side] / scale)}`);
      root.append(
        svg("polygon", { class: `range ${l.target}`, points: [...edge(1), ...edge(0).reverse()].join(" ") }),
      );
    }

    // Measured energy as translucent bars, the forecasts as lines on top.
    const withActual = lookup.filter((l) => l.actual.size);
    hours.forEach((start, i) => {
      this._bars(
        frame,
        i,
        withActual.map((l) => ({
          target: l.target,
          value: l.actual.has(start) ? l.actual.get(start) / scale : undefined,
        })),
        "measured",
      );
    });
    for (const l of lookup) {
      const points = hours
        .map((start, i) =>
          l.forecast.has(start) ? `${x(i) + slotW / 2},${y(l.forecast.get(start) / scale)}` : null,
        )
        .filter(Boolean);
      root.append(svg("polyline", { class: `line ${l.target}`, points: points.join(" ") }));
    }

    this._timeAxis(t, frame, hours);

    this._hover(container, frame, hours.length, (i) => {
      const start = hours[i];
      const { date, hour } = localParts(start);
      const rows = lookup
        .map((l) => {
          const name = lookup.length > 1 ? `${t[l.target]} ` : "";
          const forecast = l.forecast.get(start);
          const measured = l.actual.get(start);
          const range = l.range.get(start);
          return `
            <div><i class="dot ${l.target}"></i>${escapeHtml(name + t.forecast)}
              <b>${this._energy(forecast)}</b></div>
            ${
              range && range[1] > 0
                ? `<div class="indent">${escapeHtml(t.range)}
                    <b>${this._energy(range[0])} – ${this._energy(range[1])}</b></div>`
                : ""
            }
            ${
              measured === undefined
                ? ""
                : `<div><i class="dot ${l.target} measured"></i>${escapeHtml(name + t.measured)}
                    <b>${this._energy(measured)}</b></div>`
            }`;
        })
        .join("");
      return `
        <div class="tip-title">${escapeHtml(this._dateLabel(date, { weekday: "short" }))}
          ${hour}:00–${(hour + 1) % 24}:00</div>${rows}`;
    });
  }

  /** Hour labels, day boundaries and the current time of an hourly chart. */
  _timeAxis(t, frame, hours) {
    const { root, x, slotW, pad, plotH, height } = frame;
    const narrow = frame.width / hours.length < 8;
    let lastDate = null;
    hours.forEach((start, i) => {
      const { date, hour } = localParts(start);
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
    const current = hours.findIndex((start) => {
      const begin = Date.parse(start);
      return begin <= now && now < begin + HOUR_MS;
    });
    if (current >= 0) {
      const nowX = x(current) + ((now - Date.parse(hours[current])) / HOUR_MS) * slotW;
      root.append(
        svg("line", { class: "now", x1: nowX, x2: nowX, y1: pad.top, y2: pad.top + plotH }),
        svg("text", { class: "axis now-label", x: nowX, y: pad.top - 4, "text-anchor": "middle" }, t.now),
      );
    }
  }

  /**
   * State of charge on the hours of the energy chart. Both the simulation
   * and the measurement give the state at the end of an hour, so the line
   * runs through the slot ends; the measured bars fill their hour.
   */
  _drawBattery(t, series, battery) {
    const container = this.shadowRoot.querySelector(".chart.battery");
    if (!container) return;
    const hours = this._hours(series);
    if (!hours.length) return;
    const index = new Map(hours.map((start, i) => [start, i]));
    const forecast = (battery.next.attributes.forecast || []).filter((h) => index.has(h.start));
    const actual = (this._showToday ? battery.next.attributes.actual || [] : []).filter((h) =>
      index.has(h.start),
    );
    const frame = this._frame(container, {
      slots: hours.length,
      max: 100,
      unit: "%",
      ariaLabel: t.battery_soc,
      right: battery.loadToday ? 44 : 6,
    });
    const { root, x, y, slotW, pad, plotH } = frame;
    // Start line and range where the measurement ends.
    const last = actual[actual.length - 1];
    const joined = last && forecast.length && index.get(forecast[0].start) === index.get(last.start) + 1;
    const joint = joined ? [`${x(index.get(forecast[0].start))},${y(last.soc)}`] : [];
    const ranged = forecast.filter((h) => this._socRange(h) !== "");
    if (ranged.length) {
      const edge = (key) => ranged.map((h) => `${x(index.get(h.start) + 1)},${y(h[key])}`);
      root.append(
        svg("polygon", { class: "range battery", points: [...joint, ...edge("high_soc"), ...edge("low_soc").reverse()].join(" ") }),
      );
    }
    const barW = Math.max(1, slotW - 2);
    for (const h of actual) {
      const top = y(h.soc);
      root.append(
        svg("path", {
          class: "bar battery measured",
          d: barPath(x(index.get(h.start)) + 1, top, barW, pad.top + plotH - top),
        }),
      );
    }
    const points = [...joint, ...forecast.map((h) => `${x(index.get(h.start) + 1)},${y(h.soc)}`)];
    const load = new Map(
      (battery.loadToday ? this._forecastOf({ today: battery.loadToday, tomorrow: battery.loadTomorrow }) : [])
        .filter((h) => index.has(h.start))
        .map((h) => [h.start, h.energy_wh]),
    );
    if (load.size) this._drawLoad(frame, index, load);
    root.append(svg("polyline", { class: "line battery", points: points.join(" ") }));
    this._timeAxis(t, frame, hours);

    const forecastAt = new Map(forecast.map((h) => [h.start, h]));
    const actualAt = new Map(actual.map((h) => [h.start, h]));
    this._hover(container, frame, hours.length, (i) => {
      const start = hours[i];
      const planned = forecastAt.get(start);
      const measured = actualAt.get(start);
      if (!planned && !measured && !load.has(start)) return null;
      const { date, hour } = localParts(start);
      const end = `${(hour + 1) % 24}:00`;
      const flows = planned
        ? [
            [t.charge, planned.charge_wh],
            [t.discharge, planned.discharge_wh],
            [t.grid_import, planned.grid_import_wh],
            [t.grid_export, planned.grid_export_wh],
          ]
            .filter(([, wh]) => wh > 0)
            .map(([label, wh]) => `<div class="indent">${escapeHtml(label)} <b>${this._energy(wh)}</b></div>`)
            .join("")
        : "";
      return `
        <div class="tip-title">${escapeHtml(this._dateLabel(date, { weekday: "short" }))}
          ${hour}:00–${end}</div>
        ${
          measured
            ? `<div><i class="dot battery measured"></i>${escapeHtml(fill(t.battery_soc_at, { time: end }))}
                <b>${this._percent(measured.soc)}</b></div>`
            : ""
        }
        ${
          planned
            ? `<div><i class="dot battery"></i>${escapeHtml(t.forecast)} ${escapeHtml(end)}
                <b>${this._percent(planned.soc)}</b>${
                  this._socRange(planned) ? ` (${this._socRange(planned)})` : ""
                }</div>${flows}`
            : ""
        }
        ${
          load.has(start)
            ? `<div><i class="dot consumption"></i>${escapeHtml(`${t.consumption} ${t.forecast}`)}
                <b>${this._energy(load.get(start))}</b></div>`
            : ""
        }`;
    });
  }

  /** Hourly consumption with its own axis on the right of the battery chart. */
  _drawLoad(frame, index, load) {
    const { root, x, y, slotW, pad, width } = frame;
    const max = Math.max(1, ...load.values());
    const scale = max >= 1000 ? 1000 : 1;
    // Four steps, so that the labels share the grid lines of the percentages.
    const raw = max / scale / 4;
    const power = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 2.5, 5, 10].find((s) => s * power >= raw * 0.999) * power;
    const decimals = step < 1 ? 2 : step % 1 ? 1 : 0;
    const labelX = width - pad.right + 6;
    for (let i = 0; i <= 4; i += 1) {
      root.append(svg("text", { class: "axis", x: labelX, y: y(i * 25) + 4 }, this._format(i * step, decimals)));
    }
    root.append(svg("text", { class: "axis", x: labelX, y: 10 }, scale === 1000 ? "kWh" : "Wh"));
    const points = [...load].map(
      ([start, wh]) => `${x(index.get(start)) + slotW / 2},${y((wh / scale / (4 * step)) * 100)}`,
    );
    root.append(svg("polyline", { class: "line consumption", points: points.join(" ") }));
  }

  _drawAccuracy(t, series) {
    const container = this.shadowRoot.querySelector(".chart.accuracy");
    const rated = series
      .map((s) => ({ target: s.target, history: this._history(s.error) }))
      .filter((r) => r.history.length);
    if (!rated.length) return;
    // A fixed run of calendar days, so days without evaluation show as gaps.
    const days = this._config.days;
    const last = rated.map((r) => r.history[r.history.length - 1].date).sort().pop();
    const lastMs = Date.parse(`${last}T00:00:00Z`);
    const dates = Array.from({ length: days }, (_, i) =>
      new Date(lastMs - (days - 1 - i) * DAY_MS).toISOString().slice(0, 10),
    );
    const byDate = rated.map((r) => ({
      target: r.target,
      days: new Map(r.history.map((d) => [d.date, d])),
    }));
    const max = Math.max(10, ...rated.flatMap((r) => r.history.map((d) => d.wape_percent)));
    const frame = this._frame(container, { slots: days, max, unit: "%", ariaLabel: t.accuracy });
    const { root, x, slotW, height } = frame;
    const labelEvery = Math.ceil(days / Math.max(2, Math.floor(frame.width / 70)));

    dates.forEach((date, i) => {
      this._bars(
        frame,
        i,
        byDate.map((b) => ({ target: b.target, value: b.days.get(date)?.wape_percent })),
      );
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
      const date = dates[i];
      const rows = byDate
        .map((b) => {
          const day = b.days.get(date);
          if (!day) return "";
          const name = byDate.length > 1 ? `${t[b.target]}: ` : "";
          return `
            <div><i class="dot ${b.target}"></i>${escapeHtml(name + t.error)}
              <b>${this._percent(day.wape_percent)}</b></div>
            <div class="indent">${escapeHtml(t.forecast)} <b>${this._kwh(day.forecast_kwh)}</b>
              · ${escapeHtml(t.measured)} <b>${this._kwh(day.actual_kwh)}</b></div>
            <div class="indent">${escapeHtml(t.mae)} <b>${this._energy(day.mae_wh)}</b></div>`;
        })
        .join("");
      if (!rows.trim()) return null;
      return `
        <div class="tip-title">${escapeHtml(
          this._dateLabel(date, { weekday: "short", day: "numeric", month: "numeric" }),
        )}</div>${rows}`;
    });
  }
}

const STYLES = `
  :host {
    --aef-pv: #f47230;
    --aef-consumption: #257de0;
    --aef-battery: #00b894;
    display: block;
  }
  :host([dark]) {
    --aef-pv: #e76624;
    --aef-consumption: #338ced;
    --aef-battery: #00a888;
  }
  ha-card { padding: 16px; }
  .header { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
  .title { font-size: 1.25rem; font-weight: 500; color: var(--primary-text-color); }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .chip {
    font-size: 0.75rem; padding: 2px 10px; border-radius: 12px; cursor: help;
    color: var(--secondary-text-color); border: 1px solid var(--divider-color);
  }
  .figures { display: grid; grid-template-columns: repeat(auto-fit, minmax(96px, 1fr)); gap: 8px 12px; margin: 8px 0 4px; }
  .figures .label { font-size: 0.8rem; color: var(--secondary-text-color); }
  .figures .value { font-size: 1.25rem; font-weight: 500; color: var(--primary-text-color); line-height: 1.3; white-space: nowrap; }
  .figures .unit { font-size: 0.8rem; font-weight: 400; color: var(--secondary-text-color); margin-left: 3px; }
  .table { display: grid; gap: 4px 12px; align-items: start; margin: 16px 0 8px; }
  .table .label { font-size: 0.8rem; color: var(--secondary-text-color); }
  .table .value { font-size: 1.5rem; font-weight: 500; color: var(--primary-text-color); line-height: 1.3; white-space: nowrap; }
  .table .unit { font-size: 0.8rem; font-weight: 400; color: var(--secondary-text-color); margin-left: 3px; }
  .figures .sub, .table .sub { font-size: 0.75rem; color: var(--secondary-text-color); }
  .row-head { font-size: 0.85rem; color: var(--primary-text-color); padding-top: 0.45rem; white-space: nowrap; }
  .section-head { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 4px 12px; margin-top: 16px; }
  .section-title { font-size: 0.9rem; font-weight: 500; color: var(--primary-text-color); }
  .legend { display: flex; flex-wrap: wrap; gap: 12px; font-size: 0.8rem; color: var(--secondary-text-color); }
  .dot { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px; vertical-align: -1px; }
  .dot.pv { background: var(--aef-pv); }
  .dot.consumption { background: var(--aef-consumption); }
  .dot.battery { background: var(--aef-battery); }
  .dot.measured { opacity: 0.45; }
  .chart { position: relative; margin-top: 8px; touch-action: pan-y; }
  .chart svg { display: block; overflow: visible; }
  .grid { stroke: var(--divider-color); stroke-width: 1; }
  .day { stroke: var(--secondary-text-color); stroke-width: 1; opacity: 0.5; }
  .axis { fill: var(--secondary-text-color); font-size: 11px; font-family: inherit; }
  .axis.strong { fill: var(--primary-text-color); font-weight: 500; }
  .bar.pv { fill: var(--aef-pv); }
  .bar.consumption { fill: var(--aef-consumption); }
  .bar.battery { fill: var(--aef-battery); }
  .bar.measured { opacity: 0.45; }
  .range { opacity: 0.16; }
  .range.pv { fill: var(--aef-pv); }
  .range.battery { fill: var(--aef-battery); }
  .line { fill: none; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
  .line.pv { stroke: var(--aef-pv); }
  .line.consumption { stroke: var(--aef-consumption); }
  .line.battery { stroke: var(--aef-battery); }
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
  .tip .indent { padding-left: 16px; color: var(--secondary-text-color); }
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
