/* Comparing Crises standalone page. All data from ../data/crises.json;
   nothing hardcoded. Observable Plot visual language, shared with the
   main site. Charts use straight line segments throughout (the site's
   chart rules: never splines), square corners. */
import * as Plot from "https://cdn.jsdelivr.net/npm/@observablehq/plot@0.6.17/+esm";

/* ---------------- theme (same tokens as the main site) ---------------- */

const THEMES = {
  light: {
    ink: "#1b1a16", muted: "#75705f", faint: "#a8a294",
    grid: "#ece7d8", line: "#e9e4d6", missing: "#ece7d9",
    accent: "#1d4ed8", card: "#ffffff", tipBg: "#1b1a16", tipFg: "#faf9f6",
  },
  dark: {
    ink: "#ede7d6", muted: "#a2987f", faint: "#6f675a",
    grid: "#2b261c", line: "#2e2a20", missing: "#2b261c",
    accent: "#7aa2f7", card: "#1d1a13", tipBg: "#ede7d6", tipFg: "#14120d",
  },
};

let themeName = document.documentElement.dataset.theme || "light";
const T = () => THEMES[themeName];

/* One color per crisis, in peak order. The current episode is drawn
   dashed in the site's red; 1929 and 2007-09 get the two darkest
   blues so the deepest crashes are findable at a glance. The crisis
   table below the charts carries the same color chips, so the table
   is the legend. */
const CRISIS_COLORS = [
  "#8c8c8c", "#737373", "#525252", "#a3a380", "#6b7c8d",
  "#b2182b", "#d6604d", "#f4a582", "#7f1d1d", "#2166ac",
  "#4393c3", "#92c5de", "#1d4ed8", "#762a83", "#5e3c99",
  "#0c4a6e", "#b45309", "#b2182b",
];
const CURRENT_COLOR = "#b2182b";

/* ---------------- utils ---------------- */

const DATA = "../data/";
async function loadJSON(name) {
  const r = await fetch(DATA + name);
  if (!r.ok) throw new Error(`HTTP ${r.status} loading ${name}`);
  return r.json();
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function fmt(v, digits = 2) {
  if (v == null || !Number.isFinite(v)) return "n/a";
  return Number(v).toLocaleString("en-US", { maximumFractionDigits: digits });
}

function fmtSigned(v, digits = 1, suffix = "") {
  if (v == null || !Number.isFinite(v)) return "n/a";
  return `${v > 0 ? "+" : ""}${fmt(v, digits)}${suffix}`;
}

function cls(v) {
  if (v == null || !Number.isFinite(v) || v === 0) return "";
  return v > 0 ? "pos" : "neg";
}

function basePlot(opts) {
  return Plot.plot(Object.assign({
    style: {
      background: "transparent",
      color: T().ink,
      fontFamily: "Inter, -apple-system, sans-serif",
      fontSize: "12px",
      overflow: "visible",
    },
  }, opts));
}

function sourceHTML(s) {
  if (!s.source_url) return esc(s.source_name);
  return `<a href="${esc(s.source_url)}" target="_blank" rel="noopener">${esc(s.source_name)}</a>`;
}

/* Provenance line under a chart: source + link, definition,
   frequency, as-of — the site's per-chart provenance rule. */
function provenanceHTML(sources, series) {
  const parts = [];
  for (const s of sources.filter(s => s.series === series)) {
    parts.push(`${sourceHTML(s)} — ${esc(s.definition)} · ${esc(s.frequency)} · coverage ${esc(s.coverage)}${s.as_of ? ` · as of ${esc(s.as_of)}` : ""}`);
  }
  if (!parts.length) return "";
  return `<div class="pulse-def">${parts.join("<br>")}</div>`;
}

/* ---------------- window charts ---------------- */

/* Every chart on this page shares one x-axis: months from peak, 0 at
   the peak, negative before it, positive after. The peak is the
   origin of every chart: the run-up is to the left of 0, the fall
   and recovery to the right, on the same −120..+120 month range, so
   shapes are directly comparable across charts. The y-axis is
   percent change vs the peak value (0 at the peak) for every rebased
   series. */

/* Month ticks, shared by every chart on the page. */
const MONTH_TICKS = [-120, -90, -60, -30, 0, 30, 60, 90, 120];

/* One line per crisis over the shared offset axis (-120..+120 months).
   `get` reads one window series; nulls break the line (a series that
   had not started, or a window past the data edge, is never
   backfilled). The current episode is dashed. */
function windowChart(data, get, {
  width = 1020, height = 300, yLabel = null, yDomain = null,
  refLine = null, refLabel = null, pct = false,
} = {}) {
  const pts = [];
  for (const c of data.crises) {
    const w = data.windows[c.id];
    const color = c.status === "incomplete" ? CURRENT_COLOR
      : CRISIS_COLORS[data.crises.indexOf(c) % CRISIS_COLORS.length];
    for (let i = 0; i < w.months.length; i++) {
      const v = get(w, i);
      if (v == null || !Number.isFinite(v)) continue;
      pts.push({
        x: w.months[i], v, id: c.id, label: c.label,
        peak: c.peak.slice(0, 7), color,
        current: c.status === "incomplete",
      });
    }
  }
  if (!pts.length) return null;
  const marks = [
    Plot.ruleX([0], { stroke: T().faint, strokeDasharray: "3,3" }),
  ];
  if (refLine != null) {
    marks.push(Plot.ruleY([refLine], { stroke: T().faint, strokeDasharray: "3,3" }));
  }
  /* One line mark per crisis (literal stroke colors; Plot's
     strokeWidth / strokeDasharray are constants, not channels, so a
     shared mark cannot dash only the current episode). */
  for (const c of data.crises) {
    const own = pts.filter(d => d.id === c.id);
    if (!own.length) continue;
    const current = c.status === "incomplete";
    marks.push(Plot.line(own, {
      x: "x", y: "v",
      stroke: current ? CURRENT_COLOR
        : CRISIS_COLORS[data.crises.indexOf(c) % CRISIS_COLORS.length],
      strokeWidth: current ? 2.4 : 1.4,
      strokeDasharray: current ? "6,3" : null,
    }));
  }
  marks.push(
    Plot.tip(pts, Plot.pointer({
      x: "x", y: "v",
      title: d => `${d.peak} (${d.label})\nmonth ${d.x > 0 ? "+" : ""}${d.x}\n${pct ? fmtSigned(d.v, 1) + "%" : fmt(d.v)}${yLabel && !pct ? " " + yLabel : ""}`,
    })),
  );
  return basePlot({
    width, height,
    marginLeft: 64, marginRight: 20, marginTop: 14, marginBottom: 40,
    x: { label: "months from peak", domain: [-120, 120], grid: true, tickSize: 0, tickValues: MONTH_TICKS },
    y: { label: yLabel || null, grid: true, nice: true, domain: yDomain || undefined },
    marks,
  });
}

function macroChart(data, key, { yLabel, yDomain = null } = {}) {
  return windowChart(data, (w, i) => w[key][i], {
    yLabel, yDomain, height: 240,
  });
}

/* One chart, one quantity: one line per episode for a single series.
   (The old code plotted per-capita solid and the aggregate dashed in
   the same chart; each series now gets its own chart.) */
function gdpChart(episodes, windows, {
  series, yLabel, height = 300,
} = {}) {
  const pts = [];
  const colors = ["#1d4ed8", "#b45309", "#059669", "#7c3aed", "#be185d",
    "#0369a1", "#b2182b", "#6b7c8d", "#4393c3", "#762a83", "#d6604d", "#525252"];
  episodes.forEach((e, k) => {
    const w = windows[e.id];
    const color = colors[k % colors.length];
    const label = e.peak_quarter || String(e.peak_year);
    for (let i = 0; i < w.months.length; i++) {
      const v = w[series][i];
      if (v == null || !Number.isFinite(v)) continue;
      pts.push({ x: w.months[i], v, label, color });
    }
  });
  if (!pts.length) return null;
  const marks = [
    Plot.ruleX([0], { stroke: T().faint, strokeDasharray: "3,3" }),
    Plot.ruleY([0], { stroke: T().faint, strokeDasharray: "3,3" }),
  ];
  /* One line mark per episode (literal stroke colors). */
  episodes.forEach((e, k) => {
    const color = colors[k % colors.length];
    const label = e.peak_quarter || String(e.peak_year);
    const own = pts.filter(d => d.label === label);
    if (!own.length) return;
    marks.push(Plot.line(own, {
      x: "x", y: "v", stroke: color, strokeWidth: 1.8,
    }));
  });
  marks.push(
    Plot.tip(pts, Plot.pointer({
      x: "x", y: "v",
      title: d => `${d.label}\nmonth ${d.x > 0 ? "+" : ""}${d.x}\n${fmtSigned(d.v, 1)}%`,
    })),
  );
  return basePlot({
    width: 1020, height,
    marginLeft: 64, marginRight: 20, marginTop: 14, marginBottom: 40,
    x: { label: "months from peak", domain: [-120, 120], grid: true, tickSize: 0, tickValues: MONTH_TICKS },
    y: { label: yLabel || null, grid: true, nice: true },
    marks,
  });
}

/* ---------------- render ---------------- */

function renderFresh(data) {
  const el = document.getElementById("fresh");
  const m = data.meta || {};
  const cur = m.current_episode || {};
  el.innerHTML =
    `<div class="fresh-banner">Page last updated: <strong>${esc((m.built_at_utc || "").slice(0, 10))}</strong>` +
    ` · Data through: <strong>${esc(m.as_of || "")}</strong> (latest complete month)` +
    ` · Refresh cadence: <strong>Monthly</strong> (5th of the month).</div>` +
    (cur.peak ? `<p class="pulse-stamp">Latest high to date: <strong>${esc(cur.peak.slice(0, 7))}</strong>` +
      `, monthly-average price ${fmt(cur.peak_price)}` +
      (cur.cape_at_peak != null ? `, CAPE ${fmt(cur.cape_at_peak, 1)} at the peak` : "") +
      (cur.pe_at_peak != null ? `, trailing P/E ${fmt(cur.pe_at_peak, 1)}${cur.pe_at_peak_estimated ? " (publisher's estimate)" : ""}` : "") +
      ` — down ${fmt(cur.drawdown_pct_to_date, 2)}% to the latest complete month. ` +
      (cur.record_daily_close != null ? `Daily record close ${fmt(cur.record_daily_close)} on ${esc(cur.record_daily_close_date)}; ` : "") +
      (cur.low_since_peak_close != null ? `low since the peak ${fmt(cur.low_since_peak_close)} on ${esc(cur.low_since_peak_close_date)}; ` : "") +
      (cur.latest_daily_close != null ? `latest complete close ${fmt(cur.latest_daily_close)} on ${esc(cur.latest_daily_close_date)}. ` : "") +
      `Labelled "latest high to date", not a confirmed peak; no extrapolation.</p>` : "");
}

function renderRead(data) {
  document.getElementById("read").textContent = data.meta.rule;
}

function chartCard(title, blurb, fig, prov) {
  const card = document.createElement("div");
  card.className = "pulse-card";
  card.innerHTML = `
    <div class="pulse-head"><div><strong>${esc(title)}</strong></div></div>
    <p class="blurb">${blurb}</p>
    ${prov || ""}
    <div class="pulse-chart"></div>`;
  if (fig) card.querySelector(".pulse-chart").appendChild(fig);
  return card;
}

function renderMarket(data) {
  const host = document.getElementById("market");
  const src = data.meta.sources;
  /* One chart per quantity, each plotting all eighteen crises
     overlaid. Every chart shares the same x-axis (months from peak,
     −120 to +120, 0 at the peak) and the same y-axis meaning:
     percent change vs the peak value, 0 at the peak. */
  host.appendChild(chartCard(
    "Nominal S&P 500 — change vs peak (%)",
    "One line per crisis, months −120 to +120 around the peak month. " +
    "Every line's peak sits at month 0, the origin of every chart: " +
    "the run-up is to the left, the fall and recovery to the right. " +
    "The current episode (October 2026, latest high to date) is dashed. " +
    "Monthly-average prices; price-only, dividends not reinvested.",
    windowChart(data, (w, i) => w.nominal[i],
      { yLabel: "change vs peak (%)", refLine: 0, pct: true }),
    provenanceHTML(src, "price_nominal")));
  host.appendChild(chartCard(
    "Real S&P 500 — change vs peak (%)",
    "Nominal price divided by NSA CPI. Same scale as the nominal " +
    "chart above: percent change vs the peak value, 0 at the peak. " +
    "The October 2025 real price is missing — CPI was never published " +
    "that month — and is shown as a gap, not interpolated.",
    windowChart(data, (w, i) => w.real[i],
      { yLabel: "change vs peak (%)", refLine: 0, pct: true }),
    provenanceHTML(src, "cpi")));
  host.appendChild(chartCard(
    "Drawdown from peak — change vs peak (%)",
    "The fall from the episode peak price, in percent. The depth of " +
    "a crisis is the lowest point of its line; the width is how long " +
    "it stayed down. Same scale as the price charts: 0 at the peak.",
    windowChart(data, (w, i) => w.drawdown[i],
      { yLabel: "change vs peak (%)", refLine: 0, pct: true }),
    provenanceHTML(src, "price_nominal")));
  host.appendChild(chartCard(
    "CAPE — change vs peak (%)",
    "Shiller cyclically-adjusted P/E: price divided by the 10-year " +
    "average of inflation-adjusted earnings. This chart shows how far " +
    "CAPE moved from its value at each peak — the levels at the peak " +
    "are in the table below and the dot chart after it. November 2026 " +
    "CAPE had not been published in fetchable form at build time, so " +
    "the current episode's line ends in October. The 1872 peak has no " +
    "CAPE line: CAPE starts in 1881, so there is no peak value to " +
    "measure against.",
    windowChart(data, (w, i) => w.cape[i],
      { yLabel: "change vs peak (%)", refLine: 0, pct: true }),
    provenanceHTML(src, "cape")));
  host.appendChild(chartCard(
    "Trailing P/E — change vs peak (%)",
    "Price divided by trailing-12-month reported (GAAP) earnings. " +
    "As with CAPE, the chart shows the move from the P/E at each " +
    "peak; the levels at the peak are in the table below. October " +
    "and November 2026 are the publisher's estimates, flagged in " +
    "the data — the October 2026 peak P/E of 25.4 is an estimate, " +
    "not a published reading.",
    windowChart(data, (w, i) => w.pe[i],
      { yLabel: "change vs peak (%)", refLine: 0, pct: true }),
    provenanceHTML(src, "pe_trailing")));
  renderCapeAtPeak(data);
}

function renderCapeAtPeak(data) {
  const host = document.getElementById("cape-peak");
  const rows = data.crises
    .filter(c => c.cape_at_peak != null)
    .map(c => ({
      peak: c.peak.slice(0, 7), cape: c.cape_at_peak,
      current: c.status === "incomplete",
    }));
  const fig = basePlot({
    width: 1020, height: 340,
    marginLeft: 90, marginRight: 20, marginTop: 14, marginBottom: 40,
    x: { label: "CAPE at peak", grid: true, tickSize: 0 },
    y: { label: null, grid: false, tickSize: 0 },
    marks: [
      /* Two dot marks (literal fills; Plot's fill channel would map
         the color strings through its scale instead of using them). */
      Plot.dot(rows.filter(d => !d.current), {
        x: "cape", y: "peak", r: 5,
        fill: T().accent, stroke: T().card, strokeWidth: 1.5,
        sort: { y: "x", reverse: true },
        title: d => `${d.peak}\nCAPE at peak: ${fmt(d.cape, 2)}`,
      }),
      Plot.dot(rows.filter(d => d.current), {
        x: "cape", y: "peak", r: 7,
        fill: CURRENT_COLOR, stroke: T().card, strokeWidth: 1.5,
        sort: { y: "x", reverse: true },
        title: d => `${d.peak} (latest high)\nCAPE at peak: ${fmt(d.cape, 2)}`,
      }),
      Plot.text(rows, {
        x: "cape", y: "peak", text: d => fmt(d.cape, 1),
        dx: 14, textAnchor: "start", fontSize: 11, fill: T().muted,
        sort: { y: "x", reverse: true },
      }),
    ],
  });
  host.appendChild(chartCard(
    "CAPE at each peak — was the market expensive?",
    "One dot per crisis whose peak has a CAPE reading (CAPE starts " +
    "1881, so the 1872 peak has none). The October 2026 peak prints " +
    "40.60 — above every peak since 1929 except 2000.",
    fig, provenanceHTML(data.meta.sources, "cape")));
}

function renderMacro(data) {
  const host = document.getElementById("macro");
  host.appendChild(chartCard(
    "Unemployment around market peaks",
    "Civilian unemployment rate, percent. Nulls where the series had " +
    "not started (before 1948); never backfilled.",
    macroChart(data, "unrate", { yLabel: "unemployment rate (%)" }),
    provenanceHTML(data.meta.sources, "unrate")));
  host.appendChild(chartCard(
    "Federal funds rate around market peaks",
    "Effective federal funds rate, percent. Nulls before July 1954; " +
    "never backfilled.",
    macroChart(data, "fedfunds", { yLabel: "federal funds rate (%)" }),
    provenanceHTML(data.meta.sources, "fedfunds")));
  host.appendChild(chartCard(
    "CPI inflation around market peaks",
    "Year-on-year percent change in NSA CPI. Null where the October " +
    "2025 CPI was never published (it enters both the October 2025 " +
    "and October 2026 readings).",
    macroChart(data, "cpi_yoy", { yLabel: "CPI inflation, YoY (%)" }),
    provenanceHTML(data.meta.sources, "cpi")));
}

function crisisTable(data) {
  const el = document.getElementById("crisis-table");
  const rows = data.crises.map(c => {
    const color = c.status === "incomplete" ? CURRENT_COLOR
      : CRISIS_COLORS[data.crises.indexOf(c) % CRISIS_COLORS.length];
    const regain = c.regain_status === "regained"
      ? String(c.months_to_regain_peak)
      : c.regain_status === "not yet" ? "not yet" : "incomplete";
    return `<tr>
      <td><span class="swatch" style="background:${color}"></span><strong>${esc(c.peak.slice(0, 7))}</strong>${c.status === "incomplete" ? " <span class='state-pill state-on'>latest high</span>" : ""}</td>
      <td>${c.trough ? esc(c.trough.slice(0, 7)) : "—"}</td>
      <td class="num neg">${fmt(c.depth_pct, 2)}%</td>
      <td class="num">${c.months_to_trough != null ? c.months_to_trough : "—"}</td>
      <td class="num">${regain}</td>
      <td class="num">${c.cape_at_peak != null ? fmt(c.cape_at_peak, 2) : "n/a"}</td>
      <td class="num">${c.pe_at_peak != null ? fmt(c.pe_at_peak, 2) + (c.pe_at_peak_estimated ? " *" : "") : "n/a"}</td>
      <td>${esc(c.context)}</td>
    </tr>`;
  }).join("");
  el.innerHTML = `<table class="pulse-table">
    <thead><tr><th>Peak</th><th>Trough</th><th class="num">Depth</th>
    <th class="num">Months to trough</th><th class="num">Months to regain peak</th>
    <th class="num">CAPE at peak</th><th class="num">P/E at peak</th><th>Context</th></tr></thead>
    <tbody>${rows}</tbody></table>
    <p class="blurb">* P/E at peak is the publisher's estimate. Depth is the
    peak-to-trough fall in the monthly-average nominal price. "Months to
    regain peak" counts to the first month whose price is at or above the
    peak price. The color chip is the crisis's line color in the charts above.</p>`;
}

function renderGdpBea(data) {
  const host = document.getElementById("gdp-bea");
  const g = data.gdp_episodes;
  host.appendChild(chartCard(
    "Real GDP per capita — change vs peak (%)",
    "NBER recessions since 1948. Quarterly observations, plotted at " +
    "their month offsets from the peak quarter (−120 to +120 months, " +
    "3 months apart); every line's peak sits at month 0. Per capita " +
    "is the better welfare read — a growing population can lift " +
    "aggregate GDP while the average person's output falls. Real GDP " +
    "per capita is computed (GDPC1 × 1e9 / population, population from " +
    "MeasuringWorth interpolated to quarters), because the FRED " +
    "per-capita series' fredgraph CSV 404s.",
    gdpChart(g.episodes, g.windows, {
      series: "gdpc1_pc",
      yLabel: "change vs peak (%)",
    }),
    provenanceHTML(g.meta.sources, "gdpc1")));
  host.appendChild(chartCard(
    "Real GDP (aggregate) — change vs peak (%)",
    "The same twelve recessions, aggregate real GDP rather than per " +
    "capita — its own chart, on the same months-from-peak axis and " +
    "the same percent-change scale, so the two read side by side " +
    "without sharing a chart.",
    gdpChart(g.episodes, g.windows, {
      series: "gdpc1",
      yLabel: "change vs peak (%)",
    }),
    provenanceHTML(g.meta.sources, "gdpc1")));
  const rows = g.episodes.map(e => `<tr>
    <td><strong>${esc(e.peak_quarter)}</strong></td>
    <td>${esc(e.trough_quarter)}</td>
    <td class="num neg">${fmt(e.depth_pct_pc, 2)}%</td>
    <td class="num">${e.quarters_to_trough}</td>
    <td class="num">${e.quarters_to_regain_peak != null ? e.quarters_to_regain_peak : "not yet"}</td>
  </tr>`).join("");
  const div = document.createElement("div");
  div.innerHTML = `<table class="pulse-table">
    <thead><tr><th>Peak quarter</th><th>Trough quarter</th>
    <th class="num">Depth (real GDP per capita)</th>
    <th class="num">Quarters to trough</th><th class="num">Quarters to regain peak</th></tr></thead>
    <tbody>${rows}</tbody></table>
    <p class="blurb">Depth is the peak-to-trough fall in real GDP per capita.
    The 2001 recession barely dented real GDP per capita (−0.24%); 2020
    (−7.97%) is the COVID quarter. ${esc(g.meta.current_episode || "")}</p>`;
  host.appendChild(div);
}

function renderGdpHist(data) {
  const host = document.getElementById("gdp-hist");
  const g = data.gdp_historical;
  host.appendChild(chartCard(
    "Maddison GDP per capita — change vs peak (%)",
    "NBER recessions before 1947, annual data. Yearly observations, " +
    "plotted at their month offsets from the peak year (−120 to +120 " +
    "months, 12 months apart); every line's peak sits at month 0. " +
    esc(g.meta.break_note || ""),
    gdpChart(g.episodes, g.windows, {
      series: "gdppc",
      yLabel: "change vs peak (%)",
    }),
    provenanceHTML(g.meta.sources, "gdppc")));
  host.appendChild(chartCard(
    "MeasuringWorth real GDP (aggregate) — change vs peak (%)",
    "The MeasuringWorth aggregate as a cross-check on the Maddison " +
    "per-capita chart above — its own chart, on the same " +
    "months-from-peak axis and the same percent-change scale, not a " +
    "second line on the same chart.",
    gdpChart(g.episodes, g.windows, {
      series: "mw_real_gdp",
      yLabel: "change vs peak (%)",
    }),
    provenanceHTML(g.meta.sources, "gdppc")));
  const rows = g.episodes.map(e => `<tr>
    <td><strong>${esc(String(e.peak_year))}</strong></td>
    <td>${esc(String(e.trough_year))}</td>
    <td class="num ${cls(-e.depth_pct_pc)}">${e.depth_pct_pc != null ? fmt(e.depth_pct_pc, 2) + "%" : "n/a"}</td>
    <td class="num">${e.years_to_regain_peak != null ? e.years_to_regain_peak : "not yet"}</td>
    <td>${esc(e.context)} ${esc(e.note || "")}</td>
  </tr>`).join("");
  const div = document.createElement("div");
  div.innerHTML = `<table class="pulse-table">
    <thead><tr><th>Peak year</th><th>Trough year</th>
    <th class="num">Depth (GDP per capita)</th>
    <th class="num">Years to regain peak</th><th>Context and the annual-data caveat</th></tr></thead>
    <tbody>${rows}</tbody></table>
    <p class="blurb">Depth is the change in calendar-year GDP per capita from
    peak year to trough year. It understates intra-year depth: in seven
    episodes the trough-year value is above the peak-year value (a negative
    depth), because calendar-year averaging includes the recovery. 1945 is
    degenerate — peak and trough fall in the same calendar year, so its
    annual depth is 0.0 by construction. These are historical estimates, not
    BEA accounts.</p>`;
  host.appendChild(div);
}

function renderMisses(data) {
  const el = document.getElementById("misses");
  const rows = (data.meta.rule_misses || []).map(m => `<tr>
    <td><strong>${esc(m.label)}</strong></td>
    <td class="num neg">${fmt(m.monthly_avg_fall_pct, 1)}%</td>
    <td>${esc(m.note)}</td>
  </tr>`).join("");
  el.innerHTML = `<table class="pulse-table">
    <thead><tr><th>Episode</th><th class="num">Monthly-average fall</th><th>Why it misses</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

function renderUnverified(data) {
  const el = document.getElementById("unverified");
  const items = (data.meta.unverified || [])
    .map(u => `<li>${esc(u)}</li>`).join("");
  el.innerHTML = `<ul>${items}</ul>`;
}

async function boot() {
  const data = await loadJSON("crises.json");
  renderFresh(data);
  renderRead(data);
  renderMarket(data);
  renderMacro(data);
  crisisTable(data);
  renderGdpBea(data);
  renderGdpHist(data);
  renderMisses(data);
  renderUnverified(data);
  window.__crisesBooted = true;
}

function fail(e) {
  console.error(e);
  const el = document.getElementById("read");
  if (el) el.textContent = `Could not load crises data: ${e.message}`;
}

document.getElementById("theme-toggle").addEventListener("click", () => {
  themeName = themeName === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = themeName;
  try { localStorage.setItem("frb-heat-theme", themeName); } catch (e) {}
  if (window.__crisesBooted) {
    for (const id of ["market", "cape-peak", "macro", "gdp-bea", "gdp-hist"]) {
      document.getElementById(id).innerHTML = "";
    }
    boot().catch(fail);
  }
});

boot().catch(fail);
