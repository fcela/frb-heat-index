/* AI financing stack page. All data from ../data/ai_financing.json;
   nothing hardcoded. Straight line segments throughout (site chart
   rules: never splines), area fill, square corners, shared scales
   within each small-multiple grid. */
import * as Plot from "https://cdn.jsdelivr.net/npm/@observablehq/plot@0.6.17/+esm";

const THEMES = {
  light: { ink: "#1b1a16", muted: "#75705f", faint: "#a8a294",
           accent: "#1d4ed8", card: "#ffffff" },
  dark: { ink: "#ede7d6", muted: "#a2987f", faint: "#6f675a",
          accent: "#7aa2f7", card: "#1d1a13" },
};
let themeName = document.documentElement.dataset.theme || "light";
const T = () => THEMES[themeName];
const COLORS = ["#1d4ed8", "#b45309", "#059669", "#7c3aed", "#be185d", "#0369a1", "#65a30d", "#9333ea"];

function esc(s) {
  return String(s ?? "").replace(/[&<>"]/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}
const BN = 1e9;
function bn(v, digits = 0) {
  if (v == null || !Number.isFinite(v)) return "n/a";
  return "$" + (v / BN).toLocaleString("en-US",
    { minimumFractionDigits: digits, maximumFractionDigits: digits }) + "bn";
}
function ratio(v, digits = 2) {
  if (v == null || !Number.isFinite(v)) return "n/a";
  return v.toFixed(digits) + "×";
}
function pct(v) {
  if (v == null || !Number.isFinite(v)) return "n/a";
  return (100 * v).toFixed(0) + "%";
}

async function load() {
  const r = await fetch("../data/ai_financing.json");
  if (!r.ok) throw new Error(`HTTP ${r.status} loading ai_financing.json`);
  return r.json();
}

function basePlot(opts) {
  return Plot.plot(Object.assign({
    style: { background: "transparent", color: T().ink,
             fontFamily: "Inter, -apple-system, sans-serif",
             fontSize: "12px", overflow: "visible" },
  }, opts));
}

function linePanel(pts, { yDomain, yLabel, color, zero = false, height = 200 }) {
  const clean = pts.filter(d => d.v != null && Number.isFinite(d.v));
  if (!clean.length) return null;
  const marks = [
    Plot.areaY(clean, { x: "date", y: "v", fill: color, fillOpacity: 0.08 }),
    Plot.line(clean, { x: "date", y: "v", stroke: color, strokeWidth: 1.8 }),
    Plot.tip(clean, Plot.pointer({
      x: "date", y: "v",
      title: d => `${d.date.toISOString().slice(0, 10)}\n${d.label}`,
    })),
  ];
  if (zero) marks.unshift(Plot.ruleY([0], { stroke: T().faint, strokeDasharray: "3,3" }));
  return basePlot({
    width: 340, height,
    marginLeft: 52, marginRight: 12, marginTop: 12, marginBottom: 36,
    x: { type: "time", label: null, grid: true, tickSize: 0, ticks: 5 },
    y: { label: yLabel, grid: true, domain: yDomain },
    marks,
  });
}

function card(title, sub, node) {
  const el = document.createElement("section");
  el.className = "pulse-card";
  el.innerHTML = `<h4>${esc(title)}</h4><p class="ai-note">${esc(sub)}</p>`;
  if (node) el.appendChild(node);
  return el;
}

function render(bundle) {
  const firmName = Object.fromEntries(bundle.firms.map(f => [f.key, f.name]));
  const agg = bundle.aggregates;

  document.getElementById("fresh").innerHTML =
    `<p class="pulse-stamp">Built ${esc(bundle.generated_at)} from SEC filings. ` +
    `Latest stack: eight firms (ECB universe); panel history: seven firms (Fed universe). ` +
    `Off-balance-sheet amounts are undiscounted nominal commitments, not debt.</p>`;

  document.getElementById("tape").innerHTML = [
    ["Off-BS commitments, 8 firms (undiscounted)", bn(agg.latest_ecb8.off_balance_sheet_total_usd)],
    ["Leases not yet commenced, 7 firms", bn(agg.latest_fed7.leases_not_yet_commenced)],
    ["Purchase / take-or-pay, 7 firms", bn(agg.latest_fed7.purchase_take_or_pay)],
    ["Debt on balance sheets, 7 firms", bn(agg.latest_fed7.debt_usd)],
  ].map(([k, v]) => `<div class="tape-item"><span class="tape-k">${esc(k)}</span>` +
                     `<span class="tape-v">${esc(v)}</span></div>`).join("");

  // ---- stack table ----
  const catVal = (row, cat) => {
    const rec = row.commitments.find(r => r.category === cat);
    return rec ? rec.value_usd : null;
  };
  const leaseCell = row => {
    // The row date is the debt / cash-flow date; the lease liability
    // carries its own vintage on the cell wherever it differs, so a
    // stale lease total is never read as of the row date.
    const vintage = row.lease_liability_as_of && row.lease_liability_as_of !== row.as_of
      ? `<br><small>as of ${esc(row.lease_liability_as_of)}</small>` : "";
    const curated = row.lease_liability_curated
      ? `<br><small>finance leg $0 per 10-K (untagged in XBRL)</small>` : "";
    return `<td class="num">${bn(row.lease_liability_usd)}${vintage}${curated}</td>`;
  };
  const rows = bundle.latest_stack.map(row => `<tr>
    <td>${esc(firmName[row.firm])}<br><small>as of ${esc(row.as_of)}</small></td>
    <td class="num">${bn(row.debt_usd)}${row.convertible_notes_usd != null
      ? `<br><small>converts ${bn(row.convertible_notes_usd)} (separate)</small>` : ""}</td>
    ${leaseCell(row)}
    <td class="num">${bn(catVal(row, "leases_not_yet_commenced"))}</td>
    <td class="num">${bn(catVal(row, "purchase_take_or_pay"))}</td>
    <td class="num">${bn(catVal(row, "guarantees_max"))}</td>
    <td class="num">${bn(row.off_balance_sheet_usd)}</td>
    <td class="num">${ratio(row.capex_ocf)}</td>
    <td class="num">${bn(row.fcf_ttm_usd)}</td>
    <td class="num">${ratio(row.off_bs_ocf, 1)}</td>
    <td class="num">${pct(row.on_bs_share)}</td>
  </tr>`).join("");
  document.getElementById("stack").innerHTML = `<div class="ai-table-wrap"><table>
    <thead><tr><th>Firm</th><th class="num">Debt (on BS)</th>
    <th class="num">Lease liabilities (on BS, discounted)</th>
    <th class="num">Leases not yet commenced*</th>
    <th class="num">Purchase / take-or-pay*</th>
    <th class="num">Guarantee caps*</th>
    <th class="num">Off-BS total*</th>
    <th class="num">Capex / OCF (TTM)</th>
    <th class="num">FCF after capex (TTM)</th>
    <th class="num">Off-BS / OCF</th>
    <th class="num">On-BS share of debt+lease+off-BS</th></tr></thead>
    <tbody>${rows}</tbody></table></div>
    <p class="ai-note">* Undiscounted nominal commitments as disclosed in filing
    footnotes; maximums or fixed/minimum amounts, not present values and not debt
    equivalents. Anthropic has no TTM cash-flow figure (prospectus financials to
    2026-09-30; nine-month operating cash flow $6.6bn) and its convertible notes are
    shown separately from debt. Broadcom discloses no not-yet-commenced lease total.
    Microsoft purchase commitments are as of its June 2026 10-K, the latest disclosure
    of that table. Lease liabilities carry their own date on the cell wherever it
    differs from the row date: Meta's $26.3bn is as of 2025-12-31 — finance leases
    are tagged annually, and the Q3 2026 10-Q discloses operating leases of $31.2bn
    at 2026-09-30 but no finance-lease total, so no 2026-09-30 lease total is shown;
    Broadcom's $1.3bn is as of 2025-11-02, its FY2025 10-K disclosing finance lease
    liabilities of $0, which XBRL does not tag.</p>`;

  // ---- aggregates + cross-checks ----
  const aggRow = (label, a) => `<tr><td>${esc(label)}</td>
    <td class="num">${bn(a.leases_not_yet_commenced)}</td>
    <td class="num">${bn(a.purchase_take_or_pay)}</td>
    <td class="num">${bn(a.guarantees_max)}</td>
    <td class="num">${bn(a.off_balance_sheet_total_usd)}</td>
    <td class="num">${a.debt_usd != null ? bn(a.debt_usd) : "n/a"}</td>
    <td class="num">${a.lease_liability_usd != null ? bn(a.lease_liability_usd) : "n/a"}</td></tr>`;
  document.getElementById("aggregates").innerHTML = `<div class="ai-table-wrap"><table>
    <thead><tr><th>Universe / vintage</th><th class="num">Leases not yet commenced*</th>
    <th class="num">Purchase / take-or-pay*</th><th class="num">Guarantee caps*</th>
    <th class="num">Off-BS total*</th><th class="num">Debt (on BS)</th>
    <th class="num">Lease liabilities (on BS)</th></tr></thead><tbody>
    ${aggRow("Latest filings, Fed seven", agg.latest_fed7)}
    ${aggRow("Latest filings, ECB eight", agg.latest_ecb8)}
    ${aggRow("2026Q2 vintage, Fed seven", agg.vintage_2026q2_fed7)}
    </tbody></table></div>
    <p class="ai-note">* Undiscounted. Latest filings have different report dates by
    firm (see stack table); the 2026Q2 vintage uses the filing nearest 2026-06-30.</p>`;

  document.getElementById("crosschecks").innerHTML = bundle.cross_checks.map(c => `
    <section class="pulse-card"><h4>Cross-check: ${esc(c.source)}</h4>
    <p class="ai-note"><a href="${esc(c.url)}">Published claim</a>: ${esc(c.claim)}</p>
    ${c.rebuild_leases_not_yet_commenced_usd != null ? `<p class="ai-note">Rebuild:
      leases not yet commenced ${bn(c.rebuild_leases_not_yet_commenced_usd)};
      purchase/take-or-pay plus guarantees ${bn(c.rebuild_purchase_plus_guarantees_usd)}.
      ${esc(c.verdict)}</p>` : ""}
    ${c.anthropic_note ? `<p class="ai-note">Fed-seven rebuild:
      ${bn(c.rebuild_fed7_off_balance_sheet_usd)}. ${esc(c.anthropic_note)}</p>` : ""}
    </section>`).join("");

  // ---- small multiples ----
  const byFirm = {};
  for (const r of bundle.panel) (byFirm[r.firm] ??= []).push(r);
  const fed7 = bundle.universes.fed7;

  const capexMax = Math.max(...bundle.panel.map(r => r.capex_ocf ?? 0));
  const capexGrid = document.getElementById("capex");
  fed7.forEach((key, i) => {
    const pts = (byFirm[key] || []).map(r => ({
      date: new Date(r.date + "T00:00:00"), v: r.capex_ocf,
      label: `capex/OCF ${ratio(r.capex_ocf)}`,
    }));
    capexGrid.appendChild(card(firmName[key], "Capex / operating cash flow, TTM",
      linePanel(pts, { yDomain: [0, Math.ceil(capexMax * 2) / 2], yLabel: "× OCF",
                       color: COLORS[i % COLORS.length] })));
  });

  const fcfVals = bundle.panel.map(r => (r.fcf_ttm_usd ?? 0) / BN);
  const fcfDomain = [Math.floor(Math.min(...fcfVals) / 50) * 50,
                     Math.ceil(Math.max(...fcfVals) / 50) * 50];
  const fcfGrid = document.getElementById("fcf");
  fed7.forEach((key, i) => {
    const pts = (byFirm[key] || []).map(r => ({
      date: new Date(r.date + "T00:00:00"),
      v: r.fcf_ttm_usd == null ? null : r.fcf_ttm_usd / BN,
      label: `FCF ${bn(r.fcf_ttm_usd)}`,
    }));
    fcfGrid.appendChild(card(firmName[key], "Free cash flow after capex, TTM, $bn",
      linePanel(pts, { yDomain: fcfDomain, yLabel: "$bn", zero: true,
                       color: COLORS[i % COLORS.length] })));
  });

  const balMax = Math.max(...bundle.panel.map(r =>
    ((r.debt_usd ?? 0) + (r.lease_liability_usd ?? 0)) / BN));
  const balGrid = document.getElementById("balance");
  fed7.forEach((key, i) => {
    // A balance point needs both components observed: plotting a
    // debt-only row would silently drop the lease leg at the latest
    // date (Meta, Broadcom), so the last point is the latest date
    // with debt and leases both on the books.
    const pts = (byFirm[key] || [])
      .filter(r => r.debt_usd != null && r.lease_liability_usd != null)
      .map(r => ({
      date: new Date(r.date + "T00:00:00"),
      v: (r.debt_usd + r.lease_liability_usd) / BN,
      label: `debt ${bn(r.debt_usd)} + leases ${bn(r.lease_liability_usd)}`,
    }));
    balGrid.appendChild(card(firmName[key], "Debt + lease liabilities, $bn",
      linePanel(pts, { yDomain: [0, Math.ceil(balMax / 50) * 50], yLabel: "$bn",
                       color: COLORS[i % COLORS.length] })));
  });

  // ---- commitments table ----
  const catLabel = {
    leases_not_yet_commenced: "Leases not yet commenced",
    purchase_take_or_pay: "Purchase / take-or-pay",
    guarantees_max: "Guarantee cap",
    guarantees_subsequent: "Guarantees (subsequent event, excluded from totals)",
    aggregate_committed_spend: "Aggregate committed spend (subsequent incl., excluded from totals)",
    additional_commitments_neocloud: "Neocloud cloud service agreements (additional commitments, excluded from totals)",
  };
  const commRows = bundle.commitments
    .filter(r => r.vintage === "latest")
    .map(r => `<tr><td>${esc(firmName[r.firm])}</td>
      <td>${esc(catLabel[r.category] || r.category)}</td>
      <td class="num">${bn(r.value_usd, 1)}</td>
      <td>${esc(r.report_date)}<br><small>${esc(r.form)} filed ${esc(r.filed)}</small></td>
      <td class="ai-note">${esc(r.definition)}
        <a href="${esc(r.filing_url)}">Filing ${esc(r.accn)}</a></td></tr>`).join("");
  document.getElementById("commitments").innerHTML =
    `<div class="ai-table-wrap"><table><thead><tr><th>Firm</th><th>Category</th>
     <th class="num">Amount (undiscounted)</th><th>Report date</th>
     <th>Definition as disclosed</th></tr></thead><tbody>${commRows}</tbody></table></div>`;

  // ---- provenance ----
  const provRows = bundle.provenance.map(p => `<tr><td><code>${esc(p.series)}</code></td>
    <td><a href="${esc(p.source_url)}">${esc(p.source)}</a></td>
    <td class="ai-note">${esc(p.series_id)}</td>
    <td class="ai-note">${esc(p.definition)}</td>
    <td>${esc(p.frequency)}</td></tr>`).join("");
  document.getElementById("provenance").innerHTML =
    `<div class="ai-table-wrap"><table><thead><tr><th>Series</th><th>Source</th>
     <th>Series ID</th><th>Definition</th><th>Frequency</th></tr></thead>
     <tbody>${provRows}</tbody></table></div>
     <p class="ai-note">As-of: stack report dates are shown per firm in the stack table;
     panel points carry their fiscal period-end dates. Built ${esc(bundle.generated_at)}.</p>`;
}

load().then(render).catch(err => {
  document.getElementById("fresh").innerHTML =
    `<p class="pulse-stamp">Could not load data: ${esc(err.message)}</p>`;
});

document.getElementById("theme-toggle")?.addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  themeName = next;
  try { localStorage.setItem("frb-heat-theme", next); } catch (e) {}
  load().then(bundle => {
    for (const id of ["capex", "fcf", "balance"]) document.getElementById(id).innerHTML = "";
    render(bundle);
  });
});
