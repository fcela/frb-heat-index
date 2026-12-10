/* Comparing Crises standalone page. All data from ../data/crises.json;
   nothing hardcoded. Observable Plot visual language, shared with the
   main site. Charts use straight line segments throughout (the site's
   chart rules: never splines), square corners.

   The charts plot seven representative episodes — the known crises,
   peaks determined from the data — on months-from-peak axes, −36 to
   +36, every series as percent change vs its peak (0 at the peak).
   The full eighteen-crisis table stays below the charts. */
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

/* One color per representative episode, in peak order. The current
   episode is navy and dashed, as in the reference chart; the
   financial crisis is rust and dot-com teal. The crisis table below
   the charts carries the same color chips for the seven charted
   episodes, so the table is the legend. */
const REP_COLORS = {
  r1929: "#374151", r1973: "#b45309", r1987: "#059669",
  r2000: "#0f766e", r2007: "#c2410c", r2020: "#7c3aed",
  r2026: "#1d4ed8",
};
const CURRENT_COLOR = "#1d4ed8";
/* Table rows that are not charted episodes get a neutral chip. */
const UNCHARTED_COLOR = "#9ca3af";
/* Monthly peak month of each representative episode's table row
   (the old monthly-average peak; the 2020 episode has no table row —
   it misses the 20% rule on monthly averages). */
const REP_TABLE_MONTH = {
  r1929: "1929-09", r1973: "1973-01", r1987: "1987-08",
  r2000: "2000-08", r2007: "2007-10", r2026: "2026-10",
};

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
   frequency, as-of — the site's per-chart provenance rule. `series`
   is one series id or a list of them. */
function provenanceHTML(sources, series) {
  const wanted = Array.isArray(series) ? series : [series];
  const parts = [];
  for (const s of sources.filter(s => wanted.includes(s.series))) {
    parts.push(`${sourceHTML(s)} — ${esc(s.definition)} · ${esc(s.frequency)} · coverage ${esc(s.coverage)}${s.as_of ? ` · as of ${esc(s.as_of)}` : ""}`);
  }
  if (!parts.length) return "";
  return `<div class="pulse-def">${parts.join("<br>")}</div>`;
}

const MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function addMonths(dateStr, k) {
  const [y, m] = dateStr.split("-").map(Number);
  const total = (y * 12 + (m - 1)) + k;
  return `${Math.floor(total / 12)}-${String(total % 12 + 1).padStart(2, "0")}-01`;
}

function monthLabel(dateStr) {
  const [y, m] = dateStr.split("-").map(Number);
  return `${MONTHS_SHORT[m - 1]} ${y}`;
}

function shortDate(dateStr) {
  const [y, m, d] = dateStr.split("-").map(Number);
  return `${MONTHS_SHORT[m - 1]} ${d}`;
}

/* ---------------- representative-episode charts ---------------- */

/* Every chart on this page shares one x-axis: months from peak, 0 at
   the peak, negative before it, positive after. The window is −36 to
   +36 months on every chart, so shapes are directly comparable. The
   y-axis is percent change vs the peak value (0 at the peak) for
   every rebased series. */

/* Month ticks, shared by every chart on the page. */
const MONTH_TICKS = [-36, -30, -24, -18, -12, -6, 0, 6, 12, 18, 24, 30, 36];

/* Legend above the charts: one swatch per episode with its label
   and peak date. The current episode's swatch is dashed, matching
   its line. `eps` defaults to all seven episodes. */
function repLegend(data, eps) {
  const list = eps || data.representative.episodes;
  const items = list.map(ep => {
    const color = REP_COLORS[ep.id];
    const dashed = ep.status === "incomplete";
    const swatch = `<span style="display:inline-block;width:1.6rem;border-top:3px ${dashed ? "dashed" : "solid"} ${color};vertical-align:middle;margin-right:0.35rem"></span>`;
    return `<span style="white-space:nowrap;margin-right:1.1rem">${swatch}<strong>${esc(ep.label)}</strong> <span style="color:var(--muted, #75705f)">${esc(ep.peak_date)}</span></span>`;
  }).join("");
  return `<p class="blurb" style="margin-bottom:0.4rem">${items}</p>`;
}

/* Value annotations for completed episodes: the trough (lowest
   point after the peak, labelled with its percent change vs peak)
   where the series fell below the peak inside the window; the value
   at the last plotted point where it never did (e.g. GDP in 1987,
   which kept growing — a trough label there would be a lie). The
   current episode is never annotated here; it gets the callout.
   Labels that would collide (two troughs close together in both x
   and y, e.g. 1987 and 2020 near −34%) are flipped to opposite
   sides of their dots. */
function valueAnnotations(pts, episodes) {
  const out = [];
  for (const ep of episodes) {
    if (ep.status !== "complete") continue;
    const own = pts.filter(d => d.ep === ep.id);
    if (!own.length) continue;
    const after = own.filter(d => d.x > 0);
    if (!after.length) continue;
    const m = after.reduce((a, b) => (b.v < a.v ? b : a));
    if (m.v < 0) {
      out.push({ x: m.x, v: m.v, label: `${fmtSigned(m.v, 1)}%`,
        color: REP_COLORS[ep.id], dy: 15 });
    } else {
      const last = own[own.length - 1];
      out.push({ x: last.x, v: last.v, label: `${fmtSigned(last.v, 1)}%`,
        color: REP_COLORS[ep.id], dy: 15 });
    }
  }
  out.sort((a, b) => a.x - b.x);
  for (let i = 1; i < out.length; i++) {
    if (Math.abs(out[i].x - out[i - 1].x) < 4
        && Math.abs(out[i].v - out[i - 1].v) < 6) {
      out[i].dy = -15;
    }
  }
  return out;
}

/* One chart, one quantity: seven lines, one per representative
   episode, over the shared −36..+36 months-from-peak axis.
   `get` reads one window series as [x, value] pairs per episode
   (nulls break the line — never backfilled). `callout` is a
   function (lastPoint, episode) -> label for the current episode's
   latest-value callout, or null for none. `annotate` is true by
   default (trough or end-of-window value per episode) and false
   for level charts, where a trough label means nothing. */
function repChart(data, get, {
  width = 1020, height = 300, yLabel = null, yDomain = null,
  callout = null, annotate = true, pct = true,
} = {}) {
  const eps = data.representative.episodes;
  const pts = [];
  for (const ep of eps) {
    const pairs = get(data.representative.windows[ep.id], ep);
    for (const [x, v] of pairs) {
      if (v == null || !Number.isFinite(v)) continue;
      pts.push({ x, v, ep: ep.id, label: ep.label,
        peak: ep.peak_date, color: REP_COLORS[ep.id],
        current: ep.status === "incomplete" });
    }
  }
  if (!pts.length) return null;
  const annotations = annotate ? valueAnnotations(pts, eps) : [];
  let call = null;
  if (callout) {
    const cur = eps.find(e => e.status === "incomplete");
    const own = pts.filter(d => d.ep === (cur && cur.id));
    if (cur && own.length) {
      const last = own[own.length - 1];
      call = { x: last.x, v: last.v, label: callout(last, cur),
        color: CURRENT_COLOR };
    }
  }
  const marks = [
    Plot.ruleX([0], { stroke: T().faint, strokeDasharray: "3,3" }),
    Plot.ruleY([0], { stroke: T().faint, strokeDasharray: "3,3" }),
    Plot.text(["Peak"], {
      /* frameAnchor "top" centres the label on the frame, which is
         the peak line: the x-domain is symmetric around 0, so the
         frame centre and month 0 coincide. */
      frameAnchor: "top", dx: 6, textAnchor: "start",
      fontSize: 11, fill: T().muted,
    }),
  ];
  /* One line mark per episode (literal stroke colors; Plot's
     strokeWidth / strokeDasharray are constants, not channels, so a
     shared mark cannot dash only the current episode). */
  for (const ep of eps) {
    const own = pts.filter(d => d.ep === ep.id);
    if (!own.length) continue;
    const current = ep.status === "incomplete";
    marks.push(Plot.line(own, {
      x: "x", y: "v",
      stroke: REP_COLORS[ep.id],
      strokeWidth: current ? 2.4 : 1.6,
      strokeDasharray: current ? "6,3" : null,
    }));
  }
  if (annotations.length) {
    marks.push(Plot.dot(annotations, {
      x: "x", y: "v", r: 3.5, fill: d => d.color,
      stroke: T().card, strokeWidth: 1.5,
    }));
    marks.push(Plot.text(annotations, {
      x: "x", y: "v", text: d => d.label, dy: d => d.dy,
      fontSize: 12, fontWeight: 600, fill: d => d.color,
    }));
  }
  if (call) {
    marks.push(Plot.dot([call], {
      x: "x", y: "v", r: 4, fill: call.color,
      stroke: T().card, strokeWidth: 1.5,
    }));
    marks.push(Plot.text([call], {
      x: "x", y: "v", text: d => d.label, dx: 10, dy: -8,
      textAnchor: "start", fontSize: 12, fontWeight: 600,
      fill: call.color,
    }));
  }
  marks.push(
    Plot.tip(pts, Plot.pointer({
      x: "x", y: "v",
      title: d => `${d.label} (${d.peak})\nmonth ${d.x > 0 ? "+" : ""}${d.x}\n${pct ? fmtSigned(d.v, 1) + "%" : fmt(d.v)}${yLabel && !pct ? " " + yLabel : ""}`,
    })),
  );
  return basePlot({
    width, height,
    marginLeft: 64, marginRight: 20, marginTop: 14, marginBottom: 40,
    x: { label: "Months from peak", domain: [-36, 36], grid: true, tickSize: 0, tickValues: MONTH_TICKS },
    y: { label: yLabel || null, grid: true, nice: true, domain: yDomain || undefined },
    marks,
  });
}

/* ---------------- render ---------------- */

function renderFresh(data) {
  const el = document.getElementById("fresh");
  const m = data.meta || {};
  const cur = m.current_episode || {};
  const repCur = (data.representative.episodes || [])
    .find(e => e.status === "incomplete");
  el.innerHTML =
    `<div class="fresh-banner">Page last updated: <strong>${esc((m.built_at_utc || "").slice(0, 10))}</strong>` +
    ` · Monthly series through: <strong>${esc(m.as_of || "")}</strong>` +
    (m.daily_as_of ? ` · Daily closes through: <strong>${esc(m.daily_as_of)}</strong>` : "") +
    ` · Refresh cadence: <strong>Daily</strong> (08:00 UTC).</div>` +
    (cur.peak ? `<p class="pulse-stamp">Latest high to date: <strong>${esc(cur.peak.slice(0, 7))}</strong>` +
      `, monthly-average price ${fmt(cur.peak_price)}` +
      (cur.cape_at_peak != null ? `, CAPE ${fmt(cur.cape_at_peak, 1)} at the peak` : "") +
      (cur.pe_at_peak != null ? `, trailing P/E ${fmt(cur.pe_at_peak, 1)}${cur.pe_at_peak_estimated ? " (publisher's estimate)" : ""}` : "") +
      ` — down ${fmt(cur.drawdown_pct_to_date, 2)}% to the latest complete month. ` +
      (cur.record_daily_close != null ? `Daily record close ${fmt(cur.record_daily_close)} on ${esc(cur.record_daily_close_date)}; ` : "") +
      (cur.low_since_peak_close != null ? `low since the peak ${fmt(cur.low_since_peak_close)} on ${esc(cur.low_since_peak_close_date)}; ` : "") +
      (cur.latest_daily_close != null ? `latest complete close ${fmt(cur.latest_daily_close)} on ${esc(cur.latest_daily_close_date)}` +
        (repCur ? ` (${fmtSigned((cur.latest_daily_close / repCur.peak_close - 1) * 100, 1)}% vs the peak)` : "") + `. ` : "") +
      `Labelled "latest high to date", not a confirmed peak; no extrapolation. ` +
      `This is the line to watch if the AI buildout unwinds — the only episode still in progress, with no trough and no recovery yet.</p>` : "");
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

/* Daily chart callout: "Dec 9 · −7.2%" from the bundle's
   current-episode daily facts (recomputed at every build, never
   hardcoded). */
function dailyCallout(data) {
  const cur = data.meta.current_episode || {};
  if (cur.latest_daily_close == null || cur.record_daily_close == null) {
    return null;
  }
  const pct = (cur.latest_daily_close / cur.record_daily_close - 1) * 100;
  return () => `${shortDate(cur.latest_daily_close_date)} · ${fmtSigned(pct, 1)}%`;
}

/* Monthly/macro chart callout: "Nov 2026 · −4.4%" from the current
   episode's last plotted point and the peak month it is measured
   from. `peakMonthOf` maps an episode to its peak month for this
   series. */
function monthlyCallout(peakMonthOf) {
  return (last, ep) => {
    const pm = peakMonthOf(ep);
    const when = pm ? monthLabel(addMonths(pm, Math.round(last.x))) : "";
    return `${when} · ${fmtSigned(last.v, 1)}%`;
  };
}

function renderMarket(data) {
  const host = document.getElementById("market");
  const src = data.meta.sources;
  host.innerHTML = repLegend(data);
  /* One chart per quantity, each plotting the seven representative
     episodes overlaid. Every chart shares the same x-axis (months
     from peak, −36 to +36, 0 at the peak) and the same y-axis
     meaning: percent change vs the peak value, 0 at the peak. */
  host.appendChild(chartCard(
    "Nominal S&P 500 — change vs peak (%)",
    "Daily closing prices, one line per representative episode, " +
    "months −36 to +36 around the daily peak. Every line's peak sits " +
    "at month 0, the origin of every chart: the run-up is to the " +
    "left, the fall and recovery to the right. The trough of each " +
    "completed episode is labelled. The current episode (October 6, " +
    "2026, latest high to date) is dashed navy. Price-only, dividends " +
    "not reinvested; before 1957 the series is the S&P composite.",
    repChart(data, (w) => w.daily.months.map((x, i) => [x, w.daily.nominal[i]]),
      { yLabel: "change vs peak (%)", callout: dailyCallout(data) }),
    provenanceHTML(src, "price_daily")));
  host.appendChild(chartCard(
    "Real S&P 500 — change vs peak (%)",
    "Nominal price divided by NSA CPI, monthly. Each line is measured " +
    "from that episode's own real-price peak month (the maximum real " +
    "price over the 12 months ending at the daily-peak month) — for " +
    "2000 that is December 1999, for the current episode August 2026. " +
    "The October 2025 real price is missing — CPI was never published " +
    "that month — and is shown as a gap, not interpolated.",
    repChart(data, (w, ep) => w.monthly.months.map((x, i) => [x, w.monthly.real[i]]),
      { yLabel: "change vs peak (%)",
        callout: monthlyCallout(ep => ep.monthly_peak_months.real) }),
    provenanceHTML(src, ["price_nominal", "cpi"])));
  host.appendChild(chartCard(
    "CAPE — change vs peak (%)",
    "Shiller cyclically-adjusted P/E: price divided by the 10-year " +
    "average of inflation-adjusted earnings. Each line is measured " +
    "from that episode's own CAPE peak month — for 2000 that is " +
    "December 1999 (44.20), for 2007 May 2007 (27.55), for the current " +
    "episode August 2026 (41.00). The levels at the peak are in the " +
    "table below and the dot chart after it. November 2026 CAPE had " +
    "not been published in fetchable form at build time, so the " +
    "current episode's line ends in October.",
    repChart(data, (w) => w.monthly.months.map((x, i) => [x, w.monthly.cape[i]]),
      { yLabel: "change vs peak (%)",
        callout: monthlyCallout(ep => ep.monthly_peak_months.cape) }),
    provenanceHTML(src, "cape")));
  host.appendChild(chartCard(
    "Trailing P/E — change vs peak (%)",
    "Price divided by trailing-12-month reported (GAAP) earnings. " +
    "Each line is measured from that episode's own P/E peak month — " +
    "for 2000 that is April 1999 (34.00), for the current episode " +
    "December 2025 (28.48). October and November 2026 are the " +
    "publisher's estimates, flagged in the data — the October 2026 " +
    "peak P/E of 25.4 is an estimate, not a published reading. Note " +
    "the 2007 line rises after its peak: earnings collapsed faster " +
    "than prices, so P/E went up while the market fell.",
    repChart(data, (w) => w.monthly.months.map((x, i) => [x, w.monthly.pe[i]]),
      { yLabel: "change vs peak (%)",
        callout: monthlyCallout(ep => ep.monthly_peak_months.pe) }),
    provenanceHTML(src, "pe_trailing")));
  renderCapeAtPeak(data);
}

function renderCapeAtPeak(data) {
  const host = document.getElementById("cape-peak");
  /* Levels: the CAPE value at each episode's own CAPE peak month,
     carried on the episode rows by the builder as
     cape_at_peak_month (the monthly series itself is not in the
     bundle, and the window value at month 0 is 0 by construction). */
  const withLevels = data.representative.episodes
    .map(ep => ({
      peak: ep.label, cape: ep.cape_at_peak_month,
      current: ep.status === "incomplete",
      date: ep.monthly_peak_months.cape,
    }))
    .filter(d => d.cape != null);
  const fig = basePlot({
    width: 1020, height: 340,
    marginLeft: 90, marginRight: 20, marginTop: 14, marginBottom: 40,
    x: { label: "CAPE at peak", grid: true, tickSize: 0 },
    y: { label: null, grid: false, tickSize: 0 },
    marks: [
      Plot.dot(withLevels.filter(d => !d.current), {
        x: "cape", y: "peak", r: 5,
        fill: T().accent, stroke: T().card, strokeWidth: 1.5,
        sort: { y: "x", reverse: true },
        title: d => `${d.peak} (${d.date})\nCAPE at peak: ${fmt(d.cape, 2)}`,
      }),
      Plot.dot(withLevels.filter(d => d.current), {
        x: "cape", y: "peak", r: 7,
        fill: CURRENT_COLOR, stroke: T().card, strokeWidth: 1.5,
        sort: { y: "x", reverse: true },
        title: d => `${d.peak} (${d.date}, latest high)\nCAPE at peak: ${fmt(d.cape, 2)}`,
      }),
      Plot.text(withLevels, {
        x: "cape", y: "peak", text: d => fmt(d.cape, 1),
        dx: 14, textAnchor: "start", fontSize: 11, fill: T().muted,
        sort: { y: "x", reverse: true },
      }),
    ],
  });
  host.appendChild(chartCard(
    "CAPE at each peak — was the market expensive?",
    "One dot per representative episode, at its own CAPE peak month. " +
    "The current episode prints 41.00 (August 2026) — above every " +
    "peak since 1929 except 2000 (44.20, December 1999). The full " +
    "eighteen-crisis levels are in the table below.",
    fig, provenanceHTML(data.meta.sources, "cape")));
}

function renderMacro(data) {
  const host = document.getElementById("macro");
  host.innerHTML = repLegend(data);
  const peakMonthOf = ep => ep.peak_date.slice(0, 7) + "-01";
  host.appendChild(chartCard(
    "Unemployment around market peaks",
    "Civilian unemployment rate, percent, in the same ±36-month " +
    "windows around each market peak. The 1929 line is missing — the " +
    "series starts in 1948. Nulls where the series had not started; " +
    "never backfilled.",
    repChart(data, (w) => w.macro.months.map((x, i) => [x, w.macro.unrate[i]]),
      { yLabel: "unemployment rate (%)", pct: false, annotate: false,
        callout: (last, ep) => {
          const when = monthLabel(addMonths(peakMonthOf(ep), Math.round(last.x)));
          return `${when} · ${fmt(last.v, 1)}%`;
        } }),
    provenanceHTML(data.meta.sources, "unrate")));
  host.appendChild(chartCard(
    "Federal funds rate around market peaks",
    "Effective federal funds rate, percent. The 1929 line is missing — " +
    "the series starts in July 1954, after 1929's whole window. Nulls " +
    "where the series had not started; never backfilled.",
    repChart(data, (w) => w.macro.months.map((x, i) => [x, w.macro.fedfunds[i]]),
      { yLabel: "federal funds rate (%)", pct: false, annotate: false,
        callout: (last, ep) => {
          const when = monthLabel(addMonths(peakMonthOf(ep), Math.round(last.x)));
          return `${when} · ${fmt(last.v, 2)}%`;
        } }),
    provenanceHTML(data.meta.sources, "fedfunds")));
  host.appendChild(chartCard(
    "CPI inflation around market peaks",
    "Year-on-year percent change in NSA CPI. Null where the October " +
    "2025 CPI was never published (it enters both the October 2025 " +
    "and October 2026 readings).",
    repChart(data, (w) => w.macro.months.map((x, i) => [x, w.macro.cpi_yoy[i]]),
      { yLabel: "CPI inflation, YoY (%)", pct: false, annotate: false,
        callout: (last, ep) => {
          const when = monthLabel(addMonths(peakMonthOf(ep), Math.round(last.x)));
          return `${when} · ${fmt(last.v, 1)}%`;
        } }),
    provenanceHTML(data.meta.sources, "cpi")));
}

function crisisTable(data) {
  const el = document.getElementById("crisis-table");
  const repByMonth = {};
  for (const [id, month] of Object.entries(REP_TABLE_MONTH)) {
    repByMonth[month] = REP_COLORS[id];
  }
  const rows = data.crises.map(c => {
    const color = c.status === "incomplete" ? CURRENT_COLOR
      : (repByMonth[c.peak.slice(0, 7)] || UNCHARTED_COLOR);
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
    peak price. The color chip marks the seven charted episodes in their
    chart colors; the other rows are grey. The 2020 (COVID) episode has
    no row here — it misses the 20% rule on monthly averages — but it is
    plotted in the charts above from daily closes.</p>`;
}

function renderGdpBea(data) {
  const host = document.getElementById("gdp-bea");
  const g = data.gdp_episodes;
  const rep = data.representative;
  const beaEps = rep.episodes.filter(ep => rep.windows[ep.id].gdp.panel === "bea");
  host.innerHTML = repLegend(data, beaEps);
  const qtrLabel = (ep, last) => {
    const [y, q] = ep.gdp_peak_quarter.split("-Q").map(Number);
    const total = (y * 4 + (q - 1)) + Math.round(last.x / 3);
    const when = `${Math.floor(total / 4)}-Q${total % 4 + 1}`;
    /* The current episode's latest GDP reading is the peak quarter
       itself (2026-Q4 is not published yet), so its value is 0.0 by
       construction — "at peak" reads honestly, "+0.0%" reads like a
       bug. */
    const what = last.v === 0 ? "at peak" : `${fmtSigned(last.v, 1)}%`;
    return `${when} · ${what}`;
  };
  host.appendChild(chartCard(
    "Real GDP per capita — change vs peak (%)",
    "The six representative episodes with BEA data, quarterly " +
    "observations plotted at their month offsets from the peak " +
    "quarter (−36 to +36 months, 3 months apart). The peak quarter " +
    "is the NBER peak quarter where the episode has a recession " +
    "near the market peak — 1973-Q4, 2001-Q1, 2007-Q4, 2020-Q1 — " +
    "and the quarter containing the market peak where it has none " +
    "(1987-Q3; for the current episode the latest published quarter, " +
    "2026-Q3, because 2026-Q4 GDP is not yet published). So the 2000 " +
    "line is centred a year after " +
    "its market peak: the market peaked in March 2000, the business " +
    "cycle in March 2001. Per capita is the better welfare read — a " +
    "growing population can lift aggregate GDP while the average " +
    "person's output falls. Real GDP per capita is computed (GDPC1 " +
    "× 1e9 / population, population from MeasuringWorth interpolated " +
    "to quarters), because the FRED per-capita series' fredgraph CSV " +
    "404s. Episodes whose GDP never fell inside the window are " +
    "labelled with their value at the end of the window instead of " +
    "a trough.",
    repChart(data, (w) => (w.gdp.gdpc1_pc || []).map((v, i) => [w.gdp.months[i], v]),
      { yLabel: "change vs peak (%)",
        callout: (last, ep) => qtrLabel(ep, last) }),
    provenanceHTML(g.meta.sources, "gdpc1")));
  host.appendChild(chartCard(
    "Real GDP (aggregate) — change vs peak (%)",
    "The same six episodes, aggregate real GDP rather than per " +
    "capita — its own chart, on the same months-from-peak axis and " +
    "the same percent-change scale, so the two read side by side " +
    "without sharing a chart.",
    repChart(data, (w) => (w.gdp.gdpc1 || []).map((v, i) => [w.gdp.months[i], v]),
      { yLabel: "change vs peak (%)",
        callout: (last, ep) => qtrLabel(ep, last) }),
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
    (−7.97%) is the COVID quarter. ${esc(g.meta.current_episode || "")} The
    table lists all twelve NBER recessions since 1948; the charts above
    show the six representative episodes.</p>`;
  host.appendChild(div);
}

function renderGdpHist(data) {
  const host = document.getElementById("gdp-hist");
  const g = data.gdp_historical;
  const rep = data.representative;
  const histEps = rep.episodes.filter(ep => rep.windows[ep.id].gdp.panel === "historical");
  host.innerHTML = repLegend(data, histEps);
  host.appendChild(chartCard(
    "Maddison GDP per capita — change vs peak (%)",
    "The one representative episode before 1947: 1929. Annual data, " +
    "yearly observations plotted at their month offsets from the peak " +
    "year (−36 to +36 months, 12 months apart); the line's peak sits " +
    "at month 0. " +
    esc(g.meta.break_note || ""),
    repChart(data, (w) => (w.gdp.gdppc || []).map((v, i) => [w.gdp.months[i], v]),
      { yLabel: "change vs peak (%)",
        callout: null }),
    provenanceHTML(g.meta.sources, "gdppc")));
  host.appendChild(chartCard(
    "MeasuringWorth real GDP (aggregate) — change vs peak (%)",
    "The MeasuringWorth aggregate as a cross-check on the Maddison " +
    "per-capita chart above — its own chart, on the same " +
    "months-from-peak axis and the same percent-change scale, not a " +
    "second line on the same chart.",
    repChart(data, (w) => (w.gdp.mw_real_gdp || []).map((v, i) => [w.gdp.months[i], v]),
      { yLabel: "change vs peak (%)",
        callout: null }),
    provenanceHTML(g.meta.sources, ["gdppc", "mw_real_gdp"])));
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
    BEA accounts. The table lists all twenty-two pre-1947 NBER recessions;
    the charts above show 1929 only, the sole representative episode
    before 1947.</p>`;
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
    <tbody>${rows}</tbody></table>
    <p class="blurb">2020 is plotted in the charts above anyway, from daily
    closes — the rule misses it only because monthly averaging smooths
    its one-month crash below the line.</p>`;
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
