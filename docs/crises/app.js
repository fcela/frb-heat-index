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
  /* "Each crisis against today": the past path and the current one. */
  past: "#0f766e", now: "#1d4ed8",
};
const CURRENT_COLOR = "#1d4ed8";
/* Table rows that are not charted episodes get a neutral chip. */
const UNCHARTED_COLOR = "#9ca3af";
/* Monthly peak month of each representative episode's table row
   (the old monthly-average peak; the 2020 episode has no table row —
   it misses the 20% rule on monthly averages). */
const REP_TABLE_MONTH = {
  r1929: "1929-09", r1973: "1973-01", r1987: "1987-08",
  r2000: "2000-08", r2007: "2007-10",
};  /* r2026 maps to whichever row is the incomplete (current) one */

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
const MONTHS_LONG = ["January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December"];

function addMonths(dateStr, k) {
  const [y, m] = dateStr.split("-").map(Number);
  const total = (y * 12 + (m - 1)) + k;
  return `${Math.floor(total / 12)}-${String(total % 12 + 1).padStart(2, "0")}-01`;
}

function monthLabel(dateStr) {
  const [y, m] = dateStr.split("-").map(Number);
  return `${MONTHS_SHORT[m - 1]} ${y}`;
}

function longDate(dateStr) {
  const [y, m, d] = dateStr.split("-").map(Number);
  return `${MONTHS_LONG[m - 1]} ${d}, ${y}`;
}

function monthLong(dateStr) {
  const [y, m] = dateStr.split("-").map(Number);
  return `${MONTHS_LONG[m - 1]} ${y}`;
}

/* The current episode's moving facts, read from the bundle so the
   chart notes stay true as the daily runs move the data. */
function currentFacts(data) {
  const cur = data.representative.episodes.find(e => e.status === "incomplete") || {};
  const val = ((data.context || {}).valuation || {}).episodes || [];
  const v = val.find(e => e.id === cur.id) || {};
  const edges = data.meta.data_edges || {};
  const own = cur.monthly_peak_months || {};
  return { cur, v, edges, own };
}

function fx2(v) { return v == null || !Number.isFinite(v) ? "n/a" : Number(v).toFixed(2); }

function monthList(dates) {
  const ls = dates.map(monthLong);
  return ls.length <= 1 ? ls.join("") :
    ls.slice(0, -1).join(", ") + " and " + ls[ls.length - 1];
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

/* ---------------- episode visibility ---------------- */

/* Reader-side visibility: which representative episodes are drawn
   on the charts. Global across every chart — one click hides the
   episode everywhere, so decluttering takes one click, not twelve.
   Reader-side only: it lives in this page session, is never written
   into the bundle, and a daily rebuild does not touch it. All
   episodes are visible on load. */
const hiddenEpisodes = new Set();
let cachedData = null;

function visibleEpisodes(eps) {
  return eps.filter(ep => !hiddenEpisodes.has(ep.id));
}

/* Hiding is refused when it would leave no episode visible
   anywhere: a chart with nothing on it answers no question. (A
   chart whose own episode subset is entirely hidden — the
   historical GDP charts when 1929 is hidden — shows a short note
   instead of a blank figure; see chartCard.) */
function canHide(episodes) {
  return visibleEpisodes(episodes).length > 1;
}

/* Re-render the chart sections from the cached bundle (no refetch):
   the legend toggles share this with nothing else. The table, the
   context section, and the freshness banner do not depend on
   visibility and are left alone. */
function rerenderCharts() {
  if (!cachedData) return;
  for (const id of ["market", "cape-peak", "macro", "gdp-bea", "gdp-hist"]) {
    document.getElementById(id).innerHTML = "";
  }
  renderMarket(cachedData);
  renderMacro(cachedData);
  renderGdpBea(cachedData);
  renderGdpHist(cachedData);
}

/* Legend clicks: one click hides the episode on every chart, a
   second click brings it back; "Show all" restores everything.
   Delegated on the document so it survives re-renders. */
document.addEventListener("click", (e) => {
  if (!cachedData) return;
  const chip = e.target.closest("[data-toggle-ep]");
  if (chip) {
    const id = chip.dataset.toggleEp;
    if (hiddenEpisodes.has(id)) {
      hiddenEpisodes.delete(id);
    } else if (canHide(cachedData.representative.episodes)) {
      hiddenEpisodes.add(id);
    } else {
      return;
    }
    rerenderCharts();
    return;
  }
  if (e.target.closest("[data-show-all]")) {
    if (!hiddenEpisodes.size) return;
    hiddenEpisodes.clear();
    rerenderCharts();
  }
});

/* Legend above the charts: one button per episode with its label
   and peak date. The current episode's swatch is dashed, matching
   its line. Clicking a button hides that episode on every chart;
   a hidden episode's chip is dimmed and its label struck through,
   and "Show all" (disabled while nothing is hidden) restores
   everything. `eps` defaults to all seven episodes. */
function repLegend(data, eps) {
  const list = eps || data.representative.episodes;
  const items = list.map(ep => {
    const color = REP_COLORS[ep.id];
    const dashed = ep.status === "incomplete";
    const hidden = hiddenEpisodes.has(ep.id);
    const swatch = `<span style="display:inline-block;width:1.6rem;border-top:3px ${dashed ? "dashed" : "solid"} ${color};vertical-align:middle;margin-right:0.35rem"></span>`;
    return `<button type="button" class="legend-chip${hidden ? " is-hidden" : ""}" data-toggle-ep="${esc(ep.id)}" aria-pressed="${hidden ? "false" : "true"}" title="${hidden ? "Show" : "Hide"} ${esc(ep.label)}">${swatch}<strong>${esc(ep.label)}</strong> <span style="color:var(--muted, #75705f)">${esc(ep.peak_date)}</span></button>`;
  }).join("");
  const reset = `<button type="button" class="legend-reset" data-show-all${hiddenEpisodes.size ? "" : " disabled"}>Show all</button>`;
  return `<p class="blurb" style="margin-bottom:0.4rem">${items}${reset}</p>`;
}

/* ---------------- label placement ---------------- */
/* Chart geometry, shared by repChart and the placement code below.
   Every repChart is 1020x300 with margins 64/20/14/40, on the shared
   x domain [-36, 36] months. */
const GEOM = { width: 1020, height: 300, ml: 64, mr: 20, mt: 14, mb: 40 };
const X_DOMAIN = [-36, 36];

/* d3's tick step (d3-array tickStep, count 10), used to replicate the
   y domain Plot's `nice: true` computes — made explicit here so
   placement uses exactly the scale the chart draws. Verified
   against the rendered tick labels on every chart on this page. */
function tickStep(start, stop, count) {
  const step0 = Math.abs(stop - start) / Math.max(0, count);
  const step1 = Math.pow(10, Math.floor(Math.log(step0) / Math.LN10));
  const error = step0 / step1;
  if (error >= Math.sqrt(50)) return step1 * 10;
  if (error >= Math.sqrt(10)) return step1 * 5;
  if (error >= Math.sqrt(2)) return step1 * 2;
  return step1;
}

function niceDomain(min, max) {
  if (!(max > min)) return [min - 1, max + 1];
  const step = tickStep(min, max, 10);
  return [Math.floor(min / step) * step, Math.ceil(max / step) * step];
}

/* Label width estimate for 12px semibold text, deliberately
   conservative: a label judged clear at this width is clear at its
   real width. */
function labelWidthPx(text) { return text.length * 7.5 + 6; }
const LABEL_H_PX = 15;

function boxesOverlap(a, b, pad) {
  return a.x0 - pad < b.x1 && a.x1 + pad > b.x0
    && a.y0 - pad < b.y1 && a.y1 + pad > b.y0;
}

/* Liang-Barsky clipping: does the segment pass through the padded
   box? Segments, not points: monthly points are a month apart, and
   a line can cross a small box between two points. */
function segHitsBox(s, box, pad) {
  const x0 = box.x0 - pad, x1 = box.x1 + pad;
  const y0 = box.y0 - pad, y1 = box.y1 + pad;
  let t0 = 0, t1 = 1;
  const dx = s.x2 - s.x1, dy = s.y2 - s.y1;
  const p = [-dx, dx, -dy, dy];
  const q = [s.x1 - x0, x1 - s.x1, s.y1 - y0, y1 - s.y1];
  for (let i = 0; i < 4; i++) {
    if (p[i] === 0) {
      if (q[i] < 0) return false;
    } else {
      const t = q[i] / p[i];
      if (p[i] < 0) {
        if (t > t1) return false;
        if (t > t0) t0 = t;
      } else {
        if (t < t0) return false;
        if (t < t1) t1 = t;
      }
    }
  }
  return true;
}

/* Place one label near its dot. Tries offsets below/above the dot at
   increasing distance; anchors the text in the middle unless the dot
   is near a frame edge, where it anchors to the inside so nothing is
   cut off. A candidate is accepted only if its box is inside the
   frame, clears every already-placed label, and no plotted line
   passes through it. Returns the placement with a leader-line
   endpoint in data coords, or the least-bad candidate flagged as a
   fallback when nothing clears (the test suite fails the build if
   any fallback was needed on the shipped bundle). `ctx` carries the
   pixel transforms, the line segments, the placed boxes, and the
   frame. */
function placeLabel(dot, text, color, ctx, offsets) {
  const w = labelWidthPx(text);
  const cx = ctx.px(dot.x), cy = ctx.py(dot.v);
  /* Candidate (vertical, horizontal) offsets from the dot, in pixels.
     Short vertical first; then the same heights shifted sideways, so
     two troughs a month apart separate sideways instead of one of
     them dropping far below its dot on a long leader; then longer
     verticals. `offsets` overrides the ladder (the cap label uses
     [0]: it sits exactly where it is put). */
  const tries = offsets
    ? offsets.map(dy => [dy, 0])
    : [[18, 0], [-18, 0], [18, -34], [18, 34], [-18, -34], [-18, 34],
       [36, 0], [-36, 0], [36, -34], [36, 34], [-36, -34], [-36, 34],
       [54, 0], [-54, 0], [54, -34], [54, 34], [-54, -34], [-54, 34]];
  let best = null, bestScore = Infinity;
  for (const [dy, dxShift] of tries) {
    let anchor = "middle", dx = dxShift;
    let x0 = cx + dxShift - w / 2, x1 = cx + dxShift + w / 2;
    if (x1 > ctx.frameRight - 2) { anchor = "end"; dx = -6; x1 = cx - 6; x0 = x1 - w; }
    else if (x0 < ctx.frameLeft + 2) { anchor = "start"; dx = 6; x0 = cx + 6; x1 = x0 + w; }
    const y0 = cy + dy - LABEL_H_PX / 2, y1 = cy + dy + LABEL_H_PX / 2;
    const box = { x0, y0, x1, y1 };
    if (box.y0 < ctx.frameTop + 1 || box.y1 > ctx.frameBottom - 1) continue;
    if (box.x0 < ctx.frameLeft || box.x1 > ctx.frameRight) continue;
    let score = 0;
    for (const p of ctx.placed) if (boxesOverlap(p, box, 2)) score += 100;
    for (const s of ctx.segs) if (segHitsBox(s, box, 3)) score += 1;
    if (score === 0) {
      ctx.placed.push(box);
      return finishPlacement(dot, text, color, ctx, dy, dx, anchor, box, cx, false);
    }
    if (score < bestScore) { bestScore = score; best = { dy, dx, anchor, box }; }
  }
  if (best) {
    ctx.placed.push(best.box);
    return finishPlacement(dot, text, color, ctx, best.dy, best.dx, best.anchor, best.box, cx, true);
  }
  return null;
}

function finishPlacement(dot, text, color, ctx, dy, dx, anchor, box, cx, fallback) {
  /* Screen offsets back to data coords: down on screen is down in
     value, right on screen is later in months. The leader ends at
     the box edge nearest the dot, so it stays short when the label
     is shifted sideways. */
  const dyData = -dy / ctx.plotH * ctx.ySpan;
  const edgeX = anchor === "end" ? box.x1 : anchor === "start" ? box.x0
    : Math.max(box.x0, Math.min(cx, box.x1));
  const dxData = (edgeX - cx) / ctx.pxPerMonth;
  return { x: dot.x, v: dot.v, label: text, color,
    dy, dx, anchor, lx: dot.x + dxData, lv: dot.v + dyData, fallback };
}

/* Value annotations for completed episodes: the trough (lowest
   point after the peak, labelled with its percent change vs peak)
   where the series fell below the peak inside the window; the value
   at the last plotted point where it never did (e.g. GDP in 1987,
   which kept growing — a trough label there would be a lie). The
   current episode is never annotated here; it gets the callout.
   Each label is placed by placeLabel, which keeps it off the lines,
   clear of the other labels, and inside the frame, with a leader
   line back to its dot. */
function placeAnnotations(pts, episodes, ctx) {
  const dots = [];
  for (const ep of episodes) {
    if (ep.status !== "complete") continue;
    const own = pts.filter(d => d.ep === ep.id);
    if (!own.length) continue;
    const after = own.filter(d => d.x > 0);
    if (!after.length) continue;
    const m = after.reduce((a, b) => (b.v < a.v ? b : a));
    dots.push({ dot: m.v < 0 ? m : own[own.length - 1], color: REP_COLORS[ep.id] });
  }
  dots.sort((a, b) => a.dot.x - b.dot.x);
  const out = [];
  for (const { dot, color } of dots) {
    /* Outside the current view (zoomed past it): no label, and it
       must not consume placement space from labels that are shown. */
    const cx = ctx.px(dot.x), cy = ctx.py(dot.v);
    if (cx < ctx.frameLeft || cx > ctx.frameRight
        || cy < ctx.frameTop || cy > ctx.frameBottom) continue;
    const p = placeLabel(dot, `${fmtSigned(dot.v, 1)}%`, color, ctx);
    if (p) out.push(p);
  }
  return out;
}

/* A line that runs off the top of a capped scale: label its true
   peak instead of clipping it silently. Returns the placement (no
   leader — the peak itself is off scale) or null when nothing
   exceeds the cap. */
function placeCapLabel(pts, yHi, ctx) {
  const over = pts.filter(d => d.v > yHi);
  if (!over.length) return null;
  const m = over.reduce((a, b) => (b.v > a.v ? b : a));
  const p = placeLabel({ x: m.x, v: yHi - 12 },
    `${m.label} +${fmt(m.v, 0)}% — off scale`, m.color, ctx, [0]);
  if (p) p.noLeader = true;
  return p;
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
  yLabel = null, yDomain = null,
  callout = null, annotate = true, pct = true, capLabel = false,
  view = null, fullX = X_DOMAIN,
  geom = GEOM, peakLabel = true,
} = {}) {
  /* Reader zoom: `view` is {x: [lo, hi], y: [lo, hi] | null} in data
     coords, or null for the full −36..+36 window. A null view.y
     means the y scale refits to the points inside the x window, so
     zooming in on the months around the peak also spreads the
     values out. The default view is unchanged. */
  const xDomain = view && view.x ? view.x : fullX;
  /* Only the visible episodes are drawn. The trough annotations
     and the callout are computed from these points, so a hidden
     episode loses its label and callout too — and its line never
     crowds a visible label. */
  const eps = visibleEpisodes(data.representative.episodes);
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
  /* The y domain, made explicit so label placement uses exactly the
     scale the chart draws (see niceDomain). When zoomed on x with
     no fixed y, it refits to the points inside the window; a fixed
     yDomain (the capped P/E scale) holds until the reader drags a
     y range of their own. */
  const inView = pts.filter(d => d.x >= xDomain[0] && d.x <= xDomain[1]);
  const vs = (view && !view.y && !yDomain && inView.length ? inView : pts)
    .map(d => d.v);
  /* Plot's y scale extends the domain to zero when every value is
     one-sided (its zero default); without this, an all-positive
     chart such as unemployment would lose its 0 baseline and its
     ticks would shift. */
  const rawLo = Math.min(...vs), rawHi = Math.max(...vs);
  const [yLo, yHi] = (view && view.y) || yDomain || niceDomain(
    rawLo > 0 ? 0 : rawLo, rawHi < 0 ? 0 : rawHi);
  /* Pixel transforms and line segments for placement. Segments are
     built from consecutive plotted points per episode, in x order,
     so the line-clear test sees the lines as drawn. */
  const plotW = geom.width - geom.ml - geom.mr;
  const plotH = geom.height - geom.mt - geom.mb;
  const pxPerMonth = plotW / (xDomain[1] - xDomain[0]);
  const px = x => geom.ml + (x - xDomain[0]) * pxPerMonth;
  const py = v => geom.mt + (1 - (v - yLo) / (yHi - yLo)) * plotH;
  const segs = [];
  for (const ep of eps) {
    const own = pts.filter(d => d.ep === ep.id).sort((a, b) => a.x - b.x);
    for (let i = 1; i < own.length; i++) {
      segs.push({ x1: px(own[i - 1].x), y1: py(own[i - 1].v),
        x2: px(own[i].x), y2: py(own[i].v) });
    }
  }
  const ctx = { px, py, segs, placed: [],
    frameLeft: geom.ml, frameRight: geom.ml + plotW,
    frameTop: geom.mt, frameBottom: geom.mt + plotH,
    plotH, ySpan: yHi - yLo, pxPerMonth };
  /* Labels only for points inside the current view: a trough label
     for a point the reader has zoomed past would sit on the frame
     edge pointing at nothing. Placement runs against the zoomed
     scales, so labels keep clearing the lines at any zoom. */
  const dotInView = d => d.x >= xDomain[0] && d.x <= xDomain[1]
    && d.v >= yLo && d.v <= yHi;
  const annotations = (annotate ? placeAnnotations(pts, eps, ctx) : [])
    .filter(a => dotInView(a));
  if (capLabel && !(view && view.y)) {
    const spike = placeCapLabel(
      pts.filter(d => d.x >= xDomain[0] && d.x <= xDomain[1]), yHi, ctx);
    if (spike) annotations.push(spike);
  }
  let call = null;
  if (callout) {
    const cur = eps.find(e => e.status === "incomplete");
    const own = pts.filter(d => d.ep === (cur && cur.id));
    if (cur && own.length) {
      const last = own[own.length - 1];
      if (dotInView(last)) {
        call = placeLabel(last, callout(last, cur), CURRENT_COLOR, ctx);
      }
    }
  }
  const marks = [];
  if (xDomain[0] <= 0 && xDomain[1] >= 0) {
    marks.push(Plot.ruleX([0], { stroke: T().faint, strokeDasharray: "3,3" }));
    /* "Peak" at month 0 in data coords. It used frameAnchor "top",
       which only coincides with month 0 while the domain is
       symmetric around 0 — false as soon as the reader zooms. */
    if (peakLabel) marks.push(Plot.text([{ x: 0, v: yHi }], {
      x: "x", y: "v", text: () => "Peak", dx: 6, dy: 12,
      textAnchor: "start", fontSize: 11, fill: T().muted,
    }));
  }
  if (yLo <= 0 && yHi >= 0) {
    marks.push(Plot.ruleY([0], { stroke: T().faint, strokeDasharray: "3,3" }));
  }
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
      /* Clip to the frame: on a capped scale (trailing P/E) a line
         that runs off the top would otherwise draw across the rest
         of the page, since the svg allows overflow. */
      clip: true,
    }));
  }
  if (annotations.length) {
    /* The cap label marks no real point — its dot is a virtual
       position below the top edge — so it gets no trough dot. */
    marks.push(Plot.dot(annotations.filter(a => !a.noLeader), {
      x: "x", y: "v", r: 3.5, fill: d => d.color,
      stroke: T().card, strokeWidth: 1.5,
    }));
    const links = annotations.filter(a => !a.noLeader);
    if (links.length) {
      marks.push(Plot.link(links, {
        x1: "x", y1: "v", x2: "lx", y2: "lv",
        stroke: d => d.color, strokeWidth: 0.8, strokeOpacity: 0.65,
        /* Dashed, so a leader never reads as another data line. */
        strokeDasharray: "2,2",
      }));
    }
    /* Plot takes dy/dx as constants, not per-datum functions (a
       function there is coerced to NaN and the offsets are lost —
       the bug that put every trough label on its line). Group the
       labels by their constant offset and anchor, one text mark
       per group. */
    const groups = new Map();
    for (const a of annotations) {
      const key = `${a.dy}|${a.dx}|${a.anchor}`;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(a);
    }
    for (const [key, items] of groups) {
      const [dy, dx, anchor] = key.split("|");
      marks.push(Plot.text(items, {
        x: "x", y: "v", text: d => d.label,
        dy: Number(dy), dx: Number(dx), textAnchor: anchor,
        fontSize: 12, fontWeight: 600, fill: d => d.color,
      }));
    }
  }
  if (call) {
    marks.push(Plot.dot([call], {
      x: "x", y: "v", r: 4, fill: call.color,
      stroke: T().card, strokeWidth: 1.5,
    }));
    marks.push(Plot.link([call], {
      x1: "x", y1: "v", x2: "lx", y2: "lv",
      stroke: call.color, strokeWidth: 0.8, strokeOpacity: 0.65,
      strokeDasharray: "2,2",
    }));
    marks.push(Plot.text([call], {
      x: "x", y: "v", text: d => d.label,
      dy: call.dy, dx: call.dx, textAnchor: call.anchor,
      fontSize: 12, fontWeight: 600, fill: call.color,
    }));
  }
  marks.push(
    Plot.tip(pts, Plot.pointer({
      x: "x", y: "v",
      title: d => `${d.label} (${d.peak})\nmonth ${d.x > 0 ? "+" : ""}${d.x}\n${pct ? fmtSigned(d.v, 1) + "%" : fmt(d.v)}${yLabel && !pct ? " " + yLabel : ""}`,
    })),
  );
  const fig = basePlot({
    width: geom.width, height: geom.height,
    marginLeft: geom.ml, marginRight: geom.mr, marginTop: geom.mt, marginBottom: geom.mb,
    /* The y label is centred on the axis, not across the top: at the
       top it collided with the top tick label. `ticks`, not
       `tickValues`, is Plot's option for explicit tick values —
       the old name was silently ignored, which is why the axis
       showed −35..+35 instead of the stated −36..+36. */
    x: { label: "Months from peak", domain: xDomain, grid: true, tickSize: 0,
      ticks: monthTicks(xDomain, geom.width < 600) },
    y: { label: yLabel || null, labelAnchor: "center", grid: true, domain: [yLo, yHi] },
    marks,
  });
  /* The drawn domains, for the zoom wrapper's pixel mapping. */
  fig.__xDomain = xDomain;
  fig.__yDomain = [yLo, yHi];
  fig.__geom = geom;
  return fig;
}

/* Month ticks for a domain: the full window keeps the stated
   −36..+36 every-6-months ticks; a zoomed window gets a step that
   keeps roughly a dozen labels, aligned to whole months. */
function monthTicks(domain, narrow = false) {
  const span = domain[1] - domain[0];
  if (!narrow) {
    if (span >= 71) return MONTH_TICKS;
  }
  const most = narrow ? 6 : 12;
  const step = [1, 2, 3, 6, 12].find(s => span / s <= most) || 12;
  const ticks = [];
  for (let t = Math.ceil(domain[0] / step) * step; t <= domain[1]; t += step) {
    ticks.push(t);
  }
  return ticks;
}

/* ---------------- render ---------------- */

/* Weekdays strictly after `from` up to and including `to` (ISO dates). */
function weekdaysBetween(from, to) {
  let n = 0;
  const d = new Date(from + "T12:00:00Z"), end = new Date(to + "T12:00:00Z");
  while (d < end) {
    d.setUTCDate(d.getUTCDate() + 1);
    const wd = d.getUTCDay();
    if (wd !== 0 && wd !== 6) n++;
  }
  return n;
}

const STALE_WEEKDAYS = 3;

function renderFresh(data) {
  const el = document.getElementById("fresh");
  const m = data.meta || {};
  const cur = (data.context || {}).current || {};
  const fs = m.fetch_summary;
  const today = new Date().toISOString().slice(0, 10);
  const lag = m.daily_as_of ? weekdaysBetween(m.daily_as_of, today) : 0;
  const nSrc = fs ? fs.live.length + fs.failed.length : 0;
  const srcLine = fs ? ` · Sources live on the last run: <strong>${fs.live.length} of ${nSrc}</strong>` : "";
  const warn = [];
  if (lag > STALE_WEEKDAYS) {
    warn.push(`Prices are ${lag} trading days old: the daily refresh is late or failing, so the figures below stop at ${esc(shortDate(m.daily_as_of))}.`);
  }
  if (fs && fs.failed.length) {
    warn.push(`On the last run ${fs.failed.length} of ${nSrc} sources could not be fetched (${esc(fs.failed.join(", "))}); their last archived values are shown.`);
  }
  if (fs && fs.context && fs.context !== "live") {
    warn.push("The comparison section below could not be rebuilt on the last run and shows the previous build's numbers.");
  }
  el.innerHTML =
    `<div class="fresh-banner">Page last updated: <strong>${esc((m.built_at_utc || "").slice(0, 10))}</strong>` +
    (m.daily_as_of ? ` · Daily closes through: <strong>${esc(m.daily_as_of)}</strong>` : "") +
    ` · Monthly series through: <strong>${esc(m.as_of || "")}</strong>` +
    srcLine + ` · Refresh: <strong>Daily</strong> (07:23 UTC).</div>` +
    (warn.length ? `<p class="pulse-stamp stale-warning" role="status">${warn.join(" ")}</p>` : "") +
    (cur.peak_date ? `<p class="pulse-stamp">Latest high to date: <strong>${fmt(cur.peak_close)} on ${esc(longDate(cur.peak_date))}</strong>` +
      ` (highest daily close). Latest close ${fmt(cur.latest_close)} on ${esc(shortDate(cur.latest_date))}, ` +
      `<strong>${fmtSigned(cur.drawdown_pct, 1)}%</strong> from the high; ` +
      `low since the high ${fmt(cur.low_close)} on ${esc(shortDate(cur.low_date))} (${fmtSigned(cur.low_pct, 1)}%). ` +
      `Labelled "latest high to date", not a confirmed peak; no extrapolation. ` +
      `This is the line to watch if the AI buildout unwinds — the only episode still in progress, with no trough and no recovery yet.</p>` : "");
}

/* Fill the page's dated caveats from the bundle's data edges. */
function renderEdges(data) {
  const e = data.meta.data_edges || {};
  const put = (k, html) => document.querySelectorAll(`[data-edge="${k}"]`)
    .forEach(el => { el.innerHTML = html; });
  put("price", e.price_last ? `${monthLong(e.price_last)} (${fmt(e.price_last_value)})` : "the latest complete month");
  put("cpi", e.cpi_last ? monthLong(e.cpi_last) : "the latest published month");
  put("cape", e.cape_last ? monthLong(e.cape_last) : "the latest published month");
  const est = e.pe_estimated_months || [];
  put("pe-est", !e.pe_estimated_months ? "The latest months' P/E are the publisher's estimates and are flagged in the data." : est.length
    ? `${monthList(est)} P/E ${est.length > 1 ? "are" : "is"} the publisher's estimate${est.length > 1 ? "s" : ""} and ${est.length > 1 ? "are" : "is"} flagged in the data.`
    : "No month in the series is an estimate at the last build.");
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
  if (fig) {
    card.querySelector(".pulse-chart").appendChild(fig);
  } else if (hiddenEpisodes.size) {
    /* No visible episode has data on this chart — e.g. the
       historical GDP charts when 1929 is hidden. Say so instead
       of leaving a blank figure. (A null figure with nothing
       hidden would mean the quantity has no data at all, which the
       shipped bundle never does; that case keeps the old empty
       figure rather than a wrong explanation.) */
    card.querySelector(".pulse-chart").innerHTML =
      `<p class="blurb">All episodes on this chart are hidden. ` +
      `Use “Show all” in the legend above to bring them back.</p>`;
  }
  return card;
}

/* ---------------- chart zoom ----------------
   Every chart is zoomable. Drag a rectangle on the chart to zoom
   to it (a mostly-horizontal drag zooms the months only and the
   values refit), or pinch with two fingers: spreading zooms in
   around the point between the fingers, closing zooms back out,
   and moving both fingers pans. Double-click, Escape, or Reset
   restores the full window. Buttons and keys cover the rest:
   +/− zoom around the centre, arrow keys pan. Zoom is
   reader-side state keyed by chart title, so it survives legend
   toggles and theme changes, and never enters the bundle. */
const chartViews = new Map();
/* Each chart's full (unzoomed) x domain, by title. Recorded on
   unzoomed draws: a card recreated by a legend toggle while
   zoomed first draws the zoomed window, and taking that as the
   full domain would clamp every later zoom-out to it. */
const chartFullX = new Map();

function zoomableCard(title, blurb, render, prov, unit = "months") {
  const card = chartCard(title, blurb, null, prov);
  const host = card.querySelector(".pulse-chart");
  const controls = document.createElement("div");
  controls.className = "zoom-controls";
  controls.innerHTML =
    `<span class="zoom-hint">Drag or pinch on the chart to zoom in. ` +
    `Double-click or Reset for the full window.</span>` +
    `<span class="zoom-readout" aria-live="polite"></span>` +
    `<button type="button" class="legend-reset" data-zoom="out" ` +
    `aria-label="Zoom out on ${esc(title)}">−</button>` +
    `<button type="button" class="legend-reset" data-zoom="in" ` +
    `aria-label="Zoom in on ${esc(title)}">+</button>` +
    `<button type="button" class="legend-reset" data-zoom="reset">Reset</button>`;
  host.before(controls);
  const readout = controls.querySelector(".zoom-readout");
  const resetBtn = controls.querySelector('[data-zoom="reset"]');
  host.classList.add("zoom-host");
  host.tabIndex = 0;
  host.setAttribute("role", "application");
  host.setAttribute("aria-label",
    `${title}. Drag or pinch to zoom, plus and minus keys zoom, ` +
    `arrow keys pan, Escape resets.`);

  let fig = null;
  let fullX = null;
  const view = () => chartViews.get(title) || null;

  function draw() {
    host.innerHTML = "";
    fig = render(view());
    if (!fig) {
      if (hiddenEpisodes.size) {
        host.innerHTML = `<p class="blurb">All episodes on this chart are hidden. ` +
          `Use “Show all” in the legend above to bring them back.</p>`;
      }
      readout.textContent = "";
      resetBtn.disabled = !view();
      return;
    }
    if (!view()) chartFullX.set(title, fig.__xDomain);
    fullX = chartFullX.get(title) || fig.__xDomain;
    host.appendChild(fig);
    const v = view();
    readout.textContent = v
      ? `Showing ${unit} ${fmt(v.x[0], 0)} to ${fmt(v.x[1], 0)}` : "";
    resetBtn.disabled = !v;
  }

  function setView(v) {
    if (!v || (fullX && v.x[0] <= fullX[0] && v.x[1] >= fullX[1] && !v.y)) {
      chartViews.delete(title);
    } else {
      chartViews.set(title, v);
    }
    draw();
  }

  function zoomBy(factor) {
    if (!fig) return;
    const cur = view() ? view().x : fig.__xDomain;
    const mid = (cur[0] + cur[1]) / 2;
    let span = (cur[1] - cur[0]) * factor;
    span = Math.max(2, Math.min(span, fullX[1] - fullX[0]));
    let lo = mid - span / 2, hi = mid + span / 2;
    if (lo < fullX[0]) { hi += fullX[0] - lo; lo = fullX[0]; }
    if (hi > fullX[1]) { lo -= hi - fullX[1]; hi = fullX[1]; }
    setView({ x: [lo, hi], y: view() ? view().y : null });
  }

  function pan(frac) {
    const v = view();
    if (!v) return;
    const span = v.x[1] - v.x[0];
    let lo = v.x[0] + span * frac;
    lo = Math.max(fullX[0], Math.min(lo, fullX[1] - span));
    setView({ x: [lo, lo + span], y: v.y });
  }

  controls.addEventListener("click", (e) => {
    const b = e.target.closest("[data-zoom]");
    if (!b) return;
    if (b.dataset.zoom === "in") zoomBy(1 / 1.6);
    else if (b.dataset.zoom === "out") zoomBy(1.6);
    else setView(null);
  });
  host.addEventListener("dblclick", () => setView(null));
  host.addEventListener("keydown", (e) => {
    if (e.key === "+" || e.key === "=") { zoomBy(1 / 1.6); e.preventDefault(); }
    else if (e.key === "-" || e.key === "_") { zoomBy(1.6); e.preventDefault(); }
    else if (e.key === "ArrowLeft") { pan(-0.15); e.preventDefault(); }
    else if (e.key === "ArrowRight") { pan(0.15); e.preventDefault(); }
    else if (e.key === "Escape" || e.key === "0") { setView(null); e.preventDefault(); }
  });

  /* Drag rectangle and two-finger pinch. Pointer events cover
     mouse and touch; the overlay rectangle is square-cornered
     like everything else. Capture phase: Plot's tooltip pointer
     handler stops these events bubbling from the svg, so a
     bubble-phase listener on the host never sees a real drag.
     The host keeps touch-action: pan-y (see index.html), so a
     one-finger vertical swipe still scrolls the page; a pinch is
     not a browser gesture under pan-y, so both fingers report
     here. A second finger cancels any drag in progress and
     starts the pinch; the finger left behind when a pinch ends
     must not turn into a drag, so drags stay suppressed until
     every pointer is up. */
  let drag = null;
  let pinch = null;
  let suppressDrag = false;
  const pointers = new Map();
  const toData = (clientX, clientY) => {
    const svg = host.querySelector("svg");
    const r = svg.getBoundingClientRect();
    const g = fig.__geom;
    const sx = (clientX - r.left) / r.width * g.width;
    const sy = (clientY - r.top) / r.height * g.height;
    const xd = fig.__xDomain, yd = fig.__yDomain;
    return {
      px: clientX, py: clientY,
      x: xd[0] + (sx - g.ml) / (g.width - g.ml - g.mr) * (xd[1] - xd[0]),
      y: yd ? yd[0] + (1 - (sy - g.mt) / (g.height - g.mt - g.mb))
        * (yd[1] - yd[0]) : null,
      inFrame: sx >= g.ml && sx <= g.width - g.mr
        && sy >= g.mt && sy <= g.height - g.mb,
    };
  };
  /* Pinch redraws are throttled to animation frames: a move event
     per finger per frame would otherwise re-render the chart
     several times per frame. The pending view is flushed when
     the pinch ends, so the final position is never dropped. */
  let pinchFrame = 0;
  let pinchView = null;
  function queuePinchView(v) {
    pinchView = v;
    if (pinchFrame) return;
    pinchFrame = requestAnimationFrame(() => {
      pinchFrame = 0;
      if (pinchView) { const p = pinchView; pinchView = null; setView(p); }
    });
  }
  function flushPinchView() {
    if (pinchFrame) { cancelAnimationFrame(pinchFrame); pinchFrame = 0; }
    if (pinchView) { const p = pinchView; pinchView = null; setView(p); }
  }
  function startPinch() {
    const [a, b] = [...pointers.values()];
    const midX = (a.x + b.x) / 2, midY = (a.y + b.y) / 2;
    pinch = {
      dist: Math.max(1, Math.hypot(a.x - b.x, a.y - b.y)),
      span: fig.__xDomain[1] - fig.__xDomain[0],
      /* The data value between the fingers stays between them:
         zooming is anchored there, and moving both fingers
         together pans. */
      anchor: toData(midX, midY).x,
      y: view() ? view().y : null,
    };
  }
  function movePinch() {
    const [a, b] = [...pointers.values()];
    const dist = Math.max(1, Math.hypot(a.x - b.x, a.y - b.y));
    const fullSpan = fullX[1] - fullX[0];
    const span = Math.max(2, Math.min(pinch.span * pinch.dist / dist,
      fullSpan));
    const svg = host.querySelector("svg");
    if (!svg) return;
    const r = svg.getBoundingClientRect();
    const g = fig.__geom;
    const frameLeft = r.left + g.ml / g.width * r.width;
    const frameW = (g.width - g.ml - g.mr) / g.width * r.width;
    const frac = Math.max(0, Math.min(1,
      ((a.x + b.x) / 2 - frameLeft) / frameW));
    let lo = pinch.anchor - frac * span;
    lo = Math.max(fullX[0], Math.min(lo, fullX[1] - span));
    queuePinchView({ x: [lo, lo + span], y: pinch.y });
  }
  host.addEventListener("pointerdown", (e) => {
    if (!fig || e.button > 0) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    try { host.setPointerCapture(e.pointerId); } catch (err) {}
    if (pointers.size === 2) {
      if (drag) { drag.box.remove(); drag = null; }
      startPinch();
      return;
    }
    if (pointers.size > 2 || suppressDrag) return;
    const start = toData(e.clientX, e.clientY);
    if (!start.inFrame) return;
    drag = { id: e.pointerId, start, box: document.createElement("div") };
    drag.box.className = "zoom-box";
    host.appendChild(drag.box);
  }, true);
  host.addEventListener("pointermove", (e) => {
    if (pointers.has(e.pointerId)) {
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    }
    if (pinch && pointers.size >= 2) { movePinch(); return; }
    if (!drag || e.pointerId !== drag.id) return;
    const hr = host.getBoundingClientRect();
    const x0 = Math.min(drag.start.px, e.clientX) - hr.left;
    const y0 = Math.min(drag.start.py, e.clientY) - hr.top;
    drag.box.style.left = x0 + "px";
    drag.box.style.top = y0 + "px";
    drag.box.style.width = Math.abs(e.clientX - drag.start.px) + "px";
    drag.box.style.height = Math.abs(e.clientY - drag.start.py) + "px";
  }, true);
  function endPointer(e, cancelled) {
    pointers.delete(e.pointerId);
    if (pinch && pointers.size < 2) {
      pinch = null;
      suppressDrag = pointers.size > 0;
      flushPinchView();
    }
    if (!pointers.size) suppressDrag = false;
    if (!drag || e.pointerId !== drag.id) return;
    const start = drag.start;
    drag.box.remove();
    drag = null;
    if (cancelled) return;
    const end = toData(e.clientX, e.clientY);
    const w = Math.abs(e.clientX - start.px);
    const h = Math.abs(e.clientY - start.py);
    if (w < 10) return; /* a click, not a zoom */
    const lo = Math.max(fullX[0], Math.min(start.x, end.x));
    const hi = Math.min(fullX[1], Math.max(start.x, end.x));
    if (hi - lo < 1) return;
    /* A tall drag zooms values too; a flat drag zooms months only
       and lets the values refit to the window. */
    const y = (h >= 24 && start.y != null && end.y != null)
      ? [Math.min(start.y, end.y), Math.max(start.y, end.y)] : null;
    setView({ x: [lo, hi], y });
  }
  host.addEventListener("pointerup", (e) => endPointer(e, false), true);
  host.addEventListener("pointercancel", (e) => endPointer(e, true), true);

  draw();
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
  const F = currentFacts(data);
  const estMonths = (F.edges.pe_estimated_months || []);
  host.innerHTML = repLegend(data);
  /* One chart per quantity, each plotting the seven representative
     episodes overlaid. Every chart shares the same x-axis (months
     from peak, −36 to +36, 0 at the peak) and the same y-axis
     meaning: percent change vs the peak value, 0 at the peak. */
  host.appendChild(zoomableCard(
    "Nominal S&P 500 — change vs peak (%)",
    "Daily closing prices, one line per representative episode, " +
    "months −36 to +36 around the daily peak. Every line's peak sits " +
    "at month 0, the origin of every chart: the run-up is to the " +
    "left, the fall and recovery to the right. The trough of each " +
    "completed episode is labelled. The current episode (" +
    (F.cur.peak_date ? longDate(F.cur.peak_date) : "latest high") +
    ", latest high to date) is dashed navy. Price-only, dividends " +
    "not reinvested; before 1957 the series is the S&P composite.",
    view => repChart(data, (w) => w.daily.months.map((x, i) => [x, w.daily.nominal[i]]),
      { yLabel: "change vs peak (%)", callout: dailyCallout(data), view }),
    provenanceHTML(src, "price_daily")));
  host.appendChild(zoomableCard(
    "Real S&P 500 — change vs peak (%)",
    "Nominal price divided by NSA CPI, monthly. Each line is measured " +
    "from that episode's own real-price peak month (the maximum real " +
    "price over the 12 months ending at the daily-peak month) — for " +
    "2000 that is December 1999, for the current episode " +
    (F.own.real ? monthLong(F.own.real) : "n/a") + ". " +
    "The October 2025 real price is missing — CPI was never published " +
    "that month — and is shown as a gap, not interpolated.",
    view => repChart(data, (w, ep) => w.monthly.months.map((x, i) => [x, w.monthly.real[i]]),
      { yLabel: "change vs peak (%)",
        callout: monthlyCallout(ep => ep.monthly_peak_months.real), view }),
    provenanceHTML(src, ["price_nominal", "cpi"])));
  host.appendChild(zoomableCard(
    "CAPE — change vs peak (%)",
    "Shiller cyclically-adjusted P/E: price divided by the 10-year " +
    "average of inflation-adjusted earnings. Each line is measured " +
    "from that episode's own CAPE peak month — for 2000 that is " +
    "December 1999 (44.20), for 2007 May 2007 (27.55), for the current " +
    "episode " + (F.own.cape ? monthLong(F.own.cape) : "n/a") +
    " (" + fx2(F.v.cape_at_own_peak) + "). The levels at the peak are in the " +
    "table below and the dot chart after it." +
    (F.edges.cape_last ? " CAPE is published through " +
      monthLong(F.edges.cape_last) + ", so the current episode's line ends there." : ""),
    view => repChart(data, (w) => w.monthly.months.map((x, i) => [x, w.monthly.cape[i]]),
      { yLabel: "change vs peak (%)",
        callout: monthlyCallout(ep => ep.monthly_peak_months.cape), view }),
    provenanceHTML(src, "cape")));
  host.appendChild(zoomableCard(
    "Trailing P/E — change vs peak (%)",
    "Price divided by trailing-12-month reported (GAAP) earnings. " +
    "Each line is measured from that episode's own P/E peak month — " +
    "for 2000 that is April 1999 (34.00), for the current episode " +
    (F.own.pe ? monthLong(F.own.pe) : "n/a") + " (" + fx2(F.v.pe_at_own_peak) + "). " +
    (estMonths.length ? monthList(estMonths) +
      (estMonths.length > 1 ? " are" : " is") + " the publisher's estimate" +
      (estMonths.length > 1 ? "s" : "") + ", flagged in the data" +
      (F.v.pe_at_market_peak_estimated ? " — the P/E of " + fmt(F.v.pe_at_market_peak, 1) +
        " at the market-peak month is an estimate, not a published reading" : "") +
      ". " : "") + "Note " +
    "the 2007 line rises after its peak: earnings collapsed faster " +
    "than prices, so P/E went up while the market fell. That rise is " +
    "far larger than anything else on this chart, so the axis is " +
    "capped at +100%: the 2007 line leaves the top of the scale and " +
    "its true peak is labelled instead of being clipped silently.",
    view => repChart(data, (w) => w.monthly.months.map((x, i) => [x, w.monthly.pe[i]]),
      { yLabel: "change vs peak (%)", yDomain: [-100, 100], capLabel: true,
        callout: monthlyCallout(ep => ep.monthly_peak_months.pe), view }),
    provenanceHTML(src, "pe_trailing")));
  renderCapeAtPeak(data);
}

/* ---------------- each crisis against today ---------------- */

/* One row per past crisis, in the order the builder ranks them (the
   smallest gap between its daily path and today's comes first). The
   closest three open on load; the rest draw their charts when opened.
   These charts always show both lines: the episode legend above does
   not apply here. */
const matchOpen = new Map();
const MATCH_OPEN_ON_LOAD = 3;
/* On a phone these charts draw at their own size: the 1020px figure
   scaled down to the screen leaves its labels too small to read. */
const GEOM_NARROW = { width: 380, height: 280, ml: 46, mr: 10, mt: 14, mb: 40 };
const matchGeom = () => (window.innerWidth <= 560 ? GEOM_NARROW : GEOM);

function matchCharts(data, crisis) {
  const m = data.path_match, cur = m.current;
  /* Paths the bundle already holds for the charts above are named by
     window id rather than stored twice. */
  const points = p => {
    if (!p.window) return p;
    const d = data.representative.windows[p.window].daily;
    return { months: d.months, pct: d.nominal };
  };
  const past = points(crisis.path), now = points(cur.path);
  const pairData = {
    representative: {
      episodes: [
        { id: "past", label: crisis.label, peak_date: crisis.peak_date, status: "complete" },
        { id: "now", label: "Current", peak_date: cur.peak_date, status: "incomplete" },
      ],
      windows: { past, now },
    },
  };
  const upTo = max => p => p.months.map((x, i) => [x, p.pct[i]])
    .filter(d => max == null || (d[0] >= 0 && d[0] <= max));
  const label = () => (matchGeom() === GEOM ? `${shortDate(cur.latest_date)} · ` : "") +
    `${cur.latest_pct.toFixed(1)}%`;
  const lastMonth = now.months[now.months.length - 1];
  const key = (color, dash, text, date) =>
    `<span style="white-space:nowrap;margin-right:1.1rem"><span style="display:inline-block;width:1.6rem;border-top:3px ${dash} ${color};vertical-align:middle;margin-right:0.35rem"></span><strong>${esc(text)}</strong> ${esc(longDate(date))}</span>`;
  const legend = key(REP_COLORS.past, "solid", crisis.label, crisis.peak_date) +
    key(REP_COLORS.now, "dashed", "Current", cur.peak_date);
  const short = crisis.run_up_months < m.window_months
    ? ` Daily closes start ${crisis.run_up_months} months before this peak.` : "";
  const out = document.createDocumentFragment();
  out.appendChild(zoomableCard(
    `${crisis.label} and today: ${m.window_months} months before and after the peak`,
    legend + short,
    view => repChart(pairData, upTo(null),
      { yLabel: "change vs peak (%)", callout: label, view,
        geom: matchGeom(), peakLabel: false })));
  out.appendChild(zoomableCard(
    `${crisis.label} and today: the first year after the peak`, legend,
    view => repChart(pairData, upTo(12),
      { yLabel: "change vs peak (%)", annotate: false, fullX: [0, 12],
        callout: lastMonth <= 12 ? label : null, view,
        geom: matchGeom(), peakLabel: false })));
  return out;
}

function renderPathMatch(data) {
  const el = document.getElementById("path-match");
  const m = data.path_match;
  if (!el) return;
  const sec = document.getElementById("path-match-sec");
  if (sec) sec.hidden = !m;
  if (!m) return;
  const list = m.crises;
  const [first, second] = list;
  const least = f => list.reduce((a, b) => (f(b) < f(a) ? b : a));
  const pp = v => v.toFixed(1);
  const runUp = least(c => c.gap_run_up_pp);
  let detail;
  if (m.current.since_peak_scored) {
    const since = least(c => c.gap_since_peak_pp);
    detail = runUp === since
      ? `It is the closest both in the run-up (${pp(runUp.gap_run_up_pp)} points) and since the peak (${pp(since.gap_since_peak_pp)}).`
      : `In the run-up alone ${esc(runUp.label)} is closest (${pp(runUp.gap_run_up_pp)} points); since the peak alone it is ${esc(since.label)} (${pp(since.gap_since_peak_pp)}).`;
  } else {
    detail = `The current peak is only ${m.current.days_since_peak} days old, so the order rests on the run-up alone.`;
  }
  const lows = list.slice(0, 3).map(c => c.low_pct);
  el.innerHTML =
    `<p class="mom-read"><strong>${esc(first.label)} is the closest match to today.</strong> ` +
    `Its path is typically ${pp(first.gap_pp)} percentage points from today's; next is ${esc(second.label)} at ${pp(second.gap_pp)}. ${detail}</p>` +
    `<p class="blurb">A close match is not a forecast. Within ${m.window_months} months of the three closest peaks, the worst closes ranged from ${pp(Math.max(...lows))}% to ${pp(Math.min(...lows))}%.</p>` +
    `<div class="match-head"><span></span><span>Crisis and peak</span><span>Gap, points</span><span class="match-low">Later low</span></div>`;
  const widest = Math.max(...list.map(c => c.gap_pp));
  list.forEach((c, i) => {
    const row = document.createElement("details");
    row.className = "match-row";
    row.innerHTML = `<summary><span class="match-rank">${i + 1}</span>` +
      `<span><strong>${esc(c.label)}</strong> <span class="match-date">${esc(monthLabel(c.peak_date))}</span></span>` +
      `<span class="match-gap"><span class="match-bar" style="width:${(c.gap_pp / widest * 52).toFixed(1)}%"></span>${pp(c.gap_pp)}</span>` +
      `<span class="match-low">${pp(c.low_pct)}%</span></summary><div></div>`;
    const body = row.lastElementChild;
    const draw = () => {
      if (row.open && !body.childElementCount) body.appendChild(matchCharts(data, c));
    };
    row.open = matchOpen.has(c.id) ? matchOpen.get(c.id) : i < MATCH_OPEN_ON_LOAD;
    draw();
    row.addEventListener("toggle", () => { matchOpen.set(c.id, row.open); draw(); });
    el.appendChild(row);
  });
  el.insertAdjacentHTML("beforeend",
    `<p class="blurb" style="margin-top:0.8rem">${esc(m.method)}</p>` +
    provenanceHTML(data.meta.sources, "price_daily"));
}

function capeRankSentence(data) {
  const eps = data.representative.episodes.filter(e => e.cape_at_peak_month != null);
  const cur = eps.find(e => e.status === "incomplete");
  if (!cur) return "";
  const above = eps.filter(e => e !== cur && e.cape_at_peak_month > cur.cape_at_peak_month);
  const where = above.length === 0 ? "above every other peak charted here"
    : "above every peak charted here except " + above.map(e =>
        `${e.label} (${fx2(e.cape_at_peak_month)}, ${monthLong(e.monthly_peak_months.cape)})`).join(" and ");
  return `The current episode prints ${fx2(cur.cape_at_peak_month)} ` +
    `(${monthLong(cur.monthly_peak_months.cape)}) — ${where}. `;
}

function renderCapeAtPeak(data) {
  const host = document.getElementById("cape-peak");
  /* Levels: the CAPE value at each episode's own CAPE peak month,
     carried on the episode rows by the builder as
     cape_at_peak_month (the monthly series itself is not in the
     bundle, and the window value at month 0 is 0 by construction). */
  const withLevels = data.representative.episodes
    .filter(ep => !hiddenEpisodes.has(ep.id))
    .map(ep => ({
      peak: ep.label, cape: ep.cape_at_peak_month,
      current: ep.status === "incomplete",
      date: ep.monthly_peak_months.cape,
    }))
    .filter(d => d.cape != null);
  const capeFull = withLevels.length
    ? niceDomain(0, Math.max(...withLevels.map(d => d.cape))) : [0, 1];
  const makeFig = (view) => {
    if (!withLevels.length) return null;
    const fig = basePlot({
    width: 1020, height: 340,
    marginLeft: 90, marginRight: 20, marginTop: 14, marginBottom: 40,
    x: { label: "CAPE at peak", grid: true, tickSize: 0,
      domain: view && view.x ? view.x : capeFull },
    /* The y values are episode names — an ordinal scale. Say so
       explicitly: otherwise Plot warns that "1929" and "1987" look
       like numbers, and renders its warning badge on this chart. */
    y: { label: null, grid: false, tickSize: 0, type: "point" },
    marks: [
      /* One dot mark for all seven episodes, not two marks split by
         current/completed: with two marks, the first mark's sort
         fixed the y domain to its six episodes and the current
         episode's dot (41.00) was silently dropped from the chart
         even though the text above it quotes the value. */
      Plot.dot(withLevels, {
        x: "cape", y: "peak", r: d => d.current ? 7 : 5,
        fill: d => d.current ? CURRENT_COLOR : T().accent,
        stroke: T().card, strokeWidth: 1.5,
        sort: { y: "x", reverse: true },
        title: d => `${d.peak} (${d.date}${d.current ? ", latest high" : ""})\nCAPE at peak: ${fmt(d.cape, 2)}`,
      }),
      Plot.text(withLevels, {
        x: "cape", y: "peak", text: d => fmt(d.cape, 1),
        dx: 14, textAnchor: "start", fontSize: 11, fill: T().muted,
        sort: { y: "x", reverse: true },
      }),
    ],
    });
    /* Zoom wrapper mapping: x is CAPE level here, not months; the
       y scale is ordinal episode names, so there is no y zoom. */
    fig.__xDomain = view && view.x ? view.x : capeFull;
    fig.__yDomain = null;
    fig.__geom = { width: 1020, height: 340, ml: 90, mr: 20, mt: 14, mb: 40 };
    return fig;
  };
  host.appendChild(zoomableCard(
    "CAPE at each peak — was the market expensive?",
    "One dot per representative episode, at its own CAPE peak month. " +
    capeRankSentence(data) + "The full " +
    "eighteen-crisis levels are in the table below.",
    makeFig, provenanceHTML(data.meta.sources, "cape"), "CAPE"));
}

function renderMacro(data) {
  const host = document.getElementById("macro");
  host.innerHTML = repLegend(data);
  const peakMonthOf = ep => ep.peak_date.slice(0, 7) + "-01";
  host.appendChild(zoomableCard(
    "Unemployment around market peaks",
    "Civilian unemployment rate, percent, in the same ±36-month " +
    "windows around each market peak. The 1929 line is missing — the " +
    "series starts in 1948. Nulls where the series had not started; " +
    "never backfilled.",
    view => repChart(data, (w) => w.macro.months.map((x, i) => [x, w.macro.unrate[i]]),
      { yLabel: "unemployment rate (%)", pct: false, annotate: false,
        callout: (last, ep) => {
          const when = monthLabel(addMonths(peakMonthOf(ep), Math.round(last.x)));
          return `${when} · ${fmt(last.v, 1)}%`;
        }, view }),
    provenanceHTML(data.meta.sources, "unrate")));
  host.appendChild(zoomableCard(
    "Federal funds rate around market peaks",
    "Effective federal funds rate, percent. The 1929 line is missing — " +
    "the series starts in July 1954, after 1929's whole window. Nulls " +
    "where the series had not started; never backfilled.",
    view => repChart(data, (w) => w.macro.months.map((x, i) => [x, w.macro.fedfunds[i]]),
      { yLabel: "federal funds rate (%)", pct: false, annotate: false,
        callout: (last, ep) => {
          const when = monthLabel(addMonths(peakMonthOf(ep), Math.round(last.x)));
          return `${when} · ${fmt(last.v, 2)}%`;
        }, view }),
    provenanceHTML(data.meta.sources, "fedfunds")));
  host.appendChild(zoomableCard(
    "CPI inflation around market peaks",
    "Year-on-year percent change in NSA CPI. Null where the October " +
    "2025 CPI was never published (it enters both the October 2025 " +
    "and October 2026 readings).",
    view => repChart(data, (w) => w.macro.months.map((x, i) => [x, w.macro.cpi_yoy[i]]),
      { yLabel: "CPI inflation, YoY (%)", pct: false, annotate: false,
        callout: (last, ep) => {
          const when = monthLabel(addMonths(peakMonthOf(ep), Math.round(last.x)));
          return `${when} · ${fmt(last.v, 1)}%`;
        }, view }),
    provenanceHTML(data.meta.sources, "cpi")));
}

/* Price only (default) or total return with dividends reinvested.
   The total-return fields exist only once a run has read Shiller's
   dividends; without them the switch is not shown. */
let CRISIS_TR = false;

function crisisTable(data) {
  const el = document.getElementById("crisis-table");
  const repByMonth = {};
  for (const [id, month] of Object.entries(REP_TABLE_MONTH)) {
    repByMonth[month] = REP_COLORS[id];
  }
  const incomplete = data.crises.find(c => c.status === "incomplete");
  if (incomplete) repByMonth[incomplete.peak.slice(0, 7)] = REP_COLORS.r2026;
  /* The table's depths are monthly-average falls; the charts plot
     daily closes, so the same episode reads differently in the two
     places. State the daily-close fall on the latest-high row so a
     reader can see why the numbers differ. */
  const cur = data.meta.current_episode || {};
  const dailyPct = (cur.latest_daily_close != null && cur.record_daily_close)
    ? (cur.latest_daily_close / cur.record_daily_close - 1) * 100 : null;
  const rows = data.crises.map(c => {
    const color = c.status === "incomplete" ? CURRENT_COLOR
      : (repByMonth[c.peak.slice(0, 7)] || UNCHARTED_COLOR);
    const useTr = CRISIS_TR && c.depth_pct_tr != null;
    const status = useTr ? c.regain_status_tr : c.regain_status;
    const months = useTr ? c.months_to_regain_peak_tr : c.months_to_regain_peak;
    const depthV = useTr ? c.depth_pct_tr : c.depth_pct;
    const regain = (status === "regained"
      ? String(months)
      : status === "not yet" ? "not yet" : "incomplete") +
      (useTr && c.dividends_estimated ? " †" : "");
    const context = c.status === "incomplete" && dailyPct != null
      ? `${c.context} Depth is on monthly averages — on daily closes ` +
        `the fall to ${shortDate(cur.latest_daily_close_date)} is ` +
        `${fmtSigned(dailyPct, 1)}%.`
      : c.context;
    return `<tr>
      <td><span class="swatch" style="background:${color}"></span><strong>${esc(c.peak.slice(0, 7))}</strong>${c.status === "incomplete" ? " <span class='state-pill state-on'>latest high</span>" : ""}</td>
      <td>${c.trough ? esc(c.trough.slice(0, 7)) : "—"}</td>
      <td class="num neg">${fmt(depthV, 2)}%${useTr && c.dividends_estimated ? " †" : ""}</td>
      <td class="num">${c.months_to_trough != null ? c.months_to_trough : "—"}</td>
      <td class="num">${regain}</td>
      <td class="num">${c.cape_at_peak != null ? fmt(c.cape_at_peak, 2) : "n/a"}</td>
      <td class="num">${c.pe_at_peak != null ? fmt(c.pe_at_peak, 2) + (c.pe_at_peak_estimated ? " *" : "") : "n/a"}</td>
      <td>${esc(context)}</td>
    </tr>`;
  }).join("");
  const hasTr = data.crises.some(c => c.depth_pct_tr != null);
  if (!hasTr) CRISIS_TR = false;
  const divLast = (data.meta.data_edges || {}).dividend_last;
  const toggle = hasTr ? `<p class="blurb mode-switch" role="group" aria-label="Price only or with dividends">
    <button type="button" class="legend-reset" data-crisis-tr="0" aria-pressed="${!CRISIS_TR}">Price only</button>
    <button type="button" class="legend-reset" data-crisis-tr="1" aria-pressed="${CRISIS_TR}">With dividends reinvested</button>
  </p>` : "";
  const trNote = CRISIS_TR
    ? `<p class="blurb">Showing total return: the same peak months, with Shiller's
    dividends paid monthly and reinvested. Depth is the deepest fall of that index
    below its peak-month level, and months to regain count until it is back there.
    Trough and months to trough stay on price.${divLast
      ? ` † Dividends after ${esc(monthLong(divLast))} are not yet published and are held at that month's rate.` : ""}</p>`
    : "";
  el.innerHTML = toggle + `<table class="pulse-table">
    <thead><tr><th>Peak</th><th>Trough</th><th class="num">Depth</th>
    <th class="num">Months to trough</th><th class="num">Months to regain peak</th>
    <th class="num">CAPE at peak</th><th class="num">P/E at peak</th><th>Context</th></tr></thead>
    <tbody>${rows}</tbody></table>
    <p class="blurb">* P/E at peak is the publisher's estimate. Depth is the
    peak-to-trough fall in the monthly-average nominal price. The
    latest-high row states its daily-close fall in its context column
    — the charts above plot daily closes, so the same episode reads
    differently there. "Months to
    regain peak" counts to the first month whose price is at or above the
    peak price. The color chip marks the seven charted episodes in their
    chart colors; the other rows are grey. The 2020 (COVID) episode has
    no row here — it misses the 20% rule on monthly averages — but it is
    plotted in the charts above from daily closes.</p>` + trNote;
  el.querySelectorAll("[data-crisis-tr]").forEach(b => b.addEventListener("click", () => {
    CRISIS_TR = b.dataset.crisisTr === "1";
    crisisTable(data);
  }));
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
  host.appendChild(zoomableCard(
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
    view => repChart(data, (w) => (w.gdp.gdpc1_pc || []).map((v, i) => [w.gdp.months[i], v]),
      { yLabel: "change vs peak (%)",
        callout: (last, ep) => qtrLabel(ep, last), view }),
    provenanceHTML(g.meta.sources, "gdpc1")));
  host.appendChild(zoomableCard(
    "Real GDP (aggregate) — change vs peak (%)",
    "The same six episodes, aggregate real GDP rather than per " +
    "capita — its own chart, on the same months-from-peak axis and " +
    "the same percent-change scale, so the two read side by side " +
    "without sharing a chart.",
    view => repChart(data, (w) => (w.gdp.gdpc1 || []).map((v, i) => [w.gdp.months[i], v]),
      { yLabel: "change vs peak (%)",
        callout: (last, ep) => qtrLabel(ep, last), view }),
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
  host.appendChild(zoomableCard(
    "Maddison GDP per capita — change vs peak (%)",
    "The one representative episode before 1947: 1929. Annual data, " +
    "yearly observations plotted at their month offsets from the peak " +
    "year (−36 to +36 months, 12 months apart); the line's peak sits " +
    "at month 0. " +
    esc(g.meta.break_note || ""),
    view => repChart(data, (w) => (w.gdp.gdppc || []).map((v, i) => [w.gdp.months[i], v]),
      { yLabel: "change vs peak (%)",
        callout: null, view }),
    provenanceHTML(g.meta.sources, "gdppc")));
  host.appendChild(zoomableCard(
    "MeasuringWorth real GDP (aggregate) — change vs peak (%)",
    "The MeasuringWorth aggregate as a cross-check on the Maddison " +
    "per-capita chart above — its own chart, on the same " +
    "months-from-peak axis and the same percent-change scale, not a " +
    "second line on the same chart.",
    view => repChart(data, (w) => (w.gdp.mw_real_gdp || []).map((v, i) => [w.gdp.months[i], v]),
      { yLabel: "change vs peak (%)",
        callout: null, view }),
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

/* ---------------- top-line answer + marker dashboard ----------------
   Rendered at the top of the page, above the charts, from
   data.context.top_line and data.context.marker_dashboard — both
   recomputed by the builder at every daily build, never hardcoded.
   fmt() returns "n/a" for null, so a missing value never renders
   as undefined or NaN; a marker with no direction history says so
   in its own cell. */
function renderTopLine(data) {
  const host = document.getElementById("top-line");
  const dashHost = document.getElementById("marker-dashboard");
  const ctx = data.context;
  if (!ctx || !ctx.top_line) {
    host.innerHTML = `<p class="blurb">The top-line answer could not be built
      on this run — see the build status in <code>data/crises/_meta.json</code>.</p>`;
    dashHost.innerHTML = "";
    return;
  }
  const tl = ctx.top_line;
  host.innerHTML = `<div class="answer-box">
    <p class="answer-headline">${esc(tl.headline)}</p>
    <p class="answer-text">${esc(tl.answer)}</p>
    <p class="blurb">As of ${esc(shortDate(tl.as_of))}, ${esc(tl.as_of.slice(0, 4))}.
      The rule behind this answer and the marker definitions are in the
      <a href="methodology.md">methodology</a>.</p>
  </div>`;
  const rows = (ctx.marker_dashboard || []).map(m => {
    const now = `${fmt(m.current, m.digits)}${m.unit || ""}` +
      (m.current_date_label ? ` (${esc(m.current_date_label)})` : "");
    const status = m.fired
      ? `<span class="state-pill state-on">Fired</span>` : "Not fired";
    let dir;
    if (m.week_ago != null && m.month_ago != null) {
      dir = `${fmt(m.week_ago, m.digits)}${m.unit || ""} a week ago` +
        (m.week_ago_label ? ` (${esc(m.week_ago_label)})` : "") +
        `, ${fmt(m.month_ago, m.digits)}${m.unit || ""} a month ago` +
        (m.month_ago_label ? ` (${esc(m.month_ago_label)})` : "") +
        ` — ${esc(m.direction || "—")} on the week`;
    } else if (m.month_ago != null) {
      dir = `${fmt(m.month_ago, m.digits)}${m.unit || ""} a month ago` +
        (m.month_ago_label ? ` (${esc(m.month_ago_label)})` : "") +
        ` — ${esc(m.direction || "—")}; no weekly value (monthly series)`;
    } else {
      dir = esc(m.week_ago_note || "No direction history in the bundle.");
    }
    return `<tr>
      <td><strong>${esc(m.label)}</strong></td>
      <td class="num">${now}</td>
      <td>${esc(m.threshold_label)}</td>
      <td>${status}</td>
      <td>${dir}</td>
    </tr>`;
  }).join("");
  dashHost.innerHTML = `<table class="pulse-table">
    <thead><tr><th>Marker</th><th class="num">Now</th><th>Threshold that fires it</th><th>Status</th><th>Direction</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

/* ---------------- what changed ----------------
   The current episode's own motion since a week ago, one or two
   lines directly under the answer box, from
   data.context.what_changed — recomputed by the builder at every
   daily build from the daily closes, never hardcoded. The text is
   the builder's, so the motion word cannot drift from the stated
   threshold rule. */
function renderWhatChanged(data) {
  const host = document.getElementById("what-changed");
  const ctx = data.context;
  const wc = ctx && ctx.what_changed;
  if (!wc || !wc.text) {
    host.innerHTML = `<p class="blurb">The what-changed note could not be built
      on this run — see the build status in <code>data/crises/_meta.json</code>.</p>`;
    return;
  }
  host.innerHTML = `<p class="what-changed">${esc(wc.text)}</p>`;
}

/* ---------------- what would change the answer ----------------
   The conditions under which the current episode would start to
   look like a real crash path, rendered from
   data.context.what_would_change — recomputed by the builder at
   every daily build, never hardcoded. A fired condition carries
   the same pill as a fired marker; the intro and caveat are the
   builder's, so the prose cannot drift from the top-line rule. */
function renderWhatWouldChange(data) {
  const host = document.getElementById("what-would-change");
  const ctx = data.context;
  const wwc = ctx && ctx.what_would_change;
  if (!wwc) {
    host.innerHTML = `<p class="blurb">The trigger table could not be built
      on this run — see the build status in <code>data/crises/_meta.json</code>.</p>`;
    return;
  }
  const rows = (wwc.rows || []).map(r => {
    const status = r.fired
      ? `<span class="state-pill state-on">Fired</span>` : "Not fired";
    return `<tr>
      <td><strong>${esc(r.condition)}</strong>${r.marker ? " (marker)" : ""}</td>
      <td class="num">${esc(r.current)}</td>
      <td>${esc(r.trigger)}</td>
      <td>${esc(r.distance)}</td>
      <td>${status}</td>
      <td>${esc(r.meaning)}</td>
    </tr>`;
  }).join("");
  host.innerHTML = `<p class="blurb">${esc(wwc.intro)}</p>
    <table class="pulse-table">
      <thead><tr><th>Condition</th><th class="num">Now</th><th>Trigger</th><th>Distance to trigger</th><th>Status</th><th>What it would mean</th></tr></thead>
      <tbody>${rows}</tbody></table>
    <p class="blurb">${esc(wwc.caveat)} Thresholds and their basis are in the
      <a href="methodology.md">methodology</a>.</p>`;
}

/* ---------------- the 2022 false alarm ----------------
   2022 next to the current episode and next to 2000/2007, from
   data.context.false_alarm_2022 — recomputed by the builder at
   every daily build, never hardcoded. 2022 is a comparison
   column here, not an eighth charted line: the seven-episode
   set and the stated reason for leaving 2022 out of the charts
   are unchanged. The intro, table cells, headline, verdict
   text, and caveat are the builder's, so the prose cannot drift
   from the verdict rule. */
function renderFalseAlarm2022(data) {
  const host = document.getElementById("false-alarm-2022");
  const ctx = data.context;
  const fa = ctx && ctx.false_alarm_2022;
  if (!fa) {
    host.innerHTML = `<p class="blurb">The 2022 comparison could not be built
      on this run — see the build status in <code>data/crises/_meta.json</code>.</p>`;
    return;
  }
  const head = (fa.columns || [])
    .map(c => `<th>${esc(c.label)}</th>`).join("");
  const rows = (fa.rows || []).map(r => `<tr>
      <td><strong>${esc(r.mark)}</strong></td>
      ${(r.values || []).map(v => `<td>${esc(v)}</td>`).join("")}
    </tr>`).join("");
  host.innerHTML = `<p class="blurb">${esc(fa.intro)}</p>
    <div class="answer-box">
      <p class="answer-headline">${esc(fa.headline)}</p>
      <p class="answer-text">${esc(fa.verdict_text)}</p>
    </div>
    <table class="pulse-table">
      <thead><tr><th>Mark</th>${head}</tr></thead>
      <tbody>${rows}</tbody></table>
    <p class="blurb">${esc(fa.caveat)} P/E marked * is a publisher's
      estimate. Definitions and the verdict rule are in the
      <a href="methodology.md">methodology</a>.</p>`;
}

/* ---------------- "Is this time different?" ----------------
   The context section: a comparison table (one row per dimension)
   plus one paragraph per dimension, all numbers from
   data.context — recomputed by the builder at every daily build,
   never hardcoded. The verdicts follow the rules stated in the
   methodology; the prose branches on them, so if the numbers move
   and a verdict flips, the paragraph flips with it. */
/* Base rate: every record-to-record fall of 10% or more since 1928,
   and how many reached 20%, from the bundle's base_rate block. */
function renderBaseRate(data) {
  const el = document.getElementById("base-rate");
  const b = data.base_rate;
  if (!el) return;
  if (!b) { const sec = document.getElementById("base-rate-sec"); if (sec) sec.hidden = true; return; }
  const d = b.as_deep_as_current, a = b.all_10pct, m = b.as_deep_since_1950;
  const ci = x => x.wilson_95_pct ? `${x.wilson_95_pct[0]}% to ${x.wilson_95_pct[1]}%` : "n/a";
  const yr = s => s.slice(0, 4);
  const near = (b.near_misses || []).slice().sort((x, y) => x.low_pct - y.low_pct)
    .map(n => `${yr(n.peak_date)} (${fmtSigned(n.low_pct, 1)}%)`).join(", ");
  const cur = b.current || {};
  const lead = cur.in_progress
    ? `<p class="mom-read"><strong>Of the ${d.n} falls from a record that got as deep as today's ${fmtSigned(d.threshold_pct, 1)}%, ${d.k} went on to fall 20% or more (${d.share_pct}%).</strong> With so few cases the true rate could be anywhere from about ${ci(d)}.</p>`
    : `<p class="mom-read"><strong>The market is not 10% below its record, so no fall is in progress by this count.</strong></p>`;
  const rows = b.falls.map(f => `<tr${f.became_crash ? ' class="neg"' : ""}>
      <td>${esc(shortDate(f.peak_date))}, ${yr(f.peak_date)}</td>
      <td class="num">${fmtSigned(f.low_pct, 1)}%</td>
      <td>${f.became_crash ? `Yes, −20% on ${esc(shortDate(f.cross20_date))}, ${yr(f.cross20_date)}`
        : `No, new record ${esc(shortDate(f.regain_date))}, ${yr(f.regain_date)}`}</td></tr>`).join("");
  el.innerHTML = lead +
    `<p class="blurb">Counting every fall of 10% or more from a record since 1928, ${a.k} of ${a.n} became crashes (${a.share_pct}%). ` +
    `Since 1950, ${m.k} of the ${m.n} that got as deep as today's fall did (${m.share_pct}%). ` +
    (b.median_days_to_20_from_current_depth != null
      ? `Those that became crashes took a median of ${b.median_days_to_20_from_current_depth} days to get from today's depth to −20%. ` : "") +
    (near ? `The closest misses: ${near}. ` : "") +
    `This is a base rate, not a forecast: it leaves out valuation, credit and the economy, which the sections around it weigh.</p>` +
    `<details><summary>All ${b.falls.length} falls of 10% or more from a record</summary>` +
    `<table class="pulse-table"><thead><tr><th>Record</th><th class="num">Deepest fall</th><th>Became a crash?</th></tr></thead>` +
    `<tbody>${rows}</tbody></table>` +
    `<p class="blurb">${esc(b.definition)} Daily closes through ${esc(b.as_of)}.</p></details>`;
}

/* Recession split: falls as deep as today's, with and without an
   NBER recession, then the real-time recession measures and what
   they imply for this fall. */
function renderRecession(data) {
  const el = document.getElementById("recession");
  const r = data.recession;
  if (!el) return;
  if (!r) { const sec = document.getElementById("recession-sec"); if (sec) sec.hidden = true; return; }
  const d = r.as_deep_as_current, a = r.all;
  const wr = d.with_recession, nr = d.without_recession;
  const ci = x => x.wilson_95_pct ? `${x.wilson_95_pct[0]}% to ${x.wilson_95_pct[1]}%` : "n/a";
  const s = r.signals || {};
  const items = [];
  if (s.curve) items.push(`<li><strong>Yield curve:</strong> the 10-year Treasury yield is ${fmt(Math.abs(s.curve.spread_pp), 2)} points ${s.curve.spread_pp >= 0 ? "above" : "below"} the 3-month bill (${esc(monthLong(s.curve.month))}). A model fitted on this gap since 1959 puts the odds of being in a recession a year from now at ${s.curve.model_prob_pct}%.${s.curve.inverted_months_last_24 ? ` The curve was inverted in ${s.curve.inverted_months_last_24} of the last 24 months, most recently ${esc(monthLong(s.curve.last_inverted_month))}.` : ""}</li>`);
  if (s.sahm) items.push(`<li><strong>Sahm rule:</strong> unemployment's 3-month average is ${s.sahm.gap >= 0 ? fmt(s.sahm.gap, 2) + " points above" : fmt(-s.sahm.gap, 2) + " points below"} its low of the past year (${esc(monthLong(s.sahm.month))}). It ${s.sahm.triggered ? "<strong>has triggered</strong>" : "signals a recession"} at 0.5.</li>`);
  if (s.claims) items.push(`<li><strong>Jobless claims:</strong> ${s.claims.level.toLocaleString("en-US")} a week in ${esc(monthLong(s.claims.month))}, ${s.claims.above_low_pct >= 0 ? fmt(s.claims.above_low_pct, 1) + "% above" : fmt(-s.claims.above_low_pct, 1) + "% below"} the lowest month of the past year.</li>`);
  if (s.chauvet_piger) items.push(`<li><strong>Recession probability from the economic data</strong> (Chauvet and Piger): ${fmt(s.chauvet_piger.prob_pct, 1)}% for ${esc(monthLong(s.chauvet_piger.month))}.</li>`);
  const im = r.implied;
  const implied = im ? `<p class="blurb">Weighting the two shares by the yield curve's ${im.recession_prob_pct}% gives about <strong>${im.crash_pct}%</strong> odds that this fall becomes a crash: ${im.if_recession_pct}% if a recession comes, ${im.if_no_recession_pct}% if it doesn't. Each share rests on about ten cases, so read this as a rough guide, not a forecast.</p>` : "";
  const yr = x => x.slice(0, 4);
  const rows = r.falls.map(f => `<tr${f.became_crash ? ' class="neg"' : ""}>
      <td>${esc(shortDate(f.peak_date))}, ${yr(f.peak_date)}</td>
      <td class="num">${fmtSigned(f.low_pct, 1)}%</td>
      <td>${f.became_crash ? "Yes" : "No"}</td>
      <td>${f.recession ? `Yes, from ${esc(monthLong(f.recession_start))}` : "No"}</td></tr>`).join("");
  el.innerHTML =
    `<p class="mom-read"><strong>Of the ${wr.n + nr.n} falls as deep as today's, ${wr.k} of the ${wr.n} that came with a recession became crashes, against ${nr.k} of the ${nr.n} without one.</strong> With so few cases the true rates could be anywhere from about ${ci(wr)} with a recession and ${ci(nr)} without.</p>` +
    `<p class="blurb">Across all ${a.with_recession.n + a.without_recession.n} falls of 10% or more, the split is ${a.with_recession.k} of ${a.with_recession.n} against ${a.without_recession.k} of ${a.without_recession.n}. ${esc(r.caveat)}</p>` +
    (items.length ? `<p class="blurb"><strong>What the real-time measures say now:</strong></p><ul class="blurb">${items.join("")}</ul>` : "") +
    implied +
    `<details><summary>Each fall, and whether a recession overlapped it</summary>` +
    `<table class="pulse-table"><thead><tr><th>Record</th><th class="num">Deepest fall</th><th>Crash?</th><th>Recession between the record and the next one?</th></tr></thead><tbody>${rows}</tbody></table>` +
    `<p class="blurb">A recession counts when any NBER recession month falls between the record and the next record. Recession dates from FRED USREC through ${esc(monthLong(r.usrec_last))}.</p></details>`;
}

/* Closest past falls: the five falls whose state at the 10% mark was
   nearest today's, what each became, and the measures side by side. */
function renderAnalogs(data) {
  const el = document.getElementById("analogs");
  const a = data.analogs;
  if (!el) return;
  if (!a) { const sec = document.getElementById("analogs-sec"); if (sec) sec.hidden = true; return; }
  const byPeak = Object.fromEntries(a.falls.map(f => [f.peak_date, f]));
  const top = a.closest.map(p => byPeak[p]).filter(Boolean);
  const label = Object.fromEntries(a.features.map(f => [f.key, f.group]));
  const name = f => `${monthLong(f.peak_date.slice(0, 7) + "-01")}`;
  const crashes = top.filter(f => f.became_crash);
  const words = ["no", "one", "two", "three", "four", "five", "six", "seven"];
  const andList = xs => xs.length < 2 ? xs.join("") : xs.slice(0, -1).join(", ") + " and " + xs[xs.length - 1];
  const lead = `<p class="mom-read"><strong>The ${words[top.length] || top.length} past falls that looked most like this one when they reached −10% are ${andList(top.map(name))}. ${crashes.length === 0 ? "None of them" : crashes.length === 1 ? "One of them, " + name(crashes[0]) + "," : crashes.length + " of them"} became a crash.</strong></p>`;
  const lines = top.map(f => `<li><strong>${esc(name(f))}:</strong> ${f.became_crash ? `became a crash, ${fmtSigned(f.low_pct, 1)}% at its low` : `stopped at ${fmtSigned(f.low_pct, 1)}%`}. Closest on ${f.closest_on.map(k => label[k]).join(", ")}; furthest on ${f.furthest_on.map(k => label[k]).join(" and ")}.</li>`).join("");
  const val = (v, key) => v == null ? "n/a" : key === "days_to_10" ? String(Math.round(v)) : fmt(v, key === "cape" ? 1 : 2);
  const head = `<tr><th>Measure</th><th class="num">Now</th>${top.map(f => `<th class="num">${esc(f.peak_date.slice(0, 7))}</th>`).join("")}</tr>`;
  const body = a.features.map(ft => `<tr><td>${esc(ft.label)}</td><td class="num"><strong>${val(a.today.state[ft.key], ft.key)}</strong></td>${top.map(f => `<td class="num">${val(f.state[ft.key], ft.key)}</td>`).join("")}</tr>`).join("");
  el.innerHTML = lead +
    `<ul class="blurb">${lines}</ul>` +
    `<p class="blurb">Likeness is not a forecast: each comparison rests on a handful of measures taken in one month, and five neighbours are too few to set odds. It says which past episodes are worth reading closely.</p>` +
    `<details><summary>The measures, now and for the five closest falls</summary>` +
    `<div style="overflow-x:auto"><table class="pulse-table"><thead>${head}</thead><tbody>${body}</tbody></table></div>` +
    `<p class="blurb">${esc(a.method)} Today is measured at ${esc(monthLong(a.today.month))}, when the fall first closed 10% below its record. Recent P/E months are the publisher's estimates, which feed the earnings measure.</p></details>`;
}

/* Warning signs: on or off today, and how often past falls became
   crashes when each was on at the 10% mark. */
function renderWarnings(data) {
  const el = document.getElementById("warnings");
  const w = data.warnings;
  if (!el) return;
  if (!w) { const sec = document.getElementById("warnings-sec"); if (sec) sec.hidden = true; return; }
  const words = ["None", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"];
  const lower = x => x.charAt(0).toLowerCase() + x.slice(1);
  const andList = xs => xs.length < 2 ? xs.join("") : xs.slice(0, -1).join(", ") + " and " + xs[xs.length - 1];
  const on = w.signs.filter(s => s.today_on);
  const tested = w.signs.filter(s => s.when_on.n >= 3);
  const best = tested.slice().sort((a, b) => b.when_on.share_pct - a.when_on.share_pct)[0];
  const baseAll = data.base_rate && data.base_rate.all_10pct;
  const known = w.signs.filter(s => s.today_on != null).length;
  const lead = `<p class="mom-read"><strong>${words[on.length] || on.length} of the ${(words[known] || String(known)).toLowerCase()} warning signs ${on.length === 1 ? "is" : "are"} on today${on.length ? ": " + andList(on.map(s => lower(s.label))) : ""}.</strong> ` +
    (on.length ? on.map(s => `When ${lower(s.label)} showed at the 10% mark before, ${s.when_on.k} of ${s.when_on.n} falls became crashes.`).join(" ") : "") + `</p>`;
  const verdict = best && baseAll ? `<p class="blurb">None of these signs sorts crashes from corrections well at the 10% mark. Across all falls the crash rate is ${baseAll.share_pct}%. The best sign, ${lower(best.label)}, raised it to ${best.when_on.share_pct}% (${best.when_on.k} of ${best.when_on.n})${best.today_on ? ", and it is on today" : ", and it is off today"}. What separated crashes most was a recession, which the section above covers, and that usually shows in the data only after the 10% mark.</p>` : "";
  const cell = s => s.today_on == null ? "n/a" : s.today_on ? "<strong>On</strong>" : "Off";
  const pct = x => x.n ? `${x.k} of ${x.n}` : "—";
  const rows = w.signs.map(s => `<tr>
      <td>${esc(s.label)}<br><span class="blurb" style="font-size:0.8rem">${esc(s.rule)}</span></td>
      <td>${cell(s)}</td>
      <td class="num">${pct(s.when_on)}</td>
      <td class="num">${pct(s.when_off)}</td>
      <td class="num">${s.caught.k} of ${s.caught.n}</td></tr>`).join("");
  el.innerHTML = lead + verdict +
    `<div style="overflow-x:auto"><table class="pulse-table"><thead><tr><th>Sign</th><th>Today</th><th class="num">Crashes when on</th><th class="num">Crashes when off</th><th class="num">Crashes it caught</th></tr></thead><tbody>${rows}</tbody></table></div>` +
    `<p class="blurb">${esc(w.method)} Today is read at the fall's 10% mark, ${esc(longDate(w.today.cross10_date))}.</p>`;
}

function renderBackdrop(data) {
  const el = document.getElementById("backdrop");
  const b = data.backdrop;
  if (!el) return;
  if (!b) { const sec = document.getElementById("backdrop-sec"); if (sec) sec.hidden = true; return; }
  const words = ["none", "one", "two", "three", "four", "five", "six", "seven"];
  const n = x => words[x] || String(x);
  const andList = xs => xs.length < 2 ? xs.join("") : xs.slice(0, -1).join(", ") + " and " + xs[xs.length - 1];
  const now = b.rows.find(r => r.current);
  const past = b.rows.filter(r => !r.current);
  const t = b.today;
  const stance = s => s == null ? "n/a" : s === "raising" ? "Raising" : s === "cutting" ? "Cutting" : "Steady";
  const sgn = (v, d) => v == null ? "" : ` (${v > 0 ? "+" : v < 0 ? "−" : ""}${fmt(Math.abs(v), d)})`;
  const def = v => v == null ? "n/a" : v >= 0 ? `${fmt(v, 1)}% deficit` : `${fmt(-v, 1)}% surplus`;
  const pctv = (v, d) => v == null ? "n/a" : `${fmt(v, d)}%`;
  const parts = [];
  if (now.deficit_pct_gdp != null && t.deficit_larger_before) {
    const k = t.deficit_larger_before.k;
    parts.push(k === 0
      ? `The federal deficit going in (${fmt(now.deficit_pct_gdp, 1)}% of GDP in fiscal ${now.deficit_year}) is larger than before any of the ${n(t.deficit_larger_before.n)} past crises charted here, so the budget has less room to answer a downturn.`
      : `The federal deficit going in is ${fmt(now.deficit_pct_gdp, 1)}% of GDP (fiscal ${now.deficit_year}); ${n(k)} of the ${n(t.deficit_larger_before.n)} past crises began with one as large.`);
  }
  if (now.real_rate != null && t.real_rate_higher_before) {
    const k = t.real_rate_higher_before.k, m = t.real_rate_higher_before.n;
    const cutLower = past.filter(r => r.fed_after === "cutting" && r.cpi_yoy != null && now.cpi_yoy != null && r.cpi_yoy < now.cpi_yoy);
    const fed = now.fed_before === "steady" ? "has held the policy rate steady" : now.fed_before === "cutting" ? "has been cutting" : "has been raising";
    parts.push(`Over the past year the Fed ${fed}, at ${fmt(now.rate_at_peak, 2)}%, and with inflation at ${fmt(now.cpi_yoy, 1)}% the real rate is about ${fmt(now.real_rate, 1)}%. ${k === m ? "All" : n(k).charAt(0).toUpperCase() + n(k).slice(1) + " of the " + n(m)} past crises with a reading began with a higher real rate.` +
      (cutLower.length ? ` Inflation is higher now than it was when the Fed cut after ${andList(cutLower.map(r => r.short))}, which would make cutting harder.` : ""));
  }
  const lead = parts.length ? `<p class="mom-read"><strong>${esc(parts[0])}</strong> ${esc(parts.slice(1).join(" "))}</p>` : "";
  const rows = b.rows.map(r => `<tr${r.current ? ' style="font-weight:600"' : ""}>
      <td>${esc(r.label)}</td>
      <td>${stance(r.fed_before)}${sgn(r.rate_change_year_before, 2)}</td>
      <td class="num">${pctv(r.rate_at_peak, 2)}${r.rate_series === "bill_3m" ? "*" : ""}</td>
      <td class="num">${pctv(r.cpi_yoy, 1)}</td>
      <td class="num">${pctv(r.real_rate, 1)}</td>
      <td class="num">${pctv(r.unrate, 1)}</td>
      <td>${def(r.deficit_pct_gdp)}${r.deficit_year != null ? ` <span class="blurb" style="font-size:0.8rem">FY${r.deficit_year}${r.deficit_change_next_year != null ? `, then ${r.deficit_change_next_year > 0 ? "+" : r.deficit_change_next_year < 0 ? "−" : ""}${fmt(Math.abs(r.deficit_change_next_year), 1)}` : ""}</span>` : ""}</td>
      <td>${r.current ? (r.fed_after == null ? "n/a" : stance(r.fed_after) + " so far") : stance(r.fed_after)}${sgn(r.rate_change_after, 2)}</td>
      <td class="num">${r.unrate_change_after == null ? "n/a" : (r.unrate_change_after > 0 ? "+" : r.unrate_change_after < 0 ? "−" : "") + fmt(Math.abs(r.unrate_change_after), 1)}</td></tr>`).join("");
  const recNote = past.filter(r => r.recession_within_12m).map(r => r.short);
  el.innerHTML = lead +
    `<div style="overflow-x:auto"><table class="pulse-table"><thead><tr><th>Crisis</th><th>Fed, year before the peak</th><th class="num">Policy rate</th><th class="num">Inflation</th><th class="num">Real rate</th><th class="num">Unemployment</th><th>Federal budget</th><th>Fed, year after</th><th class="num">Unemployment change, year after</th></tr></thead><tbody>${rows}</tbody></table></div>` +
    `<p class="blurb">A recession began within a year of the peak in ${esc(andList(recNote))}. "Then" is the change in the deficit, in points of GDP, the following fiscal year. ${esc(b.method)}</p>`;
}

function renderContext(data) {
  const host = document.getElementById("context");
  const ctx = data.context;
  if (!ctx) {
    host.innerHTML = `<p class="blurb">The comparison could not be built
      on this run — see the build status in <code>data/crises/_meta.json</code>.</p>`;
    return;
  }
  const rep = data.representative;
  const eps = Object.fromEntries(
    (rep.episodes || []).map(e => [e.id, e]));
  const wins = rep.windows || {};
  const val = ctx.valuation;
  const valEp = Object.fromEntries(
    val.episodes.map(e => [e.id, e]));
  const depEp = Object.fromEntries(
    ctx.depth.episodes.map(e => [e.id, e]));
  const earnEp = Object.fromEntries(
    ctx.earnings.episodes.map(e => [e.id, e]));
  const macEp = Object.fromEntries(
    ctx.macro.episodes.map(e => [e.id, e]));
  const recEp = Object.fromEntries(
    ctx.recovery.episodes.map(e => [e.id, e]));
  const cur = ctx.current;
  const fin = ctx.financing;
  const fund = ctx.funding;
  const mac = ctx.macro;

  const rows = ctx.verdicts.map(v => `<tr>
    <td><strong>${esc(v.title)}</strong></td>
    <td>${esc(v.current)}</td>
    <td>${esc(v.analogue)}</td>
    <td><strong>${esc(v.verdict_label)}</strong></td>
  </tr>`).join("");
  const markers = ctx.markers;
  const markerLine = `<p class="blurb">Three markers would change the
    picture — a rising P/E, widening credit, rising unemployment.
    Right now: the P/E is ${markers.pe_rising ? "rising" : "falling, not rising"};
    HY OAS is ${fmt(fund.hy_oas.value, 2)}%, ${markers.hy_above_5 ? "above" : "below"} 5%;
    unemployment is ${fmt(mac.current_unrate_latest, 1)}%, ${markers.unemployment_rising ? "above" : "not above"} its peak-month level.
    ${Object.values(markers).some(Boolean) ? "One or more markers has fired — see the paragraphs below." : "None of the three has fired."}</p>`;

  /* Valuation. */
  const topCape = val.highest_cape;
  const dotVal = valEp.r2000;
  const covVal = valEp.r2020;
  const curVal = valEp.r2026;
  const below = Math.round((1 - val.cape_ratio_to_highest) * 100);
  const valPara = val.verdict === "similar"
    ? `<p><strong>Valuation.</strong> At the ${monthLabel(cur.peak_date.slice(0, 7) + "-01")} peak the market's CAPE was ${fmt(curVal.cape_at_market_peak, 1)} — the second-highest of the seven episodes, ${below}% below the dot-com peak of ${fmt(topCape.value, 1)} at its market peak (${fmt(dotVal.cape_at_own_peak, 1)} at its own peak month, ${monthLabel(eps.r2000.monthly_peak_months.cape)}). Trailing P/E was ${fmt(curVal.pe_at_market_peak, 1)}${curVal.pe_at_market_peak_estimated ? " (a publisher's estimate)" : ""}, third-highest after the dot-com's ${fmt(dotVal.pe_at_market_peak, 1)} and COVID's ${fmt(covVal.pe_at_market_peak, 1)}. Only 2000 was more expensive. By contrast 2007 peaked at CAPE ${fmt(valEp.r2007.cape_at_market_peak, 1)} and P/E ${fmt(valEp.r2007.pe_at_market_peak, 1)}, 1987 at ${fmt(valEp.r1987.cape_at_market_peak, 1)} and ${fmt(valEp.r1987.pe_at_market_peak, 1)}, 1973 at ${fmt(valEp.r1973.cape_at_market_peak, 1)} and ${fmt(valEp.r1973.pe_at_market_peak, 1)} — ordinary valuations by this measure.</p>`
    : `<p><strong>Valuation.</strong> At the ${monthLabel(cur.peak_date.slice(0, 7) + "-01")} peak the market's CAPE was ${fmt(curVal.cape_at_market_peak, 1)} and trailing P/E ${fmt(curVal.pe_at_market_peak, 1)}${curVal.pe_at_market_peak_estimated ? " (a publisher's estimate)" : ""} — below the dot-com peak of ${fmt(topCape.value, 1)} at its market peak (${fmt(dotVal.cape_at_own_peak, 1)} at its own peak month). The market was expensive, but not as expensive as the most expensive peak on record.</p>`;

  /* Depth and speed so far. */
  const depPara = `<p><strong>Depth and speed.</strong> Two months in, the current fall is ${fmtSigned(cur.drawdown_pct, 1)}% from the peak (low ${fmtSigned(cur.low_pct, 1)}% on ${shortDate(cur.low_date)}). At the same point the dot-com fall was ${fmtSigned(depEp.r2000.at_month_2, 1)}% (low ${fmtSigned(depEp.r2000.low_0_to_2, 1)}%) and the financial crisis ${fmtSigned(depEp.r2007.at_month_2, 1)}% (low ${fmtSigned(depEp.r2007.low_0_to_2, 1)}%) — the current path sits between the two slow grinds. It is nothing like the crashes at this point: 1929 was already ${fmtSigned(depEp.r1929.at_month_2, 1)}% at month +2, 1987 ${fmtSigned(depEp.r1987.at_month_2, 1)}%, COVID ${fmtSigned(depEp.r2020.at_month_2, 1)}%. But a ${fmtSigned(cur.low_pct, 1)}% low two months in is also what a routine correction looks like — 1973 was only ${fmtSigned(depEp.r1973.low_0_to_2, 1)}% at month +2 and still fell ${fmtSigned(eps.r1973.depth_pct, 1)}% before it was over. Depth at this point does not separate a slow grind from a correction.</p>`;

  /* Earnings. */
  const earn = ctx.earnings.current;
  const ref07 = ctx.earnings.reference_2007;
  const earnPara = ctx.earnings.verdict === "different"
    ? `<p><strong>Earnings.</strong> The fall so far is about prices, not earnings. Trailing P/E has compressed from ${fmt(earn.pe_at_peak, 1)} at the peak month to ${fmt(earn.pe_latest, 1)} in ${monthLabel(earn.pe_latest_date)}${earn.pe_latest_estimated ? " (a publisher's estimate)" : ""} — prices falling faster than trailing earnings. In 2007 the P/E rose from the peak (${fmt(ref07.pe_at_peak, 1)} to ${fmt(ref07.pe_at_month_2, 1)} by month +2, ${fmt(ref07.pe_at_month_12, 1)} by month +12) because earnings collapsed faster than prices; in 2000 it barely moved (${fmt(earnEp.r2000.pe_at_peak, 1)} to ${fmt(earnEp.r2000.pe_at_month_2, 1)}). If the P/E starts rising while prices fall, the story has changed to an earnings recession — that is the first marker to watch.</p>`
    : `<p><strong>Earnings.</strong> Trailing P/E has risen from ${fmt(earn.pe_at_peak, 1)} at the peak month to ${fmt(earn.pe_latest, 1)} in ${monthLabel(earn.pe_latest_date)}${earn.pe_latest_estimated ? " (a publisher's estimate)" : ""} — earnings are falling faster than prices, the 2007 pattern. In 2007 the P/E rose from the peak (${fmt(ref07.pe_at_peak, 1)} to ${fmt(ref07.pe_at_month_2, 1)} by month +2, ${fmt(ref07.pe_at_month_12, 1)} by month +12) for the same reason; in 2000 it barely moved (${fmt(earnEp.r2000.pe_at_peak, 1)} to ${fmt(earnEp.r2000.pe_at_month_2, 1)}). A rising P/E while prices fall is the first of the three markers — and it has fired.</p>`;

  /* What is being financed. */
  const fcfNeg = fin.firms_fcf_negative
    .map(f => `${f.firm.charAt(0).toUpperCase()}${f.firm.slice(1)} ${fmt(f.capex_ocf, 2)}×`)
    .join(", ");
  const finPara = fin.verdict === "mixed"
    ? `<p><strong>What is being financed.</strong> The AI buildout is bigger than the 2000 telecom boom and funded differently. The seven firms in the Fed-seven universe spent $${fmt(fin.fed7_capex_ttm_bn, 0)}bn on capital expenditure over the last twelve months — against $${fmt(fin.fed7_ocf_ttm_bn, 0)}bn of operating cash flow (${fmt(fin.capex_ocf * 100, 0)}%), leaving $${fmt(fin.fed7_fcf_ttm_bn, 0)}bn of free cash flow; their debt is $${fmt(fin.fed7_debt_bn, 0)}bn. The whole US telecom industry spent $${fmt(fin.telecom_2000.capex_2000_bn, 0)}bn at its 2000 peak. But the commitments behind the spending are large: $${fmt(fin.ecb8_off_balance_sheet_bn, 0)}bn of off-balance-sheet leases, purchase and take-or-pay commitments and guarantees across the eight ECB-eight firms — ${fmt(fin.commitments_ocf, 1)} times annual operating cash flow — and two firms already spend beyond their cash flow (${esc(fcfNeg)}, both free-cash-flow negative). In 2000 the spending was debt-funded and ended in bankruptcies; the one dangerous similarity is the supplier standing behind its customers — vendor financing of at least $${fmt(fin.telecom_2000.vendor_financing_1999_bn, 1)}bn in 1999, against Nvidia's $${fmt(fin.nvidia_guarantees_bn, 0)}bn of guarantees and $${fmt(fin.nvidia_neocloud_bn, 0)}bn of neocloud agreements in the bundle.</p>`
    : `<p><strong>What is being financed.</strong> The seven firms in the Fed-seven universe spent $${fmt(fin.fed7_capex_ttm_bn, 0)}bn on capital expenditure over the last twelve months — against $${fmt(fin.fed7_ocf_ttm_bn, 0)}bn of operating cash flow (${fmt(fin.capex_ocf * 100, 0)}%), so the buildout is now being funded beyond cash flow, the 2000 pattern. The whole US telecom industry spent $${fmt(fin.telecom_2000.capex_2000_bn, 0)}bn at its 2000 peak, debt-funded, and ended in bankruptcies. Commitments behind the spending are $${fmt(fin.ecb8_off_balance_sheet_bn, 0)}bn across the eight ECB-eight firms — ${fmt(fin.commitments_ocf, 1)} times annual operating cash flow.</p>`;

  /* How big is the buildout? The financing dollar figures on
     denominators: shares of nominal GDP, with the 2000 telecom
     buildout on the same scale. All values from
     ctx.financing.scale — recomputed by the builder at every
     daily build. */
  const scale = fin.scale;
  const scaleBlock = scale ? `<p><strong>How big is the buildout?</strong>
    Dollar figures alone do not say whether this is a bubble-sized
    claim on the economy or a manageable one, so here they are as
    shares of GDP. Nominal GDP was $${fmt(scale.gdp_bn, 0)}bn at an
    annual rate in ${esc(scale.gdp_quarter)} (${esc(scale.gdp_source)}).</p>
    <table class="pulse-table">
      <thead><tr><th>Buildout</th><th>Dollars</th><th>GDP denominator</th><th>Share of GDP</th></tr></thead>
      <tbody>
        <tr><td>AI capex, Fed-seven, last twelve months</td>
          <td>$${fmt(scale.capex_bn, 0)}bn</td>
          <td>$${fmt(scale.gdp_bn, 0)}bn (${esc(scale.gdp_quarter)}, annual rate)</td>
          <td><strong>${fmt(scale.capex_pct_gdp, 2)}%</strong></td></tr>
        <tr><td>AI commitments, ECB-eight, off balance sheet</td>
          <td>$${fmt(scale.commitments_bn, 0)}bn</td>
          <td>$${fmt(scale.gdp_bn, 0)}bn (${esc(scale.gdp_quarter)}, annual rate)</td>
          <td><strong>${fmt(scale.commitments_pct_gdp, 2)}%</strong></td></tr>
        <tr><td>Telecom capex at its 2000 peak</td>
          <td>$${fmt(scale.telecom_capex_bn, 0)}bn</td>
          <td>$${fmt(scale.telecom_gdp_bn, 0)}bn (${esc(String(scale.telecom_gdp_year))} annual GDP)</td>
          <td><strong>${fmt(scale.telecom_pct_gdp, 2)}%</strong></td></tr>
      </tbody></table>
    <p>${esc(scale.interpretation)} ${esc(scale.caveat)}
    ${esc(scale.market_cap_note)}</p>` : "";

  /* Concentration in the largest names. The live figure is the
     momentum bundle's SPY top-10 gauge (ten largest holding
     lines); the 2000 figures are the documented anchor in
     ctx.concentration — no series on this site reaches 2000, so
     this is a cited two-point comparison, not a chart. */
  const conc = ctx.concentration;
  const concPara = conc && conc.current_pct != null ? `<p><strong>Concentration.</strong> The ten largest holdings are ${fmt(conc.current_pct, 1)}% of SPY (${shortDate(conc.current_date)}). At the dot-com peak the ten largest companies were about ${fmt(conc.peak_2000_pct, 0)}% of the S&amp;P 500, and ${fmt(conc.ye_2000_pct, 1)}% at the end of 2000 — so the index is ${conc.gap_vs_peak_pp > 0 ? `${fmt(conc.gap_vs_peak_pp, 1)} points more concentrated than at the 2000 peak` : "no more concentrated than at the 2000 peak"}. ${esc(conc.caveat)} Sources: ${esc(conc.source)}</p>` : "";

  /* Credit and funding stress. */
  const anchors = fund.anchors;
  const cpStale = fund.cp_ois.stale && fund.fra_ois.stale;
  const fundPara = fund.verdict === "different"
    ? `<p><strong>Credit and funding.</strong> Credit is calm. High-yield spreads are ${fmt(fund.hy_oas.value, 2)}% (${shortDate(fund.hy_oas.date)}), investment-grade ${fmt(fund.ig_oas.value, 2)}%, BBB ${fmt(fund.bbb_oas.value, 2)}%; the OFR Financial Stress Index is ${fmt(fund.ofr_fsi.value, 2)} (${shortDate(fund.ofr_fsi.date)}), well below its average of zero; the cross-currency basis is +${fmt(fund.xccy_basis.value, 1)}bp (${shortDate(fund.xccy_basis.date)}), no dollar shortage. That is calmer than at the 2000 peak (HY OAS ${fmt(anchors.jan_2000_pct, 2)}% in January 2000 and already widening) and roughly where 2007 was before it widened — ${fmt(anchors.jun_2007_low_pct, 2)}% at its tightest in June 2007, crossing 4% by end-July. The 2007 lesson is that the tightest spread in history preceded the widest (${fmt(anchors.dec_2008_peak_pct, 2)}% in December 2008) by eighteen months.${cpStale ? ` Two funding gauges are stopped, not calm: the CP–OIS proxy (last print ${fmt(fund.cp_ois.value, 2)} on ${shortDate(fund.cp_ois.date)}) and the FRA–OIS proxy (${fmt(fund.fra_ois.value, 2)} on ${shortDate(fund.fra_ois.date)}) — FRED halted the underlying CP series, so they carry no current signal.` : ""} The markers that would change this verdict: HY OAS above 5% (nervous) or 8% (something breaking).</p>`
    : `<p><strong>Credit and funding.</strong> High-yield spreads are ${fmt(fund.hy_oas.value, 2)}% (${shortDate(fund.hy_oas.date)}), investment-grade ${fmt(fund.ig_oas.value, 2)}%, BBB ${fmt(fund.bbb_oas.value, 2)}%; the OFR Financial Stress Index is ${fmt(fund.ofr_fsi.value, 2)} (${shortDate(fund.ofr_fsi.date)}). Spreads have widened past the calm range — the 2000 peak was ${fmt(anchors.jan_2000_pct, 2)}% in January 2000 and rising; 2007 went from ${fmt(anchors.jun_2007_low_pct, 2)}% at its tightest to ${fmt(anchors.dec_2008_peak_pct, 2)}% at the worst. HY OAS above 8% would mean stress is priced in.</p>`;

  /* Macro backdrop. */
  const curMac = macEp.r2026;
  const dotMac = macEp.r2000;
  const mac07 = macEp.r2007;
  const unrateAt = (id, m) => {
    const w = wins[id];
    return w ? w.macro.unrate[m + 36] : null;
  };
  const macPara = `<p><strong>Macro.</strong> The backdrop at the peak looks like 2000 and 2007: unemployment ${fmt(curMac.unrate_at_peak, 1)}% (2000: ${fmt(dotMac.unrate_at_peak, 1)}%, 2007: ${fmt(mac07.unrate_at_peak, 1)}%), CPI inflation ${fmt(curMac.cpi_at_peak, 1)}% in ${monthLabel(curMac.cpi_month)}, the latest published month (2000: ${fmt(dotMac.cpi_at_peak, 1)}%, 2007: ${fmt(mac07.cpi_at_peak, 1)}%), Fed funds ${fmt(curMac.fedfunds_at_peak, 2)}%. The difference is direction: rates were cut into this peak (${fmt(curMac.fedfunds_12m_before, 2)}% a year earlier) while 2000 hiked into its peak (${fmt(dotMac.fedfunds_12m_before, 2)}% to ${fmt(dotMac.fedfunds_at_peak, 2)}%) — 2007 also cut into its peak (${fmt(mac07.fedfunds_12m_before, 2)}% to ${fmt(mac07.fedfunds_at_peak, 2)}%). Unemployment has not yet risen: ${fmt(mac.current_unrate_latest, 1)}% in ${monthLabel(addMonths(cur.peak_date, mac.current_unrate_latest_month))}, against ${fmt(curMac.unrate_at_peak, 1)}% at the peak. It never rises before the peak — it reached ${fmt(unrateAt("r2000", 24), 1)}% two years after the 2000 peak and ${fmt(unrateAt("r2007", 24), 1)}% after 2007.</p>`;

  /* Recovery. */
  const r12 = ctx.recovery.range_at_month_12;
  const regainYear = id => (eps[id].regain_date || "").slice(0, 4);
  const recPara = `<p><strong>What happened next.</strong> After a fall of this size at month +2, the range of what followed runs from ${fmtSigned(r12.max, 1)}% a year later (${esc(r12.max_label)}) to ${fmtSigned(r12.min, 1)}% (${esc(r12.min_label)}). The slow grinds kept falling: dot-com ${fmtSigned(recEp.r2000.at_month_12, 1)}% at +12 months, 1973 ${fmtSigned(recEp.r1973.at_month_12, 1)}%, and neither regained its peak for seven years (2007 took until ${regainYear("r2007")}, dot-com until ${regainYear("r2000")}, 1973 until ${regainYear("r1973")}, 1929 until ${regainYear("r1929")}). The fast paths regained theirs quickly: 1987 in under two years with no recession at all, COVID in six months. Real GDP per capita fell ${fmt(Math.abs(recEp.r2007.gdp_pc_min), 1)}% peak-to-trough in 2007, ${fmt(Math.abs(recEp.r2000.gdp_pc_min), 1)}% in 2000, ${fmt(Math.abs(recEp.r1973.gdp_pc_min), 1)}% in 1973 — and never fell in 1987 (${fmt(recEp.r1987.gdp_pc_at_month_12, 1)}% above its peak a year later, ${fmt(recEp.r1987.gdp_pc_at_month_24, 1)}% two years later). What would have to be true for the current episode to follow the 2000 path: earnings stagnate, the P/E stays high, GDP slips into a mild recession, and the fall grinds on for thirty months. For the 1987 path: no recession, earnings hold, the P/E compresses fast, recovery within two years. For the 2007 path: an earnings collapse (P/E rising while prices fall), credit stress (HY OAS above 8%), and unemployment past 6%. None of those three markers has fired. What is unknowable while the episode is in progress: the trough, and the date of it — this page does not forecast either.</p>`;

  host.innerHTML =
    `<p class="mom-read">${esc(ctx.overall)}</p>` +
    `<table class="pulse-table">
      <thead><tr><th>Dimension</th><th>Current episode</th><th>Closest historical analogue</th><th>Verdict</th></tr></thead>
      <tbody>${rows}</tbody></table>` +
    markerLine +
    `<div class="honesty">${valPara}${depPara}${earnPara}${finPara}${scaleBlock}${concPara}${fundPara}${macPara}${recPara}</div>` +
    `<p class="blurb">Current episode: peak ${fmt(cur.peak_close)} on ${esc(cur.peak_date)}, latest close ${fmt(cur.latest_close)} on ${esc(cur.latest_date)} (${fmtSigned(cur.drawdown_pct, 1)}%), low ${fmt(cur.low_close)} on ${esc(cur.low_date)} (${fmtSigned(cur.low_pct, 1)}%), ${fmt(cur.months_since_peak, 1)} months in. AI financing as of ${esc(fin.as_of)}; funding indicators as of ${esc(fund.as_of)}; market data through ${esc(ctx.daily_as_of)}. P/E marked * is a publisher's estimate. Verdict rules are stated in the <a href="methodology.md">methodology</a>.</p>`;
}

/* Wide tables scroll inside their own region instead of widening
   the page: at phone width an unwrapped table (the marker
   dashboard is ~730px of columns) stretches the layout viewport
   and the whole page scrolls sideways. Wrapping every table the
   renderers emit — rather than editing each template — keeps
   new tables contained by default. Tables already inside an
   overflow container are left alone. On desktop the wrapper is
   exactly as wide as the table, so nothing moves. */
function wrapTables() {
  for (const t of document.querySelectorAll("table.pulse-table")) {
    const parent = t.parentElement;
    if (!parent || parent.classList.contains("table-scroll")) continue;
    if (getComputedStyle(parent).overflowX === "auto") continue;
    const wrap = document.createElement("div");
    wrap.className = "table-scroll";
    parent.insertBefore(wrap, t);
    wrap.appendChild(t);
  }
}

async function boot() {
  const data = await loadJSON("crises.json");
  cachedData = data;
  renderFresh(data);
  renderEdges(data);
  renderRead(data);
  renderTopLine(data);
  renderWhatChanged(data);
  renderWhatWouldChange(data);
  renderFalseAlarm2022(data);
  renderBaseRate(data);
  renderRecession(data);
  renderAnalogs(data);
  renderWarnings(data);
  renderBackdrop(data);
  renderContext(data);
  renderMarket(data);
  renderPathMatch(data);
  renderMacro(data);
  crisisTable(data);
  renderGdpBea(data);
  renderGdpHist(data);
  renderMisses(data);
  renderUnverified(data);
  wrapTables();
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

// Analysis sections sit collapsed below the charts. A link to a
// section inside a closed <details> must open it, or the anchor
// lands on a summary line with the content still hidden.
function openDetailsForHash() {
  if (!location.hash) return;
  const el = document.getElementById(location.hash.slice(1));
  const det = el && el.closest("details");
  if (det && !det.open) {
    det.open = true;
    el.scrollIntoView();
  }
}
window.addEventListener("hashchange", openDetailsForHash);
openDetailsForHash();

boot().catch(fail);
