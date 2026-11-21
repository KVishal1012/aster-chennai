"""Lightweight local ASTER Lab DuckDB viewer for Chennai.

Serves a self-contained offline-capable HTML/Canvas explorer backed by the
local DuckDB snapshot at ``data/lab/aster_chennai_lab.duckdb``.
"""

from __future__ import annotations

import argparse
import csv
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlparse

import duckdb

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lab.brief import build_ward_brief_data, render_ward_brief_html

HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ASTER Lab · Chennai Transit Screening</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <style>
    :root { --bg:#0b1020; --panel:#131b31; --border:#253256; --text:#e6ecf8; --muted:#95a4c7; --accent:#38bdf8; --good:#34d399; --warn:#fbbf24; }
    * { box-sizing: border-box; }
    body { margin:0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:var(--bg); color:var(--text); }
    header { padding:14px 20px; border-bottom:1px solid var(--border); display:flex; flex-wrap:wrap; gap:12px; align-items:center; justify-content:space-between; background:#0f162b; }
    .badge { font-size:11px; padding:3px 8px; border-radius:999px; background:#1e293b; border:1px solid #334155; color:var(--warn); font-weight:600; }
    .controls { display:flex; flex-wrap:wrap; gap:10px; align-items:center; }
    select, input[type="search"], input[type="text"] { background:var(--panel); color:var(--text); border:1px solid var(--border); border-radius:6px; padding:6px 10px; font-size:13px; }
    .btn { background:#0f162b; color:var(--accent); border:1px solid var(--border); border-radius:6px; padding:6px 10px; font-size:12px; font-weight:600; cursor:pointer; }
    .btn:hover { border-color:var(--accent); background:#16213d; }
    .toolbar { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-bottom:8px; }
    .toolbar input[type="search"] { flex:1; min-width:160px; font-size:12px; padding:5px 9px; }
    .toolbar select { font-size:12px; padding:5px 8px; }
    .toggle { display:inline-flex; align-items:center; gap:6px; background:var(--panel); color:var(--text); border:1px solid var(--border); border-radius:6px; padding:5px 9px; font-size:12px; cursor:pointer; user-select:none; }
    .toggle input { accent-color: var(--accent); cursor:pointer; margin:0; }
    .brief-link { color:var(--accent); text-decoration:none; font-weight:600; }
    .brief-link:hover { text-decoration:underline; }
    .leaflet-popup-content .brief-link { color:#0284c7; }
    .disclosure-banner { display:none; margin-top:6px; padding:6px 10px; border-radius:6px; background:rgba(244,63,94,0.12); border:1px solid rgba(244,63,94,0.45); color:#fda4af; font-size:11px; }
    main { display:grid; grid-template-columns: 1.35fr 1fr; gap:16px; padding:16px 20px; height: calc(100vh - 70px); }
    .card { background:var(--panel); border:1px solid var(--border); border-radius:10px; padding:14px; display:flex; flex-direction:column; overflow:hidden; }
    .kpis { display:grid; grid-template-columns: repeat(4, 1fr); gap:10px; margin-bottom:12px; }
    .kpi { background:#0f162b; border:1px solid var(--border); border-radius:8px; padding:10px; }
    .kpi .label { font-size:11px; color:var(--muted); }
    .kpi .val { font-size:20px; font-weight:700; margin-top:4px; color:var(--accent); }
    #mapContainer { width:100%; height:100%; background:#080d1a; border-radius:8px; border:1px solid var(--border); }
    .leaflet-container { background:#080d1a; font-family:inherit; }
    .tabs { display:flex; flex-wrap:wrap; gap:6px; margin-bottom:10px; }
    .tab { background:#0f162b; border:1px solid var(--border); color:var(--muted); padding:6px 11px; border-radius:6px; cursor:pointer; font-size:12px; }
    .tab.active { color:var(--text); border-color:var(--accent); }
    .scroll { overflow:auto; flex:1; }
    table { width:100%; border-collapse:collapse; font-size:12px; }
    th, td { text-align:left; padding:7px 8px; border-bottom:1px solid #1e2947; }
    th { position:sticky; top:0; background:var(--panel); color:var(--muted); font-weight:600; z-index:1; }
    th.sortable { cursor:pointer; user-select:none; white-space:nowrap; }
    th.sortable:hover { color:var(--text); }
    .sort-ind { font-size:10px; color:var(--accent); margin-left:2px; }
    tbody tr.ward-row { cursor:pointer; }
    tbody tr.ward-row:hover { background:#1a2542; }
    tbody tr.ward-row.selected { background:rgba(56,189,248,0.14); }
    .compare-grid { display:grid; grid-template-columns: 1fr 1fr; gap:10px; margin-bottom:12px; }
    .compare-card { background:#0f162b; border:1px solid var(--border); border-radius:8px; padding:10px; font-size:12px; }
    .delta-pos { color:var(--good); font-weight:600; }
    .delta-neg { color:#fb7185; font-weight:600; }
    .delta-zero { color:var(--muted); }
    .pill { display:inline-block; padding:2px 7px; border-radius:999px; font-size:11px; font-weight:600; background:#1e293b; color:var(--text); margin-right:6px; }
    .grade-strong { background:rgba(52,211,153,0.18); color:#34d399; }
    .grade-moderate { background:rgba(56,189,248,0.18); color:#38bdf8; }
    .grade-weak { background:rgba(251,191,36,0.18); color:#fbbf24; }
    .grade-isolated { background:rgba(244,63,94,0.18); color:#fb7185; }
    .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size:11px; }
    .note { font-size:11px; color:var(--muted); margin-top:6px; }
    @media (max-width: 960px) { main { grid-template-columns:1fr; height:auto; } canvas { height:420px; } }
  </style>
</head>
<body>
  <header>
    <div>
      <strong>ASTER Lab · Chennai (சென்னை)</strong>
      <span class="badge">LAB PRIVATE · EPSG:32644 · SCHEDULED ≠ OBSERVED</span>
    </div>
    <div class="controls">
      <select id="windowSel">
        <option value="weekday_am">Weekday AM (07–09)</option>
        <option value="weekday_pm">Weekday PM (17–19)</option>
        <option value="saturday_midday">Saturday Midday (12–14)</option>
        <option value="late_evening">Late Evening (21–23)</option>
      </select>
      <select id="radiusSel">
        <option value="400">400 m ring</option>
        <option value="800" selected>800 m ring</option>
        <option value="1600">1,600 m ring</option>
      </select>
      <select id="calendarSel">
        <option value="all_including_expired" selected>All (incl. expired CMRL-WD)</option>
        <option value="active_only">Active only (excl. CMRL-WD)</option>
      </select>
      <select id="presetSel"><option value="">All GCC (200 wards)</option></select>
      <select id="basemapSel">
        <option value="street" selected>Street View (OSM)</option>
        <option value="satellite">Satellite View (Esri)</option>
        <option value="none">Dark (No Basemap)</option>
      </select>
      <label class="toggle"><input type="checkbox" id="cmaToggle" /> CMA Boundary</label>
      <label class="toggle"><input type="checkbox" id="phase2Toggle" /> CMRL Phase 2 (Planned)</label>
      <label class="toggle"><input type="checkbox" id="congestionToggle" /> Congestion (RT)</label>
    </div>
  </header>
  <main>
    <section class="card">
      <div class="kpis" id="kpis"></div>
      <div style="position:relative; flex:1; min-height:320px;">
        <div id="mapContainer"></div>
        <div id="hoverInfo" class="note" style="position:absolute; left:10px; bottom:10px; z-index:1000; background:rgba(11,16,32,0.9); padding:6px 10px; border-radius:6px; border:1px solid var(--border);">Hover a ward to inspect coverage</div>
      </div>
      <div class="note">Operators: <span style="color:#38bdf8">● MTC</span> · <span style="color:#a78bfa">● CMRL P1</span> · <span style="color:#34d399">● SRR</span> · <span style="color:#fbbf24">● MRTS</span> · <span style="color:#f43f5e">○ CMRL P2 (Planned)</span> · <span style="color:#f97316">╌ CMA Boundary</span> · Shaded by frequent service area % (≥4 dep/hr).</div>
      <div id="phase2Disclosure" class="disclosure-banner"></div>
    </section>
    <section class="card">
      <div class="tabs">
        <button class="tab active" data-tab="wards">200 GCC Wards</button>
        <button class="tab" data-tab="compare">Compare</button>
        <button class="tab" data-tab="operators">Operators</button>
        <button class="tab" data-tab="insights">Insights</button>
        <button class="tab" data-tab="receipts">Receipts &amp; Exclusions</button>
      </div>
      <div id="tab-wards" class="scroll">
        <div class="toolbar">
          <input id="wardSearch" type="search" placeholder="Search ward #, zone #, or name…" />
          <select id="zoneFilter" aria-label="Filter by Zone">
            <option value="">All Zones (I–XV)</option>
            <option value="I">Zone I</option>
            <option value="II">Zone II</option>
            <option value="III">Zone III</option>
            <option value="IV">Zone IV</option>
            <option value="V">Zone V</option>
            <option value="VI">Zone VI</option>
            <option value="VII">Zone VII</option>
            <option value="VIII">Zone VIII</option>
            <option value="IX">Zone IX</option>
            <option value="X">Zone X</option>
            <option value="XI">Zone XI</option>
            <option value="XII">Zone XII</option>
            <option value="XIII">Zone XIII</option>
            <option value="XIV">Zone XIV</option>
            <option value="XV">Zone XV</option>
          </select>
          <button id="exportCsvBtn" class="btn" type="button">Download CSV</button>
        </div>
        <table>
          <thead>
            <tr>
              <th class="sortable" data-sort="ward_no">Ward <span class="sort-ind">▲</span></th>
              <th>Zone</th>
              <th class="sortable" data-sort="area_km2">Area km² <span class="sort-ind"></span></th>
              <th class="sortable" data-sort="any_service_area_pct">Any % <span class="sort-ind"></span></th>
              <th class="sortable" data-sort="frequent_service_area_pct">Freq % <span class="sort-ind"></span></th>
              <th class="sortable" data-sort="gap_pct">Gap <span class="sort-ind"></span></th>
              <th class="sortable" data-sort="frequent_service_pop_pct">Pop % <span class="sort-ind"></span></th>
              <th>Brief</th>
            </tr>
          </thead>
          <tbody id="wardsBody"></tbody>
        </table>
      </div>
      <div id="tab-compare" class="scroll" style="display:none;">
        <div class="toolbar">
          <select id="compareWardA" aria-label="Ward A"></select>
          <span class="note" style="margin:0;">vs</span>
          <select id="compareWardB" aria-label="Ward B"></select>
          <button id="compareBtn" class="btn" type="button">Compare</button>
        </div>
        <div id="compareSummary" class="compare-grid"></div>
        <table>
          <thead>
            <tr>
              <th>Window</th>
              <th id="cmpHeadA">Ward A (Any / Freq / Gap / Pop)</th>
              <th id="cmpHeadB">Ward B (Any / Freq / Gap / Pop)</th>
              <th>Δ Freq (A−B)</th>
            </tr>
          </thead>
          <tbody id="compareBody"></tbody>
        </table>
        <div class="note">Compares Ward A vs Ward B across all 4 screening windows using the selected buffer radius and calendar mode. Gap = Any % − Freq %.</div>
      </div>
      <div id="tab-operators" class="scroll" style="display:none;">
        <table>
          <thead><tr><th>Operator</th><th>Active Stops</th><th>Freq Stops</th><th>Area Any %</th><th>Area Freq %</th><th>Pop Any %</th><th>Pop Freq %</th></tr></thead>
          <tbody id="operatorsBody"></tbody>
        </table>
        <div class="note" style="margin-top:10px;">Per-operator screening breakdown for the selected window, buffer radius, and calendar mode. CMRL Phase 2 planned assets are never merged into operating metrics.</div>
        <h4 style="margin:14px 0 6px;">GCC (200 Wards) vs. Outer CMA Equity Comparison</h4>
        <table>
          <thead><tr><th>Jurisdiction</th><th>Area Any %</th><th>Area Freq %</th><th>Pop Any %</th><th>Pop Freq %</th></tr></thead>
          <tbody id="outerCmaBody"></tbody>
        </table>
      </div>
      <div id="tab-insights" class="scroll" style="display:none;">
        <h4 style="margin:6px 0;">Metro / Rail Feeder Audit</h4>
        <div id="feederSummary" style="margin-bottom:8px;"></div>
        <table>
          <thead id="feederHead"><tr><th>Station</th><th>Operator</th><th>Bus Stops</th><th>Freq Bus</th><th>Grade</th></tr></thead>
          <tbody id="feederBody"></tbody>
        </table>
        <h4 style="margin:16px 0 6px;">CMRL Phase 2 Before-vs-After Impact Simulation</h4>
        <div class="disclosure-banner" style="display:block; margin-bottom:8px;">PLANNED / UNDER CONSTRUCTION SIMULATION — illustrative scenario only; never merged into operating transit metrics.</div>
        <table>
          <thead id="phase2SummaryHead"><tr><th>Radius</th><th>Baseline Area %</th><th>With Phase 2 %</th><th>Δ Area %</th><th>Δ Pop %</th></tr></thead>
          <tbody id="phase2SummaryBody"></tbody>
        </table>
        <h5 style="margin:12px 0 6px;">Top Benefiting Wards (Phase 2 Simulation)</h5>
        <table>
          <thead id="phase2WardsHead"><tr><th>Ward</th><th>Zone</th><th>Radius</th><th>Δ Area %</th><th>Δ Pop %</th></tr></thead>
          <tbody id="phase2WardsBody"></tbody>
        </table>
        <h4 style="margin:16px 0 6px;">Congestion (GTFS-RT Observed Speed &amp; Headway Delay)</h4>
        <div id="congestionSummary" class="note" style="margin-bottom:8px;">Loading observed feed status…</div>
        <table>
          <thead><tr><th>Route</th><th>Obs</th><th>Med Speed</th><th>Med Delay</th><th>P90 Delay</th><th>Obs Headway</th><th>Level</th></tr></thead>
          <tbody id="congestionBody"></tbody>
        </table>
        <h4 style="margin:16px 0 6px;">RWA Field Notes</h4>
        <table>
          <thead><tr><th>Ward</th><th>Category</th><th>Note</th><th>Reporter</th></tr></thead>
          <tbody id="notesBody"></tbody>
        </table>
      </div>
      <div id="tab-receipts" class="scroll" style="display:none;">
        <h4 style="margin:6px 0;">SHA-256 Source Receipts</h4>
        <table>
          <thead><tr><th>Source</th><th>Accepted / Excluded</th><th>SHA-256</th></tr></thead>
          <tbody id="receiptsBody"></tbody>
        </table>
        <h4 style="margin:14px 0 6px;">Exclusions &amp; Quarantines</h4>
        <table>
          <thead><tr><th>Source</th><th>Record</th><th>Reason</th></tr></thead>
          <tbody id="exclusionsBody"></tbody>
        </table>
      </div>
    </section>
  </main>
<script>
const OP_COLORS = { MTC: "#38bdf8", CMRL_P1: "#a78bfa", SRR: "#34d399", MRTS: "#fbbf24" };
const OP_ORDER = ["MTC", "CMRL_P1", "SRR", "MRTS"];
const WINDOW_LABELS = {
  weekday_am: "Weekday AM (07–09)",
  weekday_pm: "Weekday PM (17–19)",
  saturday_midday: "Saturday Midday (12–14)",
  late_evening: "Late Evening (21–23)"
};
let overviewData = null;
let wardsData = null;
let stopsData = null;
let operatorsData = [];
let cmaData = null;
let phase2Data = null;
let insightsLoaded = false;
let wardSortKey = "ward_no";
let wardSortDir = 1;
let selectedWardNo = null;
let wardLayersByNo = {};

function escHtml(v) {
  return String(v == null ? "" : v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

document.querySelectorAll(".tab").forEach(btn => {
  btn.onclick = () => {
    document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    ["wards", "compare", "operators", "insights", "receipts"].forEach(name => {
      const el = document.getElementById(`tab-${name}`);
      if (el) el.style.display = btn.dataset.tab === name ? "block" : "none";
    });
    if (btn.dataset.tab === "compare") loadCompare();
    if (btn.dataset.tab === "insights" && !insightsLoaded) loadInsights();
  };
});

async function loadAll() {
  if (!overviewData) {
    overviewData = await (await fetch("/api/overview")).json();
    const pSel = document.getElementById("presetSel");
    (overviewData.presets || []).forEach(p => {
      const opt = document.createElement("option");
      opt.value = p.preset_id;
      opt.textContent = p.label;
      pSel.appendChild(opt);
    });
    renderReceipts();
  }
  const win = document.getElementById("windowSel").value;
  const rad = document.getElementById("radiusSel").value;
  const calMode = document.getElementById("calendarSel").value;
  [wardsData, stopsData, operatorsData] = await Promise.all([
    fetch(`/api/wards?window_id=${win}&radius_m=${rad}&calendar_mode=${calMode}`).then(r => r.json()),
    fetch(`/api/stops?window_id=${win}`).then(r => r.json()),
    fetch(`/api/operators?window_id=${win}&radius_m=${rad}&calendar_mode=${calMode}`).then(r => r.json())
  ]);
  populateCompareSelectors();
  renderKPIs(win, rad, calMode);
  renderWardsTable();
  renderOperatorsTable();
  renderOuterCmaComparison(win, rad, calMode);
  drawMap();
  if (document.getElementById("tab-compare").style.display === "block") {
    loadCompare();
  }
}

function renderKPIs(win, rad, calMode) {
  const row = (overviewData.city_summary || []).find(
    r => r.window_id === win && String(r.radius_m) === String(rad) && r.calendar_mode === calMode
  );
  if (!row) return;
  const popTxt = row.population_frequent_pct != null ? `${row.population_frequent_pct}%` : "N/A (no raster)";
  document.getElementById("kpis").innerHTML = `
    <div class="kpi"><div class="label">Frequent Area (${rad}m)</div><div class="val">${row.admin_area_frequent_pct}%</div></div>
    <div class="kpi"><div class="label">Any Service Area</div><div class="val">${row.admin_area_any_pct}%</div></div>
    <div class="kpi"><div class="label">Pop-Weighted Freq</div><div class="val">${popTxt}</div></div>
    <div class="kpi"><div class="label">Active / Freq Stops</div><div class="val">${row.active_stops_count} / ${row.frequent_stops_count}</div></div>
  `;
}

function wardGapPct(p) {
  return Number((((p.any_service_area_pct || 0) - (p.frequent_service_area_pct || 0))).toFixed(2));
}

function getWardSortVal(p, key) {
  if (key === "gap_pct") return wardGapPct(p);
  return p[key];
}

function renderWardsTable() {
  const query = (document.getElementById("wardSearch").value || "").trim().toLowerCase();
  const zoneSel = document.getElementById("zoneFilter").value;
  let rows = [...(wardsData.features || [])];
  if (zoneSel) {
    rows = rows.filter(f => String(f.properties.zone_no || "") === zoneSel);
  }
  if (query) {
    rows = rows.filter(f => {
      const p = f.properties;
      const hay = `${p.ward_no} #${p.ward_no} ${p.zone_no || ""} ${p.zone_name || ""}`.toLowerCase();
      return hay.includes(query);
    });
  }
  rows.sort((a, b) => {
    const va = getWardSortVal(a.properties, wardSortKey);
    const vb = getWardSortVal(b.properties, wardSortKey);
    if (va == null && vb == null) return a.properties.ward_no - b.properties.ward_no;
    if (va == null) return 1;
    if (vb == null) return -1;
    if (va < vb) return -1 * wardSortDir;
    if (va > vb) return 1 * wardSortDir;
    return a.properties.ward_no - b.properties.ward_no;
  });
  document.querySelectorAll("#tab-wards th.sortable").forEach(th => {
    const ind = th.querySelector(".sort-ind");
    if (!ind) return;
    ind.textContent = th.dataset.sort === wardSortKey ? (wardSortDir === 1 ? "▲" : "▼") : "";
  });
  const tbody = document.getElementById("wardsBody");
  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="8" class="note">No wards match the current filter.</td></tr>';
    return;
  }
  tbody.innerHTML = rows.map(f => {
    const p = f.properties;
    const gap = wardGapPct(p);
    const selCls = selectedWardNo === p.ward_no ? " selected" : "";
    return `<tr class="ward-row${selCls}" data-ward-no="${p.ward_no}">
      <td><strong>#${p.ward_no}</strong></td>
      <td>${escHtml(p.zone_no)} · ${escHtml(p.zone_name)}</td>
      <td>${p.area_km2}</td>
      <td>${p.any_service_area_pct}%</td>
      <td>${p.frequent_service_area_pct}%</td>
      <td>${gap}%</td>
      <td>${p.frequent_service_pop_pct != null ? p.frequent_service_pop_pct + "%" : "—"}</td>
      <td><a class="brief-link" href="/api/brief?ward=${p.ward_no}" target="_blank" rel="noopener">Brief</a></td>
    </tr>`;
  }).join("");
}

function zoomToWard(wardNo) {
  selectedWardNo = Number(wardNo);
  document.querySelectorAll("#wardsBody tr.ward-row").forEach(tr => {
    tr.classList.toggle("selected", Number(tr.dataset.wardNo) === selectedWardNo);
  });
  const layer = wardLayersByNo[selectedWardNo];
  if (map && layer) {
    if (layer.getBounds && layer.getBounds().isValid()) {
      map.fitBounds(layer.getBounds(), { padding: [24, 24], maxZoom: 15 });
    }
    if (layer.openPopup) layer.openPopup();
  }
}

function downloadWardsCsv() {
  const win = document.getElementById("windowSel").value;
  const rad = document.getElementById("radiusSel").value;
  const calMode = document.getElementById("calendarSel").value;
  const url = `/api/export-wards.csv?window_id=${encodeURIComponent(win)}&radius_m=${encodeURIComponent(rad)}&calendar_mode=${encodeURIComponent(calMode)}`;
  window.location.href = url;
}

function populateCompareSelectors() {
  const selA = document.getElementById("compareWardA");
  const selB = document.getElementById("compareWardB");
  if (!selA || !selB || selA.options.length > 0 || !wardsData || !wardsData.features) return;
  const sorted = [...wardsData.features].sort((a, b) => a.properties.ward_no - b.properties.ward_no);
  const opts = sorted.map(f => {
    const p = f.properties;
    return `<option value="${p.ward_no}">Ward #${p.ward_no} (${escHtml(p.zone_no)} · ${escHtml(p.zone_name)})</option>`;
  }).join("");
  selA.innerHTML = opts;
  selB.innerHTML = opts;
  if (sorted.length > 1) selB.selectedIndex = 1;
}

async function loadCompare() {
  const selA = document.getElementById("compareWardA");
  const selB = document.getElementById("compareWardB");
  if (!selA || !selB || !selA.value || !selB.value) return;
  const rad = document.getElementById("radiusSel").value;
  const calMode = document.getElementById("calendarSel").value;
  const data = await (
    await fetch(`/api/compare?ward_a=${encodeURIComponent(selA.value)}&ward_b=${encodeURIComponent(selB.value)}&radius_m=${encodeURIComponent(rad)}&calendar_mode=${encodeURIComponent(calMode)}`)
  ).json();
  if (data.error) {
    document.getElementById("compareBody").innerHTML = `<tr><td colspan="4" class="note">${escHtml(data.error)}</td></tr>`;
    return;
  }
  const wa = data.ward_a;
  const wb = data.ward_b;
  document.getElementById("cmpHeadA").textContent = `Ward #${wa.ward_no} (Any / Freq / Gap / Pop)`;
  document.getElementById("cmpHeadB").textContent = `Ward #${wb.ward_no} (Any / Freq / Gap / Pop)`;
  document.getElementById("compareSummary").innerHTML = `
    <div class="compare-card">
      <strong>Ward #${wa.ward_no}</strong> · ${escHtml(wa.zone_no)} (${escHtml(wa.zone_name)})<br/>
      <span class="note">Area: ${wa.area_km2} km²</span> ·
      <a class="brief-link" href="/api/brief?ward=${wa.ward_no}" target="_blank" rel="noopener">Brief</a> ·
      <a href="#" class="brief-link" onclick="zoomToWard(${wa.ward_no}); return false;">Zoom</a>
    </div>
    <div class="compare-card">
      <strong>Ward #${wb.ward_no}</strong> · ${escHtml(wb.zone_no)} (${escHtml(wb.zone_name)})<br/>
      <span class="note">Area: ${wb.area_km2} km²</span> ·
      <a class="brief-link" href="/api/brief?ward=${wb.ward_no}" target="_blank" rel="noopener">Brief</a> ·
      <a href="#" class="brief-link" onclick="zoomToWard(${wb.ward_no}); return false;">Zoom</a>
    </div>
  `;
  const fmtRow = m => {
    if (!m) return "—";
    const pop = m.frequent_service_pop_pct != null ? `${m.frequent_service_pop_pct}%` : "—";
    return `${m.any_service_area_pct}% / <strong>${m.frequent_service_area_pct}%</strong> / ${m.gap_pct}% / ${pop}`;
  };
  document.getElementById("compareBody").innerHTML = (data.comparison || []).map(row => {
    const df = row.delta_frequent_area_pct;
    const cls = df == null || df === 0 ? "delta-zero" : (df > 0 ? "delta-pos" : "delta-neg");
    const dfTxt = df == null ? "—" : `${df > 0 ? "+" : ""}${df}%`;
    return `<tr>
      <td>${escHtml(WINDOW_LABELS[row.window_id] || row.window_id)}</td>
      <td>${fmtRow(row.ward_a)}</td>
      <td>${fmtRow(row.ward_b)}</td>
      <td class="${cls}">${dfTxt}</td>
    </tr>`;
  }).join("");
}

async function loadInsights() {
  insightsLoaded = true;
  const [feeder, impact, notes] = await Promise.all([
    fetch("/api/feeder-audit").then(r => r.json()).catch(() => []),
    fetch("/api/phase2-impact").then(r => r.json()).catch(() => ({})),
    fetch("/api/notes").then(r => r.json()).catch(() => [])
  ]);
  renderFeederAudit(Array.isArray(feeder) ? feeder : []);
  renderPhase2Impact(impact && typeof impact === "object" ? impact : {});
  renderNotes(Array.isArray(notes) ? notes : []);
}

function renderFeederAudit(rows) {
  const sumEl = document.getElementById("feederSummary");
  const tbody = document.getElementById("feederBody");
  if (!rows.length) {
    sumEl.innerHTML = "";
    tbody.innerHTML = '<tr><td colspan="5" class="note">Feeder audit table not attached in this snapshot.</td></tr>';
    return;
  }
  const counts = {};
  rows.forEach(r => {
    const g = String(r.feeder_grade || "unknown").toLowerCase();
    counts[g] = (counts[g] || 0) + 1;
  });
  sumEl.innerHTML = ["strong", "moderate", "weak", "isolated"].map(g =>
    `<span class="pill grade-${g}">${g}: ${counts[g] || 0}</span>`
  ).join("");
  tbody.innerHTML = rows.slice(0, 100).map(r => {
    const name = r.stop_name || r.station_name || r.stop_id || "—";
    const op = r.operator_id || r.mode || "—";
    const bus = r.bus_stops_count ?? r.nearby_bus_stops ?? r.any_bus_stops ?? "—";
    const freqBus = r.frequent_bus_stops_count ?? r.nearby_frequent_bus_stops ?? r.frequent_bus_stops ?? "—";
    const grade = String(r.feeder_grade || "—").toLowerCase();
    return `<tr>
      <td>${escHtml(name)}</td>
      <td>${escHtml(op)}</td>
      <td>${escHtml(bus)}</td>
      <td>${escHtml(freqBus)}</td>
      <td><span class="pill grade-${escHtml(grade)}">${escHtml(grade)}</span></td>
    </tr>`;
  }).join("");
}

function renderPhase2Impact(impact) {
  const sumRows = Array.isArray(impact.summary) ? impact.summary : [];
  const wardRows = Array.isArray(impact.wards) ? impact.wards : [];
  const sumBody = document.getElementById("phase2SummaryBody");
  const wardBody = document.getElementById("phase2WardsBody");

  if (!sumRows.length) {
    sumBody.innerHTML = '<tr><td colspan="5" class="note">Phase 2 impact summary not attached in this snapshot.</td></tr>';
  } else {
    const cols = Object.keys(sumRows[0]).filter(k => k !== "scenario");
    document.getElementById("phase2SummaryHead").innerHTML = `<tr>${cols.map(c => `<th>${escHtml(c)}</th>`).join("")}</tr>`;
    sumBody.innerHTML = sumRows.map(r => `<tr>${cols.map(c => `<td>${escHtml(r[c] ?? "—")}</td>`).join("")}</tr>`).join("");
  }

  if (!wardRows.length) {
    wardBody.innerHTML = '<tr><td colspan="5" class="note">Phase 2 ward-level impact not attached in this snapshot.</td></tr>';
  } else {
    const cols = Object.keys(wardRows[0]).filter(k => k !== "scenario");
    document.getElementById("phase2WardsHead").innerHTML = `<tr>${cols.map(c => `<th>${escHtml(c)}</th>`).join("")}</tr>`;
    wardBody.innerHTML = wardRows.slice(0, 25).map(r => `<tr>${cols.map(c => `<td>${escHtml(r[c] ?? "—")}</td>`).join("")}</tr>`).join("");
  }
}

function renderNotes(rows) {
  const tbody = document.getElementById("notesBody");
  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="4" class="note">No RWA field notes recorded in this snapshot.</td></tr>';
    return;
  }
  tbody.innerHTML = rows.slice(0, 50).map(n => `<tr>
    <td>#${escHtml(n.ward_no)}</td>
    <td><span class="pill">${escHtml(n.category)}</span></td>
    <td>${escHtml(n.note_text)}</td>
    <td>${escHtml(n.reporter || "RWA")}</td>
  </tr>`).join("");
}

function renderOperatorsTable() {
  const tbody = document.getElementById("operatorsBody");
  if (!operatorsData || !operatorsData.length) {
    tbody.innerHTML = '<tr><td colspan="7" class="note">No per-operator summary available in this snapshot.</td></tr>';
    return;
  }
  const rows = [...operatorsData].sort((a, b) => {
    const ia = OP_ORDER.indexOf(a.operator_id);
    const ib = OP_ORDER.indexOf(b.operator_id);
    if (ia !== -1 || ib !== -1) return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
    return String(a.operator_id).localeCompare(String(b.operator_id));
  });
  tbody.innerHTML = rows.map(o => {
    const color = OP_COLORS[o.operator_id] || "#cbd5e1";
    const popAny = o.population_any_pct != null ? `${o.population_any_pct}%` : "—";
    const popFreq = o.population_frequent_pct != null ? `${o.population_frequent_pct}%` : "—";
    return `<tr>
      <td><span style="color:${color}">●</span> <strong>${o.operator_id}</strong></td>
      <td>${o.active_stops_count}</td>
      <td>${o.frequent_stops_count}</td>
      <td>${o.admin_area_any_pct}%</td>
      <td>${o.admin_area_frequent_pct}%</td>
      <td>${popAny}</td>
      <td>${popFreq}</td>
    </tr>`;
  }).join("");
}

function renderOuterCmaComparison(win, rad, calMode) {
  const tbody = document.getElementById("outerCmaBody");
  if (!tbody || !overviewData) return;
  const gcc = (overviewData.city_summary || []).find(
    r => r.window_id === win && String(r.radius_m) === String(rad) && r.calendar_mode === calMode
  );
  const outer = (overviewData.outer_cma_summary || []).find(
    r => r.window_id === win && String(r.radius_m) === String(rad) && r.calendar_mode === calMode
  );
  const fmtPop = v => (v != null ? `${v}%` : "—");
  const rows = [];
  if (gcc) {
    rows.push(`<tr><td><strong>GCC (200 Wards)</strong></td><td>${gcc.admin_area_any_pct}%</td><td>${gcc.admin_area_frequent_pct}%</td><td>${fmtPop(gcc.population_any_pct)}</td><td>${fmtPop(gcc.population_frequent_pct)}</td></tr>`);
  }
  if (outer) {
    rows.push(`<tr><td><strong>Outer CMA (in-tn-cma-other)</strong></td><td>${outer.admin_area_any_pct}%</td><td>${outer.admin_area_frequent_pct}%</td><td>${fmtPop(outer.population_any_pct)}</td><td>${fmtPop(outer.population_frequent_pct)}</td></tr>`);
  }
  tbody.innerHTML = rows.length ? rows.join("") : '<tr><td colspan="5" class="note">Outer CMA summary not attached in this snapshot.</td></tr>';
}

function renderReceipts() {
  document.getElementById("receiptsBody").innerHTML = (overviewData.source_receipts || []).map(r => `
    <tr>
      <td><strong>${r.source_key}</strong><br/><span class="note">${r.licence}</span></td>
      <td>${r.row_count_accepted} / ${r.row_count_excluded}</td>
      <td class="mono">${r.sha256.slice(0, 16)}…</td>
    </tr>
  `).join("");
  document.getElementById("exclusionsBody").innerHTML = (overviewData.exclusions_ledger || []).map(e => `
    <tr>
      <td>${e.source_key}</td>
      <td class="mono">${e.source_record_id}</td>
      <td>${e.reason_code}<br/><span class="note">${e.detail}</span></td>
    </tr>
  `).join("");
}

let map = null;
let streetLayer = null;
let satelliteLayer = null;
let wardsLayer = null;
let stopsLayer = null;
let cmaLayer = null;
let phase2Layer = null;

function initMap() {
  if (map || typeof L === "undefined") return;
  map = L.map("mapContainer", { preferCanvas: true }).setView([13.0827, 80.2707], 11);
  streetLayer = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: "&copy; OpenStreetMap contributors (ODbL-1.0)"
  });
  satelliteLayer = L.tileLayer(
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    {
      maxZoom: 19,
      attribution: "Tiles &copy; Esri, Maxar, Earthstar Geographics"
    }
  );
  applyBasemap();
}

function applyBasemap() {
  if (!map) return;
  const mode = document.getElementById("basemapSel").value;
  if (map.hasLayer(streetLayer)) map.removeLayer(streetLayer);
  if (map.hasLayer(satelliteLayer)) map.removeLayer(satelliteLayer);
  if (mode === "street") streetLayer.addTo(map);
  else if (mode === "satellite") satelliteLayer.addTo(map);
}

function zoomToPreset() {
  if (!map) return;
  const presetId = document.getElementById("presetSel").value;
  if (presetId && overviewData) {
    const p = overviewData.presets.find(x => x.preset_id === presetId);
    if (p) {
      const [lon, lat] = p.center_wgs84;
      map.setView([lat, lon], 14);
      return;
    }
  }
  if (wardsLayer && wardsLayer.getBounds().isValid()) {
    map.fitBounds(wardsLayer.getBounds(), { padding: [16, 16] });
  }
}

async function updateCmaLayer() {
  initMap();
  if (!map) return;
  if (cmaLayer) {
    map.removeLayer(cmaLayer);
    cmaLayer = null;
  }
  if (!document.getElementById("cmaToggle").checked) return;
  if (!cmaData) {
    cmaData = await (await fetch("/api/cma")).json();
  }
  if (cmaData && Array.isArray(cmaData.features) && cmaData.features.length > 0) {
    cmaLayer = L.geoJSON(cmaData, {
      style: {
        color: "#f97316",
        weight: 2.2,
        dashArray: "6, 6",
        fill: false,
        fillOpacity: 0
      },
      interactive: false
    }).addTo(map);
  }
}

async function updatePhase2Layer() {
  initMap();
  if (!map) return;
  if (phase2Layer) {
    map.removeLayer(phase2Layer);
    phase2Layer = null;
  }
  const banner = document.getElementById("phase2Disclosure");
  if (!document.getElementById("phase2Toggle").checked) {
    banner.style.display = "none";
    return;
  }
  if (!phase2Data) {
    phase2Data = await (await fetch("/api/cmrl-phase2")).json();
  }
  const disclosure = phase2Data.disclosure || "PLANNED / UNDER CONSTRUCTION — excluded from operating transit metrics.";
  banner.textContent = disclosure;
  banner.style.display = "block";
  const stations = phase2Data.stations || [];
  if (stations.length > 0) {
    phase2Layer = L.layerGroup();
    stations.forEach(st => {
      const tooltipHtml = `<strong>${st.station_name}</strong> (${st.corridor_id || "CMRL P2"})<br/><em>PLANNED / UNDER CONSTRUCTION</em><br/>${disclosure}`;
      L.circleMarker([st.lat, st.lon], {
        radius: 6,
        color: "#f43f5e",
        fillColor: "#0b1020",
        fillOpacity: 0.9,
        weight: 2.2,
        dashArray: "3, 2"
      })
        .bindTooltip(tooltipHtml)
        .addTo(phase2Layer);
    });
    phase2Layer.addTo(map);
  }
}

let congestionData = null;
let congestionLayer = null;

async function loadCongestion() {
  try {
    congestionData = await (await fetch("/api/congestion")).json();
  } catch (e) {
    congestionData = null;
  }
  renderCongestionPanel();
  if (document.getElementById("congestionToggle").checked) updateCongestionLayer();
}

function renderCongestionPanel() {
  const sumEl = document.getElementById("congestionSummary");
  const tbody = document.getElementById("congestionBody");
  if (!sumEl || !tbody) return;
  if (!congestionData || congestionData.status !== "active_lab_observations") {
    const cmd = (congestionData && congestionData.ingest_command) || ".venv/bin/python lab/gtfs_rt_poller.py --url <AUTHORIZED_GTFS_RT_JSON_URL>";
    sumEl.innerHTML = `<em>Awaiting authorized GTFS-RT feed (LAB PRIVATE · observed ≠ scheduled).</em> Ingest a snapshot with: <code class="mono">${cmd}</code>`;
    tbody.innerHTML = '<tr><td colspan="7" class="note">No observed GTFS-RT snapshots archived yet.</td></tr>';
    return;
  }
  const sp = congestionData.median_speed_kmh != null ? `${congestionData.median_speed_kmh} km/h` : "—";
  const dl = congestionData.median_delay_seconds != null ? `${congestionData.median_delay_seconds}s` : "—";
  const p90 = congestionData.p90_delay_seconds != null ? `${congestionData.p90_delay_seconds}s` : "—";
  const late = congestionData.late_share_pct != null ? `${congestionData.late_share_pct}%` : "—";
  sumEl.innerHTML = `<strong>Level: ${congestionData.congestion_level}</strong> · Obs: ${congestionData.observed_count} · Med Speed: ${sp} · Med Delay: ${dl} · P90 Delay: ${p90} · Late (>5m): ${late}`;
  const routes = congestionData.by_route || [];
  tbody.innerHTML = routes.length ? routes.map(r => `<tr>
    <td><strong>${r.route_id}</strong></td>
    <td>${r.observed_count}</td>
    <td>${r.median_speed_kmh != null ? r.median_speed_kmh + " km/h" : "—"}</td>
    <td>${r.median_delay_seconds != null ? r.median_delay_seconds + "s" : "—"}</td>
    <td>${r.p90_delay_seconds != null ? r.p90_delay_seconds + "s" : "—"}</td>
    <td>${r.observed_headway_min != null ? r.observed_headway_min + " min" : "—"}</td>
    <td>${r.congestion_level}</td>
  </tr>`).join("") : '<tr><td colspan="7" class="note">No route breakdown available.</td></tr>';
}

async function updateCongestionLayer() {
  initMap();
  if (!map) return;
  if (congestionLayer) {
    map.removeLayer(congestionLayer);
    congestionLayer = null;
  }
  if (!document.getElementById("congestionToggle").checked) return;
  if (!congestionData) {
    await loadCongestion();
  }
  const pts = (congestionData && congestionData.vehicle_points) || [];
  if (!pts.length) return;
  congestionLayer = L.layerGroup();
  pts.forEach(p => {
    const color = p.speed_kmh != null ? (p.speed_kmh < 12 ? "#ef4444" : p.speed_kmh < 20 ? "#f59e0b" : "#22c55e") : "#f59e0b";
    L.circleMarker([p.latitude, p.longitude], {
      radius: 5,
      color,
      fillColor: color,
      fillOpacity: 0.85,
      weight: 1.5
    })
      .bindTooltip(`<strong>${p.route_id || "RT Vehicle"}</strong> (${p.vehicle_id || "obs"})<br/>Speed: ${p.speed_kmh != null ? p.speed_kmh + " km/h" : "N/A"} · Delay: ${p.delay_seconds != null ? p.delay_seconds + "s" : "N/A"}`)
      .addTo(congestionLayer);
  });
  congestionLayer.addTo(map);
}

function drawMap() {
  initMap();
  if (!map) return;
  if (wardsLayer) map.removeLayer(wardsLayer);
  if (stopsLayer) map.removeLayer(stopsLayer);

  const satMode = document.getElementById("basemapSel").value === "satellite";
  wardLayersByNo = {};
  wardsLayer = L.geoJSON(wardsData, {
    style: f => {
      const pct = f.properties.frequent_service_area_pct || 0;
      const fillOpacity = 0.15 + 0.55 * (pct / 100);
      return {
        color: satMode ? "#f8fafc" : "#1e293b",
        weight: 0.9,
        fillColor: "#0284c7",
        fillOpacity: Number(fillOpacity.toFixed(3))
      };
    },
    onEachFeature: (f, layer) => {
      const p = f.properties;
      wardLayersByNo[p.ward_no] = layer;
      const popTxt = p.frequent_service_pop_pct != null ? `${p.frequent_service_pop_pct}%` : "N/A";
      const summaryHtml = `<strong>Ward #${p.ward_no}</strong> (${p.zone_no} · ${p.zone_name})<br/>Area: ${p.area_km2} km² · Any: ${p.any_service_area_pct}% · Freq: ${p.frequent_service_area_pct}% · Pop Freq: ${popTxt}`;
      const popupHtml = `${summaryHtml}<br/><a class="brief-link" href="/api/brief?ward=${p.ward_no}" target="_blank" rel="noopener">Brief</a>`;
      layer.bindPopup(popupHtml);
      layer.on("mouseover", () => {
        document.getElementById("hoverInfo").innerHTML = summaryHtml;
        layer.setStyle({ weight: 2, color: "#fbbf24" });
      });
      layer.on("mouseout", () => {
        wardsLayer.resetStyle(layer);
      });
    }
  }).addTo(map);

  const renderer = L.canvas({ padding: 0.5 });
  stopsLayer = L.layerGroup();
  (stopsData || []).forEach(s => {
    if (s.departures <= 0) return;
    L.circleMarker([s.stop_lat, s.stop_lon], {
      renderer,
      radius: s.operator_id === "MTC" ? 2.5 : 4.5,
      color: OP_COLORS[s.operator_id] || "#cbd5e1",
      fillColor: OP_COLORS[s.operator_id] || "#cbd5e1",
      fillOpacity: 0.85,
      weight: 0.5
    })
      .bindTooltip(`${s.stop_name} (${s.operator_id}: ${s.departures} dep)`)
      .addTo(stopsLayer);
  });
  stopsLayer.addTo(map);

  if (document.getElementById("cmaToggle").checked) updateCmaLayer();
  if (document.getElementById("phase2Toggle").checked) updatePhase2Layer();
  if (document.getElementById("congestionToggle").checked) updateCongestionLayer();

  if (!document.getElementById("presetSel").value && wardsLayer.getBounds().isValid() && !map._asterFitted) {
    map.fitBounds(wardsLayer.getBounds(), { padding: [16, 16] });
    map._asterFitted = true;
  }
}

document.getElementById("windowSel").onchange = loadAll;
document.getElementById("radiusSel").onchange = loadAll;
document.getElementById("calendarSel").onchange = loadAll;
document.getElementById("presetSel").onchange = zoomToPreset;
document.getElementById("basemapSel").onchange = () => { applyBasemap(); drawMap(); };
document.getElementById("cmaToggle").onchange = updateCmaLayer;
document.getElementById("phase2Toggle").onchange = updatePhase2Layer;
document.getElementById("congestionToggle").onchange = updateCongestionLayer;
document.getElementById("wardSearch").oninput = renderWardsTable;
document.getElementById("zoneFilter").onchange = renderWardsTable;
document.getElementById("exportCsvBtn").onclick = downloadWardsCsv;
document.getElementById("compareWardA").onchange = loadCompare;
document.getElementById("compareWardB").onchange = loadCompare;
document.getElementById("compareBtn").onclick = loadCompare;
document.querySelectorAll("#tab-wards th.sortable").forEach(th => {
  th.onclick = () => {
    const key = th.dataset.sort;
    if (wardSortKey === key) {
      wardSortDir *= -1;
    } else {
      wardSortKey = key;
      wardSortDir = key === "ward_no" ? 1 : -1;
    }
    renderWardsTable();
  };
});
document.getElementById("wardsBody").onclick = e => {
  if (e.target.closest("a")) return;
  const tr = e.target.closest("tr[data-ward-no]");
  if (tr) zoomToWard(Number(tr.dataset.wardNo));
};
loadAll();
loadCongestion();
</script>
</body>
</html>
"""

COMPARE_WINDOWS = (
    "weekday_am",
    "weekday_pm",
    "saturday_midday",
    "late_evening",
)


def _safe_filename_token(val: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", val).strip("_") or "all"


def make_handler(
    db_path: Path,
    presets_path: Path,
    cma_path: Path | None = None,
    cmrl_phase2_path: Path | None = None,
):
    presets = json.loads(presets_path.read_text(encoding="utf-8")).get("presets", [])
    cma_file = cma_path if cma_path is not None else ROOT / "data" / "raw" / "boundaries" / "CMA.geojson"
    phase2_file = (
        cmrl_phase2_path
        if cmrl_phase2_path is not None
        else ROOT / "data" / "qualified" / "cmrl_phase2_planned.json"
    )

    class LabHandler(BaseHTTPRequestHandler):
        def _send_json(self, payload: object, status: int = 200) -> None:
            body = json.dumps(payload, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, html_text: str, status: int = 200) -> None:
            body = html_text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_csv(self, csv_text: str, filename: str, status: int = 200) -> None:
            body = csv_text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)

            if parsed.path == "/":
                self._send_html(HTML_PAGE, status=HTTPStatus.OK)
                return

            if parsed.path == "/api/cma":
                if cma_file.exists():
                    self._send_json(json.loads(cma_file.read_text(encoding="utf-8")))
                else:
                    self._send_json({"type": "FeatureCollection", "features": []})
                return

            if parsed.path == "/api/cmrl-phase2":
                if phase2_file.exists():
                    self._send_json(json.loads(phase2_file.read_text(encoding="utf-8")))
                else:
                    self._send_json({"stations": [], "disclosure": ""})
                return

            if parsed.path == "/api/brief":
                ward_raw = qs.get("ward", [""])[0]
                try:
                    ward_no = int(ward_raw)
                except ValueError:
                    self._send_json({"error": "ward must be an integer between 1 and 200"}, status=400)
                    return
                if not (1 <= ward_no <= 200):
                    self._send_json({"error": "ward must be an integer between 1 and 200"}, status=400)
                    return
                try:
                    brief_data = build_ward_brief_data(db_path=db_path, ward_no=ward_no)
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=404)
                    return
                self._send_html(render_ward_brief_html(brief_data), status=HTTPStatus.OK)
                return

            con = duckdb.connect(str(db_path), read_only=True)
            try:
                def fetch_dicts(sql: str, params: list[object] | None = None) -> list[dict]:
                    cur = con.execute(sql, params) if params is not None else con.execute(sql)
                    cols = [d[0] for d in cur.description]
                    return [dict(zip(cols, row)) for row in cur.fetchall()]

                def get_tables() -> set[str]:
                    return {
                        t[0]
                        for t in con.execute(
                            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
                        ).fetchall()
                    }

                if parsed.path == "/api/overview":
                    tables = get_tables()
                    outer_cma = (
                        fetch_dicts("SELECT * FROM screening_outer_cma_summary")
                        if "screening_outer_cma_summary" in tables
                        else []
                    )
                    self._send_json(
                        {
                            "meta": fetch_dicts("SELECT * FROM snapshot_meta"),
                            "source_receipts": fetch_dicts("SELECT * FROM source_receipts"),
                            "exclusions_ledger": fetch_dicts("SELECT * FROM exclusions_ledger"),
                            "expired_calendars": fetch_dicts("SELECT * FROM expired_calendars"),
                            "city_summary": fetch_dicts("SELECT * FROM screening_city_summary"),
                            "outer_cma_summary": outer_cma,
                            "presets": presets,
                        }
                    )
                    return

                if parsed.path == "/api/operators":
                    win = qs.get("window_id", ["weekday_am"])[0]
                    try:
                        rad = int(qs.get("radius_m", ["800"])[0])
                    except ValueError:
                        self._send_json({"error": "radius_m must be an integer"}, status=400)
                        return
                    cal_mode = qs.get("calendar_mode", ["all_including_expired"])[0]
                    if "screening_operator_summary" not in get_tables():
                        self._send_json([])
                        return
                    rows = fetch_dicts(
                        """
                        SELECT calendar_mode, operator_id, window_id, window_label, radius_m,
                               active_stops_count, frequent_stops_count,
                               admin_area_any_pct, admin_area_frequent_pct,
                               population_any_pct, population_frequent_pct
                        FROM screening_operator_summary
                        WHERE window_id = ? AND radius_m = ? AND calendar_mode = ?
                        ORDER BY operator_id
                        """,
                        [win, rad, cal_mode],
                    )
                    self._send_json(rows)
                    return

                if parsed.path == "/api/wards":
                    win = qs.get("window_id", ["weekday_am"])[0]
                    try:
                        rad = int(qs.get("radius_m", ["800"])[0])
                    except ValueError:
                        self._send_json({"error": "radius_m must be an integer"}, status=400)
                        return
                    cal_mode = qs.get("calendar_mode", ["all_including_expired"])[0]
                    cur = con.execute(
                        """
                        SELECT w.unit_id, w.ward_no, w.zone_no, w.zone_name, w.area_km2,
                               w.geometry_json, m.any_service_area_pct, m.frequent_service_area_pct,
                               m.any_service_pop_pct, m.frequent_service_pop_pct
                        FROM wards w
                        JOIN screening_ward_metrics m ON w.unit_id = m.unit_id
                        WHERE m.window_id = ? AND m.radius_m = ? AND m.calendar_mode = ?
                        ORDER BY w.ward_no
                        """,
                        [win, rad, cal_mode],
                    )
                    features = []
                    for row in cur.fetchall():
                        features.append(
                            {
                                "type": "Feature",
                                "properties": {
                                    "unit_id": row[0],
                                    "ward_no": row[1],
                                    "zone_no": row[2],
                                    "zone_name": row[3],
                                    "area_km2": row[4],
                                    "any_service_area_pct": row[6],
                                    "frequent_service_area_pct": row[7],
                                    "any_service_pop_pct": row[8],
                                    "frequent_service_pop_pct": row[9],
                                },
                                "geometry": json.loads(row[5]),
                            }
                        )
                    self._send_json({"type": "FeatureCollection", "features": features})
                    return

                if parsed.path == "/api/export-wards.csv":
                    win = qs.get("window_id", ["weekday_am"])[0]
                    try:
                        rad = int(qs.get("radius_m", ["800"])[0])
                    except ValueError:
                        self._send_json({"error": "radius_m must be an integer"}, status=400)
                        return
                    cal_mode = qs.get("calendar_mode", ["all_including_expired"])[0]
                    cur = con.execute(
                        """
                        SELECT w.ward_no, w.unit_id, w.zone_no, w.zone_name, w.area_km2,
                               m.window_id, m.radius_m, m.calendar_mode,
                               m.any_service_area_pct, m.frequent_service_area_pct,
                               m.any_service_pop_pct, m.frequent_service_pop_pct
                        FROM wards w
                        JOIN screening_ward_metrics m ON w.unit_id = m.unit_id
                        WHERE m.window_id = ? AND m.radius_m = ? AND m.calendar_mode = ?
                        ORDER BY w.ward_no
                        """,
                        [win, rad, cal_mode],
                    )
                    buf = io.StringIO()
                    writer = csv.writer(buf)
                    writer.writerow(
                        [
                            "ward_no",
                            "unit_id",
                            "zone_no",
                            "zone_name",
                            "area_km2",
                            "window_id",
                            "radius_m",
                            "calendar_mode",
                            "any_service_area_pct",
                            "frequent_service_area_pct",
                            "gap_pct",
                            "any_service_pop_pct",
                            "frequent_service_pop_pct",
                        ]
                    )
                    for r in cur.fetchall():
                        any_pct = float(r[8]) if r[8] is not None else 0.0
                        freq_pct = float(r[9]) if r[9] is not None else 0.0
                        gap_pct = round(any_pct - freq_pct, 2)
                        writer.writerow(
                            [
                                r[0],
                                r[1],
                                r[2],
                                r[3],
                                r[4],
                                r[5],
                                r[6],
                                r[7],
                                r[8],
                                r[9],
                                gap_pct,
                                "" if r[10] is None else r[10],
                                "" if r[11] is None else r[11],
                            ]
                        )
                    fname = (
                        f"chennai_wards_{_safe_filename_token(win)}_"
                        f"{rad}m_{_safe_filename_token(cal_mode)}.csv"
                    )
                    self._send_csv(buf.getvalue(), filename=fname, status=HTTPStatus.OK)
                    return

                if parsed.path == "/api/compare":
                    ward_a_raw = qs.get("ward_a", [""])[0]
                    ward_b_raw = qs.get("ward_b", [""])[0]
                    try:
                        ward_a = int(ward_a_raw)
                        ward_b = int(ward_b_raw)
                    except ValueError:
                        self._send_json(
                            {"error": "ward_a and ward_b must be integers between 1 and 200"},
                            status=400,
                        )
                        return
                    if not (1 <= ward_a <= 200 and 1 <= ward_b <= 200):
                        self._send_json(
                            {"error": "ward_a and ward_b must be integers between 1 and 200"},
                            status=400,
                        )
                        return
                    try:
                        rad = int(qs.get("radius_m", ["800"])[0])
                    except ValueError:
                        self._send_json({"error": "radius_m must be an integer"}, status=400)
                        return
                    cal_mode = qs.get("calendar_mode", ["all_including_expired"])[0]

                    ward_rows = fetch_dicts(
                        """
                        SELECT unit_id, ward_no, zone_no, zone_name, area_km2
                        FROM wards
                        WHERE ward_no IN (?, ?)
                        """,
                        [ward_a, ward_b],
                    )
                    wards_by_no = {int(r["ward_no"]): r for r in ward_rows}
                    for wno in (ward_a, ward_b):
                        if wno not in wards_by_no:
                            self._send_json({"error": f"Ward {wno} not found"}, status=404)
                            return

                    metric_rows = fetch_dicts(
                        """
                        SELECT ward_no, window_id, any_service_area_pct, frequent_service_area_pct,
                               any_service_pop_pct, frequent_service_pop_pct
                        FROM screening_ward_metrics
                        WHERE ward_no IN (?, ?) AND radius_m = ? AND calendar_mode = ?
                        """,
                        [ward_a, ward_b, rad, cal_mode],
                    )
                    metrics_map: dict[tuple[int, str], dict] = {}
                    for m in metric_rows:
                        any_pct = float(m["any_service_area_pct"]) if m["any_service_area_pct"] is not None else 0.0
                        freq_pct = (
                            float(m["frequent_service_area_pct"])
                            if m["frequent_service_area_pct"] is not None
                            else 0.0
                        )
                        metrics_map[(int(m["ward_no"]), str(m["window_id"]))] = {
                            "any_service_area_pct": m["any_service_area_pct"],
                            "frequent_service_area_pct": m["frequent_service_area_pct"],
                            "gap_pct": round(any_pct - freq_pct, 2),
                            "any_service_pop_pct": m["any_service_pop_pct"],
                            "frequent_service_pop_pct": m["frequent_service_pop_pct"],
                        }

                    def pack_ward(wno: int) -> dict:
                        info = dict(wards_by_no[wno])
                        info["metrics"] = {
                            win_id: metrics_map.get((wno, win_id))
                            for win_id in COMPARE_WINDOWS
                        }
                        return info

                    def diff_val(a: float | None, b: float | None) -> float | None:
                        if a is None or b is None:
                            return None
                        return round(float(a) - float(b), 2)

                    comparison = []
                    for win_id in COMPARE_WINDOWS:
                        ma = metrics_map.get((ward_a, win_id))
                        mb = metrics_map.get((ward_b, win_id))
                        comparison.append(
                            {
                                "window_id": win_id,
                                "ward_a": ma,
                                "ward_b": mb,
                                "delta_any_area_pct": diff_val(
                                    ma["any_service_area_pct"] if ma else None,
                                    mb["any_service_area_pct"] if mb else None,
                                ),
                                "delta_frequent_area_pct": diff_val(
                                    ma["frequent_service_area_pct"] if ma else None,
                                    mb["frequent_service_area_pct"] if mb else None,
                                ),
                                "delta_gap_pct": diff_val(
                                    ma["gap_pct"] if ma else None,
                                    mb["gap_pct"] if mb else None,
                                ),
                                "delta_frequent_pop_pct": diff_val(
                                    ma["frequent_service_pop_pct"] if ma else None,
                                    mb["frequent_service_pop_pct"] if mb else None,
                                ),
                            }
                        )

                    self._send_json(
                        {
                            "radius_m": rad,
                            "calendar_mode": cal_mode,
                            "windows": list(COMPARE_WINDOWS),
                            "ward_a": pack_ward(ward_a),
                            "ward_b": pack_ward(ward_b),
                            "comparison": comparison,
                        }
                    )
                    return

                if parsed.path == "/api/feeder-audit":
                    if "feeder_audit" not in get_tables():
                        self._send_json([])
                        return
                    self._send_json(fetch_dicts("SELECT * FROM feeder_audit"))
                    return

                if parsed.path == "/api/phase2-impact":
                    tables = get_tables()
                    has_sum = "phase2_impact_summary" in tables
                    has_wards = "phase2_impact_wards" in tables
                    if not has_sum and not has_wards:
                        self._send_json({})
                        return
                    self._send_json(
                        {
                            "summary": fetch_dicts("SELECT * FROM phase2_impact_summary") if has_sum else [],
                            "wards": fetch_dicts("SELECT * FROM phase2_impact_wards") if has_wards else [],
                        }
                    )
                    return

                if parsed.path == "/api/congestion":
                    from lab.congestion import summarize_congestion

                    self._send_json(summarize_congestion(db_path))
                    return

                if parsed.path == "/api/notes":
                    if "rwa_field_notes" not in get_tables():
                        self._send_json([])
                        return
                    ward_filter = qs.get("ward", [""])[0].strip()
                    if ward_filter:
                        try:
                            wno = int(ward_filter)
                        except ValueError:
                            self._send_json({"error": "ward must be an integer"}, status=400)
                            return
                        self._send_json(
                            fetch_dicts("SELECT * FROM rwa_field_notes WHERE ward_no = ?", [wno])
                        )
                        return
                    self._send_json(fetch_dicts("SELECT * FROM rwa_field_notes"))
                    return

                if parsed.path == "/api/stops":
                    win = qs.get("window_id", ["weekday_am"])[0]
                    col = {
                        "weekday_am": "weekday_am_dep",
                        "weekday_pm": "weekday_pm_dep",
                        "saturday_midday": "saturday_midday_dep",
                        "late_evening": "late_evening_dep",
                    }.get(win, "weekday_am_dep")
                    cur = con.execute(
                        f"SELECT stop_id, stop_name, operator_id, stop_lat, stop_lon, {col} FROM stops"
                    )
                    self._send_json(
                        [
                            {
                                "stop_id": r[0],
                                "stop_name": r[1],
                                "operator_id": r[2],
                                "stop_lat": r[3],
                                "stop_lon": r[4],
                                "departures": r[5],
                            }
                            for r in cur.fetchall()
                        ]
                    )
                    return

                self._send_json({"error": "Not found"}, status=404)
            finally:
                con.close()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    return LabHandler


def main() -> None:
    parser = argparse.ArgumentParser(description="Run lightweight ASTER Lab DuckDB viewer")
    parser.add_argument("--db-path", type=Path, default=ROOT / "data" / "lab" / "aster_chennai_lab.duckdb")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8780)
    args = parser.parse_args()

    handler = make_handler(args.db_path, ROOT / "cities" / "chennai" / "presets.json")
    try:
        server = ThreadingHTTPServer((args.host, args.port), handler)
    except OSError:
        server = ThreadingHTTPServer((args.host, 0), handler)
    actual_port = server.server_address[1]
    print(f"ASTER Lab viewer listening at http://{args.host}:{actual_port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
