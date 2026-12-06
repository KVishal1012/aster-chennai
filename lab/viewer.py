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
import os
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlparse

import duckdb

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lab.brief import build_ward_brief_data, render_ward_brief_html
from lab.field_notes import add_note, delete_note

HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ASTER Lab · Chennai Transit Screening</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <script src="/assets/map3d.js" defer></script>
  <script src="/assets/hub3d.js" defer></script>
  <style>
    :root { --bg:#0b1020; --panel:#131b31; --border:#253256; --text:#e6ecf8; --muted:#95a4c7; --accent:#38bdf8; --good:#34d399; --warn:#fbbf24; }
    * { box-sizing: border-box; }
    body { margin:0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:var(--bg); color:var(--text); }
    header { padding:12px 20px; border-bottom:1px solid var(--border); background:#0f162b; display:flex; flex-direction:column; gap:10px; }
    .header-top { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:10px; }
    .brand-title { font-size:17px; font-weight:700; letter-spacing:-0.01em; }
    .brand-sub { font-size:12px; color:var(--muted); margin-top:2px; }
    .badge { font-size:11px; padding:3px 9px; border-radius:999px; background:#1e293b; border:1px solid #334155; color:var(--warn); font-weight:600; }
    .controls { display:flex; flex-wrap:wrap; gap:10px; align-items:flex-end; }
    .ctrl-group { display:flex; flex-direction:column; gap:3px; }
    .ctrl-label { font-size:10px; font-weight:600; text-transform:uppercase; letter-spacing:0.05em; color:var(--muted); }
    .overlay-group { display:flex; flex-wrap:wrap; gap:6px; align-items:center; }
    .guide-box { display:none; background:#0c1326; border:1px solid #2d3f6b; border-radius:8px; padding:12px 14px; font-size:12px; line-height:1.5; }
    .guide-grid { display:grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap:10px; margin-top:6px; }
    .guide-item strong { color:var(--accent); }
    .chips { display:flex; flex-wrap:wrap; gap:6px; margin-bottom:8px; }
    .chip { background:#0f162b; color:var(--muted); border:1px solid var(--border); border-radius:999px; padding:4px 10px; font-size:11px; font-weight:600; cursor:pointer; }
    .chip.active, .chip:hover { color:var(--text); border-color:var(--accent); background:#162342; }
    .pct-pill { display:inline-block; padding:2px 7px; border-radius:6px; font-weight:600; font-size:11px; min-width:52px; text-align:center; }
    .pct-high { background:rgba(52,211,153,0.16); color:#34d399; }
    .pct-mid { background:rgba(251,191,36,0.16); color:#fbbf24; }
    .pct-low { background:rgba(244,63,94,0.18); color:#fb7185; }
    .pct-gap { background:rgba(249,115,22,0.18); color:#fb923c; }
    .kpi .sub { font-size:11px; color:var(--muted); margin-top:3px; }
    .legend-bar { display:flex; flex-wrap:wrap; align-items:center; gap:10px; margin-top:8px; font-size:11px; color:var(--muted); }
    .scale-grad { display:inline-block; width:72px; height:9px; border-radius:4px; background:linear-gradient(90deg, rgba(2,132,199,0.18), rgba(2,132,199,0.85)); border:1px solid var(--border); vertical-align:middle; margin:0 4px; }
    .brief-btn { display:inline-block; padding:3px 8px; border-radius:5px; background:#0f162b; border:1px solid var(--border); color:var(--accent); text-decoration:none; font-size:11px; font-weight:600; }
    .brief-btn:hover { border-color:var(--accent); background:#162342; }
    select, input[type="search"], input[type="text"], input[type="number"] { background:var(--panel); color:var(--text); border:1px solid var(--border); border-radius:6px; padding:6px 10px; font-size:13px; }
    .btn { background:#0f162b; color:var(--accent); border:1px solid var(--border); border-radius:6px; padding:6px 10px; font-size:12px; font-weight:600; cursor:pointer; }
    .btn:hover { border-color:var(--accent); background:#16213d; }
    .note-form { background:#0f162b; border:1px solid var(--border); border-radius:8px; padding:10px; margin-bottom:10px; display:flex; flex-direction:column; gap:8px; }
    .note-form-row { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
    .note-form input, .note-form select { font-size:12px; padding:5px 8px; }
    .note-del-btn { background:rgba(244,63,94,0.12); color:#fda4af; border-color:rgba(244,63,94,0.45); padding:3px 7px; font-size:11px; }
    .note-del-btn:hover { border-color:#fb7185; background:rgba(244,63,94,0.22); }
    .toolbar { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-bottom:8px; }
    .toolbar input[type="search"] { flex:1; min-width:160px; font-size:12px; padding:5px 9px; }
    .toolbar select { font-size:12px; padding:5px 8px; }
    .toggle { display:inline-flex; align-items:center; gap:6px; background:var(--panel); color:var(--text); border:1px solid var(--border); border-radius:6px; padding:5px 9px; font-size:12px; cursor:pointer; user-select:none; }
    .toggle input { accent-color: var(--accent); cursor:pointer; margin:0; }
    .brief-link { color:var(--accent); text-decoration:none; font-weight:600; }
    .brief-link:hover { text-decoration:underline; }
    .leaflet-popup-content .brief-link { color:#0284c7; }
    .disclosure-banner { display:none; margin-top:6px; padding:6px 10px; border-radius:6px; background:rgba(244,63,94,0.12); border:1px solid rgba(244,63,94,0.45); color:#fda4af; font-size:11px; }
    main { display:grid; grid-template-columns: 1.3fr 1.05fr; gap:16px; padding:14px 20px; height: calc(100vh - 122px); }
    .card { background:var(--panel); border:1px solid var(--border); border-radius:10px; padding:14px; display:flex; flex-direction:column; overflow:hidden; }
    .kpis { display:grid; grid-template-columns: repeat(4, 1fr); gap:10px; margin-bottom:12px; }
    .kpi { background:#0f162b; border:1px solid var(--border); border-radius:8px; padding:10px; }
    .kpi .label { font-size:11px; color:var(--muted); }
    .kpi .val { font-size:20px; font-weight:700; margin-top:4px; color:var(--accent); }
    #mapContainer { width:100%; height:100%; background:#080d1a; border-radius:8px; border:1px solid var(--border); }
    #map3dContainer, #hub3dContainer { position:absolute; inset:0; width:100%; height:100%; background:#080d1a; border-radius:8px; border:1px solid var(--border); overflow:hidden; }
    .view-mode-switcher { margin-bottom:0; box-shadow:var(--shadow); }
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
  <header class="app-header">
    <div class="header-top">
      <div>
        <div class="brand-title">ASTER Chennai · Lab <span style="font-weight:400; color:var(--muted);">(சென்னை)</span></div>
        <div class="brand-sub">How close do Chennai residents live to frequent MTC buses, Metro, Suburban Rail, and MRTS?</div>
      </div>
      <div class="header-actions">
        <span class="badge">Lab Private · Scheduled Timetables</span>
        <button id="themeToggle" class="btn" aria-label="Toggle light or dark theme">☀ Light</button><button id="guideBtn" class="btn" type="button">? How to Read This</button>
      </div>
    </div>
    <div id="guideBox" class="guide-box guide-popover">
      <strong>Quick Guide to Metrics</strong>
      <div class="guide-grid">
        <div class="guide-item"><strong>Any Transit:</strong> % of ward land within walking distance of at least 1 scheduled trip in this window.</div>
        <div class="guide-item"><strong>Frequent (≥4/hr):</strong> % of ward land near stops with a bus/train every 15 min or better.</div>
        <div class="guide-item"><strong>Wait-Time Gap:</strong> Any Transit minus Frequent. High gap = stops exist, but riders face long waits.</div>
        <div class="guide-item"><strong>Residents Covered:</strong> % of modelled 2025 residents (WorldPop 100 m) living near frequent transit.</div>
        <div class="guide-item"><strong>Print Report:</strong> Opens a printable Ward Transit Brief for RWAs, CUMTA, MTC, or GCC.</div>
        <div class="guide-item"><strong>Live Congestion (RT):</strong> Optional Lab-only observed vehicle speeds &amp; delays (separate from schedules).</div>
      </div>
    </div>
  </header>
    <div class="controls screening-controls">
      <div class="ctrl-group">
        <span class="ctrl-label">Time Window</span>
        <select id="windowSel">
          <option value="weekday_am">Weekday Morning (7–9 AM)</option>
          <option value="weekday_pm">Weekday Evening (5–7 PM)</option>
          <option value="saturday_midday">Saturday Midday (12–2 PM)</option>
          <option value="late_evening">Late Evening (9–11 PM)</option>
        </select>
      </div>
      <div class="ctrl-group">
        <span class="ctrl-label">Walking Distance</span>
        <select id="radiusSel">
          <option value="400">5-min walk (400 m)</option>
          <option value="800" selected>10-min walk (800 m)</option>
          <option value="1600">20-min walk (1,600 m)</option>
        </select>
      </div>
      <div class="ctrl-group">
        <span class="ctrl-label">Focus Area</span>
        <select id="presetSel"><option value="">All Chennai (200 Wards)</option></select>
      </div>
      <div class="ctrl-group">
        <span class="ctrl-label">Timetable Scope</span>
        <select id="calendarSel">
          <option value="all_including_expired" selected>Include 2021 Metro (CMRL-WD)</option>
          <option value="active_only">Active Only (Excl. 2021 Metro)</option>
        </select>
      </div>
    </div>

  <main>
    <section class="card">
      <div class="kpis" id="kpis"></div>
      <div class="map-mode-bar"><div class="segmented view-mode-switcher" role="group" aria-label="Map View Mode"><button id="view2dBtn" type="button" aria-pressed="true">🗺 2D Map</button><button id="view3dCityBtn" type="button" aria-pressed="false">🌆 3D City Twin</button><button id="view3dHubBtn" type="button" aria-pressed="false">🏛 3D Hub Diorama</button></div></div>
      <div class="map-tools"><button id="resetView" type="button">↺ Reset / Clear Route</button><details class="layers-drawer"><summary>Map Layers</summary><div class="layers-content">      <div class="ctrl-group">
        <span class="ctrl-label">Map Style</span>
        <select id="basemapSel">
          <option value="street" selected>Street Map (OSM)</option>
          <option value="satellite">Satellite (Esri)</option>
          <option value="none">Dark Minimal</option>
        </select>
      </div>
      <div class="ctrl-group">
        <span class="ctrl-label">Map Overlays</span>
        <div class="overlay-group">
          <label class="toggle"><input type="checkbox" id="cmaToggle" /> CMA Boundary</label>
          <label class="toggle"><input type="checkbox" id="cmaGridToggle" /> Outer CMA 1 km² Grid</label>
          <label class="toggle"><input type="checkbox" id="phase2Toggle" /> CMRL Phase 2 (Planned)</label>
          <label class="toggle"><input type="checkbox" id="suburbanExtToggle" /> Suburban &amp; MRTS Ext (Planned)</label>
          <label class="toggle"><input type="checkbox" id="feederLoopsToggle" /> Proposed Feeders (OR-Tools)</label>
          <label class="toggle"><input type="checkbox" id="departingNowToggle" /> Departing Now (IST)</label>
          <label class="toggle"><input type="checkbox" id="congestionToggle" /> Live Congestion (RT)</label>
        </div>
      </div>
<label><input id="stopsToggle" type="checkbox" /> Transit stops</label><p id="basemapStatus" class="note" role="status"></p></div></details></div>
      <div class="map-shell">
        <div id="mapContainer"></div>
        <div id="map3dContainer" hidden></div>
        <div id="hub3dContainer" hidden></div>
        <div id="hoverInfo" class="note" style="position:absolute; left:10px; bottom:10px; z-index:1000; background:rgba(11,16,32,0.92); padding:7px 11px; border-radius:6px; border:1px solid var(--border); max-width:90%;">Hover or click any ward on the map or table to inspect coverage</div>
      </div>
      <section id="wardInspector" class="inspector" aria-label="Selected ward" hidden></section>
      <div class="legend-bar">
        <span><strong>Coverage:</strong>
          <span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:#e11d48;vertical-align:middle;margin-left:4px;"></span> &lt;35%
          <span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:#f97316;vertical-align:middle;margin-left:4px;"></span> 35–54%
          <span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:#f59e0b;vertical-align:middle;margin-left:4px;"></span> 55–74%
          <span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:#06b6d4;vertical-align:middle;margin-left:4px;"></span> 75–89%
          <span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:#10b981;vertical-align:middle;margin-left:4px;"></span> ≥90%
        </span>
        <span><span style="color:#2563eb;font-size:13px;">●</span> MTC Bus</span>
        <span><span style="color:#9333ea;font-size:13px;">●</span> Metro P1</span>
        <span><span style="color:#059669;font-size:13px;">●</span> Suburban Rail</span>
        <span><span style="color:#d97706;font-size:13px;">●</span> MRTS</span>
        <span><span style="color:#e11d48;font-size:13px;">○</span> Planned Metro P2</span>
        <span><span style="color:#f97316;font-size:13px;">╌</span> CMA Outer</span>
      </div>
      <div id="phase2Disclosure" class="disclosure-banner"></div>
    </section>
    <section class="card">
      <nav class="workspace-tabs" aria-label="Workspaces">
<button class="tab active" data-workspace="wards">Wards &amp; Compare</button>
<button class="tab" data-workspace="transit">Transit &amp; Journey</button>
<button class="tab" data-workspace="planning">Planning &amp; Live Labs</button>
<button class="tab" data-workspace="data">Data &amp; Receipts</button>
</nav><div id="workspaceSubnav" class="segmented" aria-label="Workspace views"></div>
      <div id="tab-timetable" class="scroll" style="display:none;">
        <div class="toolbar">
          <input id="ttQuery" type="search" placeholder="Bus/train no. (29A, 21G, 40001), line (South Line, Blue Line), IR code (TBM, VLCY), or area…" />
          <select id="ttDaySel" aria-label="Timetable Day">
            <option value="weekday" selected>Weekday</option>
            <option value="saturday">Saturday</option>
            <option value="sunday">Sunday</option>
          </select>
          <button id="ttSearchBtn" class="btn" type="button">Show Timetable</button>
          <button id="ttNowBtn" class="btn" type="button" style="color:var(--good);">⏱ Departing Next 30m (IST)</button>
        </div>
        <div class="chips" id="ttExampleChips">
          <button class="chip" data-tt="South Line" type="button" style="border-color:#059669;">S · South Line</button>
          <button class="chip" data-tt="North Line" type="button" style="border-color:#ef4444;">N · North Line</button>
          <button class="chip" data-tt="West Line" type="button" style="border-color:#22c55e;">W · West Line</button>
          <button class="chip" data-tt="South West Line" type="button" style="border-color:#f97316;">SW · South West Line</button>
          <button class="chip" data-tt="MRTS Line" type="button" style="border-color:#d97706;">M · MRTS Line</button>
          <button class="chip" data-tt="Blue Line" type="button" style="border-color:#9333ea;">Metro Blue Line</button>
          <button class="chip" data-tt="Green Line" type="button" style="border-color:#10b981;">Metro Green Line</button>
          <button class="chip" data-tt="21G" type="button">Bus 21G</button>
          <button class="chip" data-tt="29A" type="button">Bus 29A</button>
          <button class="chip" data-tt="TBM" type="button">Tambaram (TBM)</button>
          <button class="chip" data-tt="VLCY" type="button">Velachery (VLCY)</button>
          <button class="chip" data-tt="தி. நகர்" type="button">தி. நகர் (T. Nagar)</button>
        </div>
        <div class="note-form" style="margin-bottom:10px;">
          <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px;">
            <strong style="font-size:12px; color:var(--accent);">⇄ Point-to-Point Journey &amp; Next-Train Planner (From → To)</strong>
            <span class="note" style="margin:0;">Direct &amp; 1-transfer multimodal routes with live IST departure countdowns</span>
          </div>
          <div class="note-form-row">
            <input id="jpFromInput" type="text" placeholder="From station / stop / IR code (e.g. Tambaram, TBM)…" style="flex:1; min-width:140px;" />
            <button id="jpSwapBtn" class="btn" type="button" title="Swap From and To">⇄</button>
            <input id="jpToInput" type="text" placeholder="To station / stop / IR code (e.g. Guindy, Velachery, Airport)…" style="flex:1; min-width:140px;" />
            <button id="jpPlanBtn" class="btn" type="button" style="color:var(--good);">Plan Journey (IST)</button>
          </div>
          <div class="chips" id="jpExampleChips" style="margin-bottom:0;">
            <button class="chip" data-from="Tambaram" data-to="Guindy" type="button">Tambaram → Guindy</button>
            <button class="chip" data-from="Tambaram" data-to="Velachery" type="button">Tambaram → Velachery</button>
            <button class="chip" data-from="Wimco Nagar" data-to="Airport" type="button">Wimco Nagar → Airport</button>
            <button class="chip" data-from="Chennai Beach" data-to="Tiruvanmiyur" type="button">Beach → Tiruvanmiyur</button>
            <button class="chip" data-from="Adyar" data-to="T. Nagar" type="button">Adyar → T. Nagar</button>
          </div>
        </div>
        <div id="ttStatus" class="note" style="margin-bottom:8px;">Type a bus/train number, line name, IR station code (TBM, MSB, VLCY), or plan an Origin → Destination journey above.</div>
        <div id="ttResults"></div>
      </div>
      <div id="tab-wards" class="scroll">
        <div class="chips" id="wardChips">
          <button class="chip active" data-chip="all" type="button">All 200 Wards</button>
          <button class="chip" data-chip="underserved" type="button">Underserved (&lt;60% Residents)</button>
          <button class="chip" data-chip="big_gap" type="button">Long-Wait Gap (≥15%)</button>
          <button class="chip" data-chip="top" type="button">Best Covered (≥90%)</button>
        </div>
        <div class="toolbar">
          <input id="wardSearch" type="search" placeholder="Search ward #, zone #, or neighbourhood…" />
          <select id="zoneFilter" aria-label="Filter by Zone">
            <option value="">All 15 Zones</option>
            <option value="I">Zone I · Thiruvottiyur</option>
            <option value="II">Zone II · Manali</option>
            <option value="III">Zone III · Madhavaram</option>
            <option value="IV">Zone IV · Tondiarpet</option>
            <option value="V">Zone V · Royapuram</option>
            <option value="VI">Zone VI · Thiru-Vi-Ka Nagar</option>
            <option value="VII">Zone VII · Ambattur</option>
            <option value="VIII">Zone VIII · Anna Nagar</option>
            <option value="IX">Zone IX · Teynampet</option>
            <option value="X">Zone X · Kodambakkam</option>
            <option value="XI">Zone XI · Valasaravakkam</option>
            <option value="XII">Zone XII · Alandur</option>
            <option value="XIII">Zone XIII · Adyar</option>
            <option value="XIV">Zone XIV · Perungudi</option>
            <option value="XV">Zone XV · Sholinganallur</option>
          </select>
          <button id="exportCsvBtn" class="btn" type="button">Download CSV</button>
        </div>
        <table>
          <thead>
            <tr>
              <th class="sortable" data-sort="ward_no" title="GCC Ward Number (1–200)">Ward <span class="sort-ind">▲</span></th>
              <th>Zone</th>
              <th class="sortable" data-sort="area_km2" title="Ward land area in square kilometres">km² <span class="sort-ind"></span></th>
              <th class="sortable" data-sort="any_service_area_pct" title="% of ward land within walking distance of any active stop">Any <span class="sort-ind"></span></th>
              <th class="sortable" data-sort="frequent_service_area_pct" title="% of ward land near frequent transit (≥4 departures/hour)">Frequent <span class="sort-ind"></span></th>
              <th class="sortable" data-sort="gap_pct" title="Any minus Frequent: areas with stops but infrequent service">Gap <span class="sort-ind"></span></th>
              <th class="sortable" data-sort="frequent_service_pop_pct" title="% of modelled 2025 residents near frequent transit (≥4/hr)">Residents <span class="sort-ind"></span></th>
              <th title="Open a printable Ward Transit Brief">Report</th>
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
        <h4 style="margin:16px 0 6px;">OSM Street-Network vs. Straight-Line Barrier Audit (ODbL-1.0)</h4>
        <div id="osmAuditSummary" class="note" style="margin-bottom:8px;"></div>
        <table>
          <thead><tr><th>Corridor Preset</th><th>Walk Ring</th><th>Stops</th><th>Straight-Line km²</th><th>Street-Network km²</th><th>Barrier Penalty</th></tr></thead>
          <tbody id="osmAuditBody"></tbody>
        </table>
        <h4 style="margin:16px 0 6px;">Congestion (GTFS-RT Observed Speed &amp; Headway Delay)</h4>
        <div id="congestionSummary" class="note" style="margin-bottom:8px;">Loading observed feed status…</div>
        <table>
          <thead><tr><th>Route</th><th>Obs</th><th>Med Speed</th><th>Med Delay</th><th>P90 Delay</th><th>Obs Headway</th><th>Level</th></tr></thead>
          <tbody id="congestionBody"></tbody>
        </table>
        <h4 style="margin:16px 0 6px;">RWA Field Notes</h4>
        <form id="rwaNoteForm" class="note-form">
          <div class="note-form-row">
            <input id="noteWardInput" name="ward_no" type="number" min="1" max="200" required placeholder="Ward # (1–200)" style="width:120px;" />
            <input id="noteStopInput" name="stop_id" type="text" placeholder="Stop ID (optional)" style="width:150px;" />
            <select id="noteCategorySel" name="category" aria-label="Note Category">
              <option value="missing_shelter">Missing Shelter</option>
              <option value="unsafe_crossing">Unsafe Crossing</option>
              <option value="waterlogging">Waterlogging</option>
              <option value="lighting">Lighting</option>
              <option value="feeder_gap">Feeder Gap</option>
              <option value="other">Other</option>
            </select>
            <input id="noteReporterInput" name="reporter" type="text" placeholder="Reporter (default: RWA)" style="width:160px;" />
          </div>
          <div class="note-form-row">
            <input id="noteTextInput" name="note_text" type="text" required placeholder="Field observation (e.g., broken shelter, flooded bay)…" style="flex:1; min-width:200px;" />
            <button id="noteSubmitBtn" class="btn" type="submit">Add RWA Field Note</button>
          </div>
          <div id="noteFormStatus" class="note" style="margin-top:0;"></div>
        </form>
        <table>
          <thead><tr><th>Ward</th><th>Stop</th><th>Category</th><th>Note</th><th>Reporter</th><th>Action</th></tr></thead>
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
const OP_COLORS = { MTC: "#2563eb", CMRL_P1: "#9333ea", SRR: "#059669", MRTS: "#d97706" };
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
  showWardInspector();
  if (typeof refresh3dTwinData === "function") refresh3dTwinData();
  if (document.getElementById("tab-compare").style.display === "block") {
    loadCompare();
  }
}

let activeWardChip = "all";

function pctBadge(val) {
  if (val == null) return '<span class="note">—</span>';
  const cls = val >= 80 ? "pct-high" : val >= 50 ? "pct-mid" : "pct-low";
  return `<span class="pct-pill ${cls}">${val}%</span>`;
}

function renderKPIs(win, rad, calMode) {
  const row = (overviewData.city_summary || []).find(
    r => r.window_id === win && String(r.radius_m) === String(rad) && r.calendar_mode === calMode
  );
  if (!row) return;
  const walkLabel = String(rad) === "400" ? "5-min walk" : String(rad) === "800" ? "10-min walk" : "20-min walk";
  const popTxt = row.population_frequent_pct != null ? `${row.population_frequent_pct}%` : "N/A";
  document.getElementById("kpis").innerHTML = `
    <div class="kpi"><div class="label">Residents near Frequent Transit</div><div class="val" style="color:var(--good);">${popTxt}</div><div class="sub">Within ${walkLabel} of ≥4 trips/hr</div></div>
    <div class="kpi"><div class="label">City Area · Frequent (≥4/hr)</div><div class="val">${row.admin_area_frequent_pct}%</div><div class="sub">Land within ${rad} m of frequent stops</div></div>
    <div class="kpi"><div class="label">City Area · Any Transit</div><div class="val">${row.admin_area_any_pct}%</div><div class="sub">At least 1 trip in this window</div></div>
    <div class="kpi"><div class="label">Active / Frequent Stops</div><div class="val">${row.active_stops_count.toLocaleString()} / ${row.frequent_stops_count.toLocaleString()}</div><div class="sub">Serving riders in this window</div></div>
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
  if (activeWardChip === "underserved") {
    rows = rows.filter(f => {
      const v = f.properties.frequent_service_pop_pct != null ? f.properties.frequent_service_pop_pct : f.properties.frequent_service_area_pct;
      return v < 60;
    });
  } else if (activeWardChip === "big_gap") {
    rows = rows.filter(f => wardGapPct(f.properties) >= 15);
  } else if (activeWardChip === "top") {
    rows = rows.filter(f => {
      const v = f.properties.frequent_service_pop_pct != null ? f.properties.frequent_service_pop_pct : f.properties.frequent_service_area_pct;
      return v >= 90;
    });
  }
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
    const gapHtml = gap >= 15 ? `<span class="pct-pill pct-gap">${gap}%</span>` : `${gap}%`;
    return `<tr class="ward-row${selCls}" data-ward-no="${p.ward_no}">
      <td><strong>#${p.ward_no}</strong></td>
      <td>${escHtml(p.zone_no)} · ${escHtml(p.zone_name)}</td>
      <td>${Number(p.area_km2).toFixed(2)}</td>
      <td>${p.any_service_area_pct}%</td>
      <td>${pctBadge(p.frequent_service_area_pct)}</td>
      <td>${gapHtml}</td>
      <td>${pctBadge(p.frequent_service_pop_pct)}</td>
      <td><a class="brief-link brief-btn" href="/api/brief?ward=${p.ward_no}" target="_blank" rel="noopener">Print</a></td>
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
    showWardInspector();
  }
}

let ttHighlightMarker = null;
let journeyRouteLayer = null;
let lastTimetableRoutes = [];
let lastPlannedJourneys = [];
let transitRequestId = 0;

function zoomToStopLatLon(lat, lon, label) {
  initMap();
  if (!map) return;
  if (ttHighlightMarker) map.removeLayer(ttHighlightMarker);
  map.setView([lat, lon], 16);
  ttHighlightMarker = L.circleMarker([lat, lon], {
    radius: 9,
    color: "#facc15",
    fillColor: "#0284c7",
    fillOpacity: 0.95,
    weight: 3
  }).bindPopup(`<strong>${escHtml(label)}</strong>`).addTo(map).openPopup();
}

function renderBadgesHtml(badges, irCode) {
  let out = "";
  if (irCode) {
    out += `<span class="pill" style="background:#1e3a8a; color:#93c5fd; border:1px solid #3b82f6;">IR: ${escHtml(irCode)}</span>`;
  }
  (badges || []).forEach(b => {
    const bg = b.type === "airport" ? "rgba(245,158,11,0.2)" : b.type === "metro" ? "rgba(147,51,234,0.22)" : b.type === "rail_hub" ? "rgba(56,189,248,0.18)" : "rgba(16,185,129,0.18)";
    const fg = b.type === "airport" ? "#fbbf24" : b.type === "metro" ? "#d8b4fe" : b.type === "rail_hub" ? "#7dd3fc" : "#6ee7b7";
    out += `<span class="pill" style="background:${bg}; color:${fg};">${escHtml(b.label)}</span>`;
  });
  return out;
}

function setJourneyEndpoint(which, val) {
  const el = document.getElementById(which === "from" ? "jpFromInput" : "jpToInput");
  if (el) {
    selectTransitView("journey");
    el.value = val;
    el.focus();
  }
  const fVal = (document.getElementById("jpFromInput").value || "").trim();
  const tVal = (document.getElementById("jpToInput").value || "").trim();
  if (fVal && tVal && fVal.toLowerCase() !== tVal.toLowerCase()) {
    runJourneyPlanner();
  }
}

function plotRouteSequenceOnMap(routeIdx) {
  initMap();
  if (!map) return;
  const r = lastTimetableRoutes[routeIdx];
  if (!r || !Array.isArray(r.ordered_stops) || !r.ordered_stops.length) return;
  if (journeyRouteLayer) {
    map.removeLayer(journeyRouteLayer);
    journeyRouteLayer = null;
  }
  journeyRouteLayer = L.layerGroup();
  const color = OP_COLORS[r.operator_id] || "#38bdf8";
  const latlngs = r.ordered_stops.map(s => [s.stop_lat, s.stop_lon]);
  L.polyline(latlngs, {
    color,
    weight: 4.5,
    opacity: 0.92
  }).bindTooltip(`<strong>${escHtml(r.route_short_name)}</strong> · ${escHtml(r.route_long_name)}`).addTo(journeyRouteLayer);
  r.ordered_stops.forEach((s, i) => {
    const isEnd = i === 0 || i === r.ordered_stops.length - 1;
    const hasXfer = (s.interchange_badges || []).length > 0;
    const codeTxt = s.ir_station_code ? ` [${s.ir_station_code}]` : "";
    const adjTxt = `${s.prev_stop_name ? "← " + escHtml(s.prev_stop_name) : "Terminus"} | ${s.next_stop_name ? escHtml(s.next_stop_name) + " →" : "Terminus"}`;
    L.circleMarker([s.stop_lat, s.stop_lon], {
      radius: isEnd ? 8 : hasXfer ? 6.5 : 5,
      color: isEnd ? "#facc15" : hasXfer ? "#38bdf8" : "#ffffff",
      fillColor: color,
      fillOpacity: 0.96,
      weight: isEnd || hasXfer ? 2.4 : 1.5
    })
      .bindPopup(`<strong>#${s.seq_no} ${escHtml(s.stop_name)}${escHtml(codeTxt)}</strong> (+${s.offset_minutes}m)<br/><span class="note">${adjTxt}</span>`)
      .bindTooltip(`#${s.seq_no} ${escHtml(s.stop_name)}${escHtml(codeTxt)}`)
      .addTo(journeyRouteLayer);
  });
  journeyRouteLayer.addTo(map);
  if (latlngs.length > 1) {
    map.fitBounds(L.latLngBounds(latlngs), { padding: [26, 26] });
  }
}

function plotJourneyOnMap(journeyIdx) {
  initMap();
  if (!map) return;
  const j = lastPlannedJourneys[journeyIdx];
  if (!j || !Array.isArray(j.legs) || !j.legs.length) return;
  if (journeyRouteLayer) {
    map.removeLayer(journeyRouteLayer);
    journeyRouteLayer = null;
  }
  journeyRouteLayer = L.layerGroup();
  const allCoords = [];
  j.legs.forEach((leg, legIdx) => {
    const color = OP_COLORS[leg.operator_id] || (legIdx === 0 ? "#38bdf8" : "#a855f7");
    const coords = (leg.stops || []).map(s => [s.stop_lat, s.stop_lon]);
    coords.forEach(c => allCoords.push(c));
    if (coords.length > 1) {
      L.polyline(coords, {
        color,
        weight: 5,
        opacity: 0.94,
        dashArray: legIdx > 0 ? "8, 5" : null
      })
        .bindTooltip(`Leg ${legIdx + 1}: ${escHtml(leg.operator_id)} ${escHtml(leg.route_short_name)} (~${leg.travel_minutes} min)`)
        .addTo(journeyRouteLayer);
    }
    (leg.stops || []).forEach((s, si) => {
      const isOrigin = legIdx === 0 && si === 0;
      const isDest = legIdx === j.legs.length - 1 && si === leg.stops.length - 1;
      const isXfer = !isOrigin && !isDest && (si === 0 || si === leg.stops.length - 1);
      const codeTxt = s.ir_station_code ? ` [${s.ir_station_code}]` : "";
      L.circleMarker([s.stop_lat, s.stop_lon], {
        radius: isOrigin || isDest ? 8.5 : isXfer ? 7.5 : 5,
        color: isOrigin ? "#22c55e" : isDest ? "#f43f5e" : isXfer ? "#facc15" : "#ffffff",
        fillColor: isOrigin ? "#16a34a" : isDest ? "#e11d48" : isXfer ? "#eab308" : color,
        fillOpacity: 0.96,
        weight: 2.2
      })
        .bindPopup(`<strong>${escHtml(s.stop_name)}${escHtml(codeTxt)}</strong><br/>${escHtml(leg.operator_id)} · ${escHtml(leg.route_short_name)}`)
        .bindTooltip(`${escHtml(s.stop_name)}${escHtml(codeTxt)}`)
        .addTo(journeyRouteLayer);
    });
  });
  journeyRouteLayer.addTo(map);
  if (allCoords.length > 1) {
    map.fitBounds(L.latLngBounds(allCoords), { padding: [28, 28] });
  }
}

async function runJourneyPlanner() {
  const requestId = ++transitRequestId;
  const fromQ = (document.getElementById("jpFromInput").value || "").trim();
  const toQ = (document.getElementById("jpToInput").value || "").trim();
  const day = document.getElementById("ttDaySel").value;
  const statusEl = document.getElementById("ttStatus");
  const resEl = document.getElementById("ttResults");
  if (!fromQ || !toQ) {
    statusEl.textContent = "Enter both a From origin and a To destination stop, area, or IR station code (e.g. Tambaram → Guindy).";
    return;
  }
  statusEl.textContent = `Planning journey from "${fromQ}" to "${toQ}" (${day}, IST clock)…`;
  const data = await (
    await fetch(`/api/journey-plan?from=${encodeURIComponent(fromQ)}&to=${encodeURIComponent(toQ)}&day_type=${encodeURIComponent(day)}`)
  ).json();
  if(requestId !== transitRequestId) return;
  const journeys = data.journeys || [];
  lastPlannedJourneys = journeys;
  if (!journeys.length) {
    statusEl.textContent = `No direct or 1-transfer scheduled journey found between "${fromQ}" and "${toQ}". Try major station names or IR codes (e.g. Tambaram, Guindy, Velachery, Central).`;
    resEl.innerHTML = "";
    return;
  }
  statusEl.innerHTML = `<strong>⇄ Found ${journeys.length} journey option(s) for "${escHtml(fromQ)}" → "${escHtml(toQ)}"</strong> · Chennai Clock: <strong>${escHtml(data.current_ist_time || "IST")}</strong> <span class="badge">Scheduled Timetable (IST) · Not Live GPS</span>`;
  resEl.innerHTML = journeys.map((j, idx) => {
    const xferBadge = j.transfers === 0
      ? '<span class="pct-pill pct-high">Direct (0 Transfers)</span>'
      : `<span class="pct-pill pct-mid">1 Transfer @ ${escHtml(j.transfer_hub ? j.transfer_hub.hub_name : "Hub")}</span>`;
    const legsHtml = (j.legs || []).map((leg, lIdx) => {
      const color = OP_COLORS[leg.operator_id] || "#38bdf8";
      const fCode = leg.from_ir_code ? ` [${leg.from_ir_code}]` : "";
      const tCode = leg.to_ir_code ? ` [${leg.to_ir_code}]` : "";
      const nextChips = (leg.next_departures && leg.next_departures.length)
        ? `<div style="margin-top:4px;"><span class="pct-pill pct-high" style="margin-right:4px;">Next (IST):</span> <span class="mono" style="color:#34d399;">${leg.next_departures.join(" · ")}</span> · <span class="note">Est. Arrival: <strong>${escHtml(leg.estimated_arrival_hhmm || "—")}</strong></span></div>`
        : "";
      const chainHtml = (leg.stops || []).map((s, si) => {
        const c = s.ir_station_code ? ` <span class="mono" style="color:#93c5fd;">[${escHtml(s.ir_station_code)}]</span>` : "";
        return `<span class="chip" style="padding:2px 7px; font-size:10.5px;" onclick="zoomToStopLatLon(${s.stop_lat}, ${s.stop_lon}, '${escHtml(s.stop_name)}')">${si + 1}. ${escHtml(s.stop_name)}${c}</span>`;
      }).join(' <span style="color:var(--muted);">→</span> ');
      const xferDivider = (lIdx === 0 && j.transfer_hub)
        ? `<div style="margin:6px 0; padding:5px 9px; border-radius:6px; background:rgba(251,191,36,0.12); border:1px dashed rgba(251,191,36,0.45); font-size:11px; color:#fde68a;">⇄ <strong>Multimodal Transfer @ ${escHtml(j.transfer_hub.hub_name)}</strong> (${escHtml(j.transfer_hub.arrive_stop_name)} → ${escHtml(j.transfer_hub.depart_stop_name)}, ~${j.transfer_hub.transfer_minutes} min walk)</div>`
        : "";
      return `
        <div style="margin-top:6px; padding-top:6px; border-top:1px solid #1e2947;">
          <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px;">
            <div><span class="pill" style="background:${color}; color:#fff;">${escHtml(leg.operator_id)} · ${escHtml(leg.route_short_name)}</span> <strong>${escHtml(leg.from_stop_name)}${escHtml(fCode)} → ${escHtml(leg.to_stop_name)}${escHtml(tCode)}</strong></div>
            <span class="note">${leg.stops_count} stops · ~${leg.travel_minutes} min</span>
          </div>
          ${nextChips}
          <div style="margin-top:6px; display:flex; flex-wrap:wrap; align-items:center; gap:4px;">${chainHtml}</div>
        </div>
        ${xferDivider}
      `;
    }).join("");
    return `<div class="compare-card" style="margin-bottom:10px;">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px;">
        <div>${xferBadge} <strong>~${j.total_travel_minutes} min total</strong> <span class="note">(${j.total_stops} stops · Dep ${escHtml(j.next_departure_ist || "—")} → Arr ${escHtml(j.estimated_arrival_ist || "—")} IST)</span></div>
        <button type="button" class="brief-btn" onclick="plotJourneyOnMap(${idx})">🗺️ Show Journey on Map</button>
      </div>
      ${legsHtml}
    </div>`;
  }).join("");
  plotJourneyOnMap(0);
}

async function runTimetableSearch() {
  const requestId = ++transitRequestId;
  const q = (document.getElementById("ttQuery").value || "").trim();
  const day = document.getElementById("ttDaySel").value;
  const statusEl = document.getElementById("ttStatus");
  const resEl = document.getElementById("ttResults");
  if (!q) {
    statusEl.textContent = "Enter a bus/train number, line name, IR station code (TBM, VLCY), or neighbourhood to search.";
    resEl.innerHTML = "";
    return;
  }
  statusEl.textContent = `Searching "${q}" (${day})…`;
  const data = await (await fetch(`/api/timetable?q=${encodeURIComponent(q)}&day_type=${encodeURIComponent(day)}`)).json();
  if(requestId !== transitRequestId) return;
  const routes = data.routes || [];
  const stops = data.stops || [];
  lastTimetableRoutes = routes;
  if (!routes.length && !stops.length) {
    statusEl.textContent = `No routes or stops found matching "${q}" on ${day}.`;
    resEl.innerHTML = "";
    return;
  }
  statusEl.textContent = `Found ${routes.length} matching route(s) and ${stops.length} stop(s) for "${q}" (${day}). Scheduled static timetable (scheduled ≠ observed).`;
  let html = "";
  if (routes.length) {
    html += `<h4 style="margin:6px 0;">Matching Bus / Train Lines &amp; Routes (${routes.length})</h4>`;
    html += routes.map((r, rIdx) => {
      const color = OP_COLORS[r.operator_id] || "#38bdf8";
      const hwTxt = r.avg_headway_min != null ? `Every ~${r.avg_headway_min} min` : `${r.daily_departures} trips/day`;
      const seqStops = r.ordered_stops || [];
      const seqHtml = renderStopTimeline(seqStops, rIdx, color);
      const stopsHtml = (r.sample_stops || []).map(s => {
        const nextRow = (s.next_departures && s.next_departures.length)
          ? `<div style="margin-top:4px;"><span class="pct-pill pct-high" style="margin-right:4px;">Next (IST):</span> <span class="mono" style="color:#34d399;">${s.next_departures.join(" · ")}</span></div>`
          : "";
        return `
        <div style="margin-top:6px; padding-top:6px; border-top:1px solid #1e2947;">
          <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:4px;">
            <span><strong>${escHtml(s.stop_name)}</strong> ${renderBadgesHtml(s.interchange_badges, s.ir_station_code)} <span class="note">(${s.first_departure}–${s.last_departure}, ${s.dep_count} departures)</span></span>
            <button type="button" class="brief-btn" onclick="zoomToStopLatLon(${s.stop_lat}, ${s.stop_lon}, '${escHtml(s.stop_name)}')">Map</button>
          </div>
          ${nextRow}
          <div class="mono" style="margin-top:4px; color:#cbd5e1; line-height:1.6;">${(s.times || []).join(" · ")}</div>
        </div>
      `;}).join("");
      return `<div class="compare-card" style="margin-bottom:10px;">
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px;">
          <div><span class="pill" style="background:${color}; color:#fff;">${escHtml(r.operator_id)} · ${escHtml(r.route_short_name)}</span> <strong>${escHtml(r.route_long_name)}</strong></div>
          <span class="pct-pill pct-high">${hwTxt} · ${r.first_departure}–${r.last_departure}</span>
        </div>
        ${seqHtml}
        ${stopsHtml}
      </div>`;
    }).join("");
  }
  if (stops.length) {
    html += `<h4 style="margin:12px 0 6px;">Stations, Stops &amp; Area Timetables (${stops.length})</h4>`;
    html += stops.map(st => {
      const badgesHtml = renderBadgesHtml(st.interchange_badges, st.ir_station_code);
      const adjHtml = (st.adjacent_stops && st.adjacent_stops.length)
        ? `<div style="margin:6px 0; display:flex; flex-direction:column; gap:4px;">` + st.adjacent_stops.map(a => `
            <div style="display:flex; justify-content:space-between; align-items:center; background:#0b1020; border:1px solid #1e2947; border-radius:6px; padding:4px 8px; font-size:11px;">
              <span style="color:var(--muted);">← ${a.prev_stop_name ? `<a href="#" class="brief-link" onclick="document.getElementById('ttQuery').value='${escHtml(a.prev_stop_name)}'; runTimetableSearch(); return false;">${escHtml(a.prev_stop_name)}</a>` : "<em>Terminus</em>"}</span>
              <span class="pill" style="margin:0;">${escHtml(a.route_short_name)}</span>
              <span style="color:var(--muted);">${a.next_stop_name ? `<a href="#" class="brief-link" onclick="document.getElementById('ttQuery').value='${escHtml(a.next_stop_name)}'; runTimetableSearch(); return false;">${escHtml(a.next_stop_name)}</a>` : "<em>Terminus</em>"} →</span>
            </div>
          `).join("") + `</div>`
        : "";
      const rRows = (st.routes || []).map(r => {
        const color = OP_COLORS[r.operator_id] || "#38bdf8";
        const hw = r.avg_headway_min != null ? `~${r.avg_headway_min}m` : `${r.dep_count}/day`;
        const nextHtml = (r.next_departures && r.next_departures.length)
          ? `<div class="mono" style="color:#34d399; font-weight:600; margin-bottom:2px;">Next: ${r.next_departures.slice(0, 4).join(" · ")}</div>`
          : "";
        return `<tr>
          <td><span style="color:${color}">●</span> <strong>${escHtml(r.route_short_name)}</strong><br/><span class="note">${escHtml(r.route_long_name)}</span></td>
          <td style="white-space:nowrap;">${r.first_departure}–${r.last_departure}<br/><span class="note">${hw} (${r.dep_count} trips)</span></td>
          <td class="mono" style="line-height:1.5;">${nextHtml}${(r.times || []).slice(0, 18).join(" · ")}</td>
        </tr>`;
      }).join("");
      return `<div class="compare-card" style="margin-bottom:10px;">
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:6px;">
          <div><strong>📍 ${escHtml(st.stop_name)} <span class="note">(${escHtml(st.stop_id)})</span></strong> ${badgesHtml}</div>
          <div style="display:flex; gap:5px;">
            <button type="button" class="brief-btn" onclick="setJourneyEndpoint('from', '${escHtml(st.stop_name)}')">Journey from here</button>
            <button type="button" class="brief-btn" onclick="setJourneyEndpoint('to', '${escHtml(st.stop_name)}')">Journey to here</button>
            <button type="button" class="brief-btn" onclick="zoomToStopLatLon(${st.stop_lat}, ${st.stop_lon}, '${escHtml(st.stop_name)}')">Zoom on Map</button>
          </div>
        </div>
        ${adjHtml}
        <table>
          <thead><tr><th>Route</th><th>Hours / Freq</th><th>Sample Departures (HH:MM)</th></tr></thead>
          <tbody>${rRows}</tbody>
        </table>
      </div>`;
    }).join("");
  }
  resEl.innerHTML = html;
  if (routes.length && routes[0].ordered_stops && routes[0].ordered_stops.length > 1) {
    plotRouteSequenceOnMap(0);
  }
}

let departingNowLayer = null;

async function runDepartingNowBoard() {
  const requestId = ++transitRequestId;
  const q = (document.getElementById("ttQuery").value || "").trim();
  const statusEl = document.getElementById("ttStatus");
  const resEl = document.getElementById("ttResults");
  statusEl.textContent = "Loading live IST scheduled departure board…";
  const data = await (await fetch(`/api/departing-now?q=${encodeURIComponent(q)}&horizon_min=30`)).json();
  if(requestId !== transitRequestId) return;
  const deps = data.departures || [];
  statusEl.innerHTML = `<strong>⏱ Chennai Clock: ${escHtml(data.current_ist_time || "IST")} (${escHtml(data.day_type)})</strong> · ${deps.length} route-stop departures scheduled in the next ${data.horizon_minutes} min. <span class="badge">Scheduled Timetable (IST) · Not Live GPS</span>`;
  if (!deps.length) {
    resEl.innerHTML = '<div class="note">No scheduled departures found in the next 30 minutes for this filter.</div>';
    return;
  }
  const rows = deps.map(d => {
    const color = OP_COLORS[d.operator_id] || "#38bdf8";
    const waitTxt = d.wait_minutes === 0 ? "departing now" : `in ${d.wait_minutes} min`;
    return `<tr>
      <td><span style="color:${color}">●</span> <strong>${escHtml(d.route_short_name)}</strong><br/><span class="note">${escHtml(d.route_long_name)}</span></td>
      <td><strong>${escHtml(d.stop_name)}</strong></td>
      <td><span class="pct-pill pct-high">${d.next_departure_time} (${waitTxt})</span></td>
      <td class="mono">${(d.upcoming_in_window || []).join(" · ")}</td>
      <td><button type="button" class="brief-btn" onclick="zoomToStopLatLon(${d.stop_lat}, ${d.stop_lon}, '${escHtml(d.stop_name)}')">Map</button></td>
    </tr>`;
  }).join("");
  resEl.innerHTML = `<table><thead><tr><th>Route</th><th>Stop</th><th>Next Departure (IST)</th><th>Next 30m Window</th><th>Map</th></tr></thead><tbody>${rows}</tbody></table>`;
}

async function updateDepartingNowLayer() {
  initMap();
  if (!map) return;
  if (departingNowLayer) {
    map.removeLayer(departingNowLayer);
    departingNowLayer = null;
  }
  const toggle = document.getElementById("departingNowToggle");
  if (!toggle || !toggle.checked) return;
  const q = (document.getElementById("ttQuery") && document.getElementById("ttQuery").value) || "";
  const data = await (await fetch(`/api/departing-now?q=${encodeURIComponent(q)}&horizon_min=15`)).json();
  const deps = data.departures || [];
  if (!deps.length) return;
  departingNowLayer = L.layerGroup();
  deps.forEach(d => {
    const color = OP_COLORS[d.operator_id] || "#10b981";
    L.circleMarker([d.stop_lat, d.stop_lon], {
      radius: 7,
      color: "#facc15",
      fillColor: color,
      fillOpacity: 0.92,
      weight: 2.2
    })
      .bindTooltip(`<strong>⏱ ${escHtml(d.route_short_name)} @ ${escHtml(d.stop_name)}</strong><br/>Scheduled IST: ${d.next_departure_time} (in ${d.wait_minutes}m) · Not Live GPS`)
      .addTo(departingNowLayer);
  });
  departingNowLayer.addTo(map);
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
      <span class="note">Area: ${Number(wa.area_km2).toFixed(2)} km²</span> ·
      <a class="brief-link" href="/api/brief?ward=${wa.ward_no}" target="_blank" rel="noopener">Brief</a> ·
      <a href="#" class="brief-link" onclick="zoomToWard(${wa.ward_no}); return false;">Zoom</a>
    </div>
    <div class="compare-card">
      <strong>Ward #${wb.ward_no}</strong> · ${escHtml(wb.zone_no)} (${escHtml(wb.zone_name)})<br/>
      <span class="note">Area: ${Number(wb.area_km2).toFixed(2)} km²</span> ·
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
  const [feeder, impact, osmAudit, notes] = await Promise.all([
    fetch("/api/feeder-audit").then(r => r.json()).catch(() => []),
    fetch("/api/phase2-impact").then(r => r.json()).catch(() => ({})),
    fetch("/api/osm-walkshed-audit").then(r => r.json()).catch(() => []),
    fetch("/api/notes").then(r => r.json()).catch(() => [])
  ]);
  renderFeederAudit(Array.isArray(feeder) ? feeder : []);
  renderPhase2Impact(impact && typeof impact === "object" ? impact : {});
  renderOsmAudit(Array.isArray(osmAudit) ? osmAudit : []);
  renderNotes(Array.isArray(notes) ? notes : []);
}

function renderOsmAudit(rows) {
  const sumEl = document.getElementById("osmAuditSummary");
  const tbody = document.getElementById("osmAuditBody");
  if (!sumEl || !tbody) return;
  if (!rows.length) {
    sumEl.innerHTML = '<em>OSM corridor walkshed audit not attached in this snapshot.</em> Run: <code class="mono">.venv/bin/python lab/osm_corridor_audit.py --streets-geojson &lt;PATH&gt;</code>';
    tbody.innerHTML = '<tr><td colspan="6" class="note">No OSM street-network walkshed audit rows in this snapshot.</td></tr>';
    return;
  }
  const attr = rows[0].attribution || "© OpenStreetMap contributors (ODbL-1.0)";
  const avgPenalty = (
    rows.reduce((acc, r) => acc + Number(r.barrier_penalty_pct || 0), 0) / rows.length
  ).toFixed(1);
  sumEl.innerHTML = `<strong>${rows.length} corridor-ring audits</strong> · Mean barrier penalty: <strong>-${avgPenalty}%</strong> catchment vs. Euclidean circles · <span>${escHtml(attr)}</span>`;
  tbody.innerHTML = rows.map(r => {
    const label = r.label || r.preset_id || "—";
    const ring = r.radius_m != null ? `${r.radius_m} m` : "—";
    const stops = r.snapped_stops_count ?? r.stops_snapped ?? "—";
    const eucKm2 = r.euclidean_area_km2 != null
      ? Number(r.euclidean_area_km2).toFixed(2)
      : (r.euclidean_area_m2 != null ? (Number(r.euclidean_area_m2) / 1e6).toFixed(2) : "—");
    const netKm2 = r.network_area_km2 != null
      ? Number(r.network_area_km2).toFixed(2)
      : (r.network_area_m2 != null ? (Number(r.network_area_m2) / 1e6).toFixed(2) : "—");
    const pen = r.barrier_penalty_pct != null ? `-${Number(r.barrier_penalty_pct).toFixed(1)}%` : "—";
    return `<tr>
      <td><strong>${escHtml(label)}</strong></td>
      <td>${escHtml(ring)}</td>
      <td>${escHtml(stops)}</td>
      <td>${escHtml(eucKm2)}</td>
      <td>${escHtml(netKm2)}</td>
      <td><span class="pct-pill pct-gap">${escHtml(pen)}</span></td>
    </tr>`;
  }).join("");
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

async function refreshNotes() {
  const notes = await fetch("/api/notes").then(r => r.json()).catch(() => []);
  renderNotes(Array.isArray(notes) ? notes : []);
}

function renderNotes(rows) {
  const tbody = document.getElementById("notesBody");
  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="note">No RWA field notes recorded in this snapshot.</td></tr>';
    return;
  }
  tbody.innerHTML = rows.slice(0, 50).map(n => `<tr data-note-id="${escHtml(n.note_id)}">
    <td>#${escHtml(n.ward_no)}</td>
    <td class="mono">${escHtml(n.stop_id || "—")}</td>
    <td><span class="pill">${escHtml(n.category)}</span></td>
    <td>${escHtml(n.note_text)}</td>
    <td>${escHtml(n.reporter || "RWA")}</td>
    <td><button type="button" class="btn note-del-btn" data-note-id="${escHtml(n.note_id)}">Delete</button></td>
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
let cartoLayer = null;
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
  if (cartoLayer) { map.removeLayer(cartoLayer); cartoLayer = null; }
  if (mode.startsWith("carto-")) {
    cartoLayer = makeCartoLayer(mode);
    if (cartoLayer) cartoLayer.addTo(map); else streetLayer.addTo(map);
  }
  else if (mode === "street") streetLayer.addTo(map);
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

let suburbanExtData = null;
let suburbanExtLayer = null;

async function updateSuburbanExtLayer() {
  initMap();
  if (!map) return;
  if (suburbanExtLayer) {
    map.removeLayer(suburbanExtLayer);
    suburbanExtLayer = null;
  }
  const toggle = document.getElementById("suburbanExtToggle");
  const banner = document.getElementById("phase2Disclosure");
  if (!toggle || !toggle.checked) {
    if (!document.getElementById("phase2Toggle").checked && banner) banner.style.display = "none";
    return;
  }
  if (!suburbanExtData) {
    suburbanExtData = await (await fetch("/api/suburban-extensions")).json();
  }
  const disclosure = suburbanExtData.disclosure || "PLANNED / UNDER CONSTRUCTION — excluded from operating transit metrics.";
  if (banner) {
    banner.textContent = disclosure;
    banner.style.display = "block";
  }
  suburbanExtLayer = L.layerGroup();
  (suburbanExtData.corridors || []).forEach(c => {
    if (Array.isArray(c.polyline_latlon) && c.polyline_latlon.length > 1) {
      L.polyline(c.polyline_latlon, {
        color: "#f59e0b",
        weight: 4,
        opacity: 0.92,
        dashArray: "8, 6"
      })
        .bindTooltip(`<strong>${escHtml(c.name)}</strong> (${c.length_km} km)<br/><em>PLANNED / UNDER CONSTRUCTION</em><br/>${escHtml(c.status_note || "")}`)
        .addTo(suburbanExtLayer);
    }
  });
  (suburbanExtData.stations || []).forEach(st => {
    const codeTxt = st.ir_station_code ? ` [${st.ir_station_code}]` : "";
    const xfers = Array.isArray(st.interchanges) && st.interchanges.length ? `Interchanges: ${st.interchanges.join(", ")}<br/>` : "";
    const tip = `<strong>${escHtml(st.station_name)}${escHtml(codeTxt)}</strong> (${escHtml(st.corridor_id)})<br/>${xfers}<em>PLANNED / UNDER CONSTRUCTION</em><br/>${escHtml(disclosure)}`;
    L.circleMarker([st.lat, st.lon], {
      radius: 7,
      color: "#f59e0b",
      fillColor: "#0b1020",
      fillOpacity: 0.92,
      weight: 2.5,
      dashArray: "3, 2"
    })
      .bindTooltip(tip)
      .bindPopup(tip)
      .addTo(suburbanExtLayer);
  });
  suburbanExtLayer.addTo(map);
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

let cmaGridLayer = null;

async function updateCmaGridLayer() {
  initMap();
  if (!map) return;
  if (cmaGridLayer) {
    map.removeLayer(cmaGridLayer);
    cmaGridLayer = null;
  }
  const toggle = document.getElementById("cmaGridToggle");
  if (!toggle || !toggle.checked) return;
  const win = document.getElementById("windowSel").value;
  const rad = document.getElementById("radiusSel").value;
  const gridFc = await (await fetch(`/api/outer-cma-grid?window_id=${encodeURIComponent(win)}&radius_m=${encodeURIComponent(rad)}`)).json();
  if (!gridFc || !Array.isArray(gridFc.features) || !gridFc.features.length) return;
  const baseMode = document.getElementById("basemapSel").value;
  const darkOrSat = baseMode === "satellite" || baseMode === "none" || baseMode === "carto-dark";
  cmaGridLayer = L.geoJSON(gridFc, {
    style: f => {
      const p = f.properties;
      const pct = p.frequent_service_pop_pct != null ? p.frequent_service_pop_pct : (p.frequent_service_area_pct || 0);
      return {
        color: darkOrSat ? "#cbd5e1" : "#334155",
        weight: 0.6,
        opacity: 0.55,
        fillColor: wardCoverageColor(pct),
        fillOpacity: darkOrSat ? 0.36 : 0.28
      };
    },
    onEachFeature: (f, layer) => {
      const p = f.properties;
      const popCnt = p.population_modelled != null ? Math.round(p.population_modelled).toLocaleString() : "N/A";
      const popPct = p.frequent_service_pop_pct != null ? `${p.frequent_service_pop_pct}%` : "N/A";
      const html = `<strong>${p.unit_id}</strong> (${p.subregion})<br/>Area: ${p.area_km2} km² · Modelled Residents: ${popCnt}<br/>Any: ${p.any_service_area_pct}% · Frequent: ${p.frequent_service_area_pct}% · Residents Covered: ${popPct}`;
      layer.bindPopup(html);
      layer.on("mouseover", () => {
        document.getElementById("hoverInfo").innerHTML = html;
      });
    }
  }).addTo(map);
}

let feederLoopsLayer = null;

async function updateFeederLoopsLayer() {
  initMap();
  if (!map) return;
  if (feederLoopsLayer) {
    map.removeLayer(feederLoopsLayer);
    feederLoopsLayer = null;
  }
  const toggle = document.getElementById("feederLoopsToggle");
  if (!toggle || !toggle.checked) return;
  const fc = await (await fetch("/api/proposed-feeders")).json();
  if (!fc || !Array.isArray(fc.features) || !fc.features.length) return;
  feederLoopsLayer = L.geoJSON(fc, {
    style: {
      color: "#22d3ee",
      weight: 3.4,
      opacity: 0.95,
      dashArray: "7, 5"
    },
    onEachFeature: (f, layer) => {
      const p = f.properties;
      const html = `<strong>Proposed Feeder Loop @ ${p.hub_stop_name}</strong> (${p.hub_operator_id})<br/><em>SCENARIO: OR-Tools VRP (Not Operating)</em><br/>Length: ${p.estimated_road_length_km} km · Cycle: ~${p.estimated_cycle_minutes} min · Stops: ${p.stops_visited}<br/>Modelled Residents Served: ~${Math.round(p.demand_served_modelled).toLocaleString()}`;
      layer.bindPopup(html);
      layer.bindTooltip(`Proposed Loop: ${p.hub_stop_name} (~${Math.round(p.demand_served_modelled).toLocaleString()} residents)`);
    }
  }).addTo(map);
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

function wardCoverageColor(pct) {
  if (pct >= 90) return "#10b981";
  if (pct >= 75) return "#06b6d4";
  if (pct >= 55) return "#f59e0b";
  if (pct >= 35) return "#f97316";
  return "#e11d48";
}

function drawMap() {
  initMap();
  if (!map) return;
  if (wardsLayer) map.removeLayer(wardsLayer);
  if (stopsLayer) map.removeLayer(stopsLayer);

  const baseMode = document.getElementById("basemapSel").value;
  const darkOrSat = baseMode === "satellite" || baseMode === "none" || baseMode === "carto-dark";
  wardLayersByNo = {};
  wardsLayer = L.geoJSON(wardsData, {
    style: f => {
      const p = f.properties;
      const metricPct = p.frequent_service_pop_pct != null ? p.frequent_service_pop_pct : (p.frequent_service_area_pct || 0);
      return {
        color: darkOrSat ? "#f8fafc" : "#1e293b",
        weight: darkOrSat ? 1.1 : 1.0,
        opacity: darkOrSat ? 0.75 : 0.65,
        fillColor: wardCoverageColor(metricPct),
        fillOpacity: darkOrSat ? 0.44 : 0.36
      };
    },
    onEachFeature: (f, layer) => {
      const p = f.properties;
      wardLayersByNo[p.ward_no] = layer;
      const popTxt = p.frequent_service_pop_pct != null ? `${p.frequent_service_pop_pct}%` : "N/A";
      const summaryHtml = `<strong>Ward #${p.ward_no}</strong> (${p.zone_no} · ${p.zone_name})<br/>Area: ${Number(p.area_km2).toFixed(2)} km² · Any: ${p.any_service_area_pct}% · Frequent: ${p.frequent_service_area_pct}% · Residents: ${popTxt}`;
      const popupHtml = `${summaryHtml}<br/><a class="brief-link" href="/api/brief?ward=${p.ward_no}" target="_blank" rel="noopener">Print Ward Brief</a>`;
      layer.on("click", () => zoomToWard(p.ward_no));
      layer.on("mouseover", () => {
        document.getElementById("hoverInfo").innerHTML = summaryHtml;
        layer.setStyle({ weight: 2.5, color: "#facc15", fillOpacity: 0.62 });
      });
      layer.on("mouseout", () => {
        wardsLayer.resetStyle(layer);
      });
    }
  }).addTo(map);

  const renderer = L.canvas({ padding: 0.5 });
  stopsLayer = L.layerGroup();
  const activeStops = (stopsData || []).filter(s => s.departures > 0);
  // Draw MTC buses first so rail/metro stations sit crisply on top
  activeStops.sort((a, b) => (a.operator_id === "MTC" ? 0 : 1) - (b.operator_id === "MTC" ? 0 : 1));
  activeStops.forEach(s => {
    const isBus = s.operator_id === "MTC";
    const isMetro = s.operator_id === "CMRL_P1";
    const fill = OP_COLORS[s.operator_id] || "#64748b";
    L.circleMarker([s.stop_lat, s.stop_lon], {
      renderer,
      radius: isBus ? 3.2 : isMetro ? 6.5 : 5.5,
      color: "#ffffff",
      fillColor: fill,
      fillOpacity: isBus ? 0.88 : 0.96,
      weight: isBus ? 0.9 : 1.9
    })
      .bindTooltip(`<strong>${s.stop_name}</strong><br/>${s.operator_id} · ${s.departures} scheduled departures`)
      .addTo(stopsLayer);
  });
  if (document.getElementById("stopsToggle").checked) stopsLayer.addTo(map);

  if (document.getElementById("cmaToggle").checked) updateCmaLayer();
  if (document.getElementById("cmaGridToggle") && document.getElementById("cmaGridToggle").checked) updateCmaGridLayer();
  if (document.getElementById("phase2Toggle").checked) updatePhase2Layer();
  if (document.getElementById("suburbanExtToggle") && document.getElementById("suburbanExtToggle").checked) updateSuburbanExtLayer();
  if (document.getElementById("feederLoopsToggle") && document.getElementById("feederLoopsToggle").checked) updateFeederLoopsLayer();
  if (document.getElementById("departingNowToggle") && document.getElementById("departingNowToggle").checked) updateDepartingNowLayer();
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
if (document.getElementById("cmaGridToggle")) document.getElementById("cmaGridToggle").onchange = updateCmaGridLayer;
document.getElementById("phase2Toggle").onchange = updatePhase2Layer;
if (document.getElementById("suburbanExtToggle")) document.getElementById("suburbanExtToggle").onchange = updateSuburbanExtLayer;
if (document.getElementById("feederLoopsToggle")) document.getElementById("feederLoopsToggle").onchange = updateFeederLoopsLayer;
if (document.getElementById("departingNowToggle")) document.getElementById("departingNowToggle").onchange = updateDepartingNowLayer;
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
document.getElementById("rwaNoteForm").onsubmit = async e => {
  e.preventDefault();
  const statusEl = document.getElementById("noteFormStatus");
  const wardVal = Number(document.getElementById("noteWardInput").value);
  const payload = {
    ward_no: wardVal,
    stop_id: document.getElementById("noteStopInput").value.trim(),
    category: document.getElementById("noteCategorySel").value,
    note_text: document.getElementById("noteTextInput").value.trim(),
    reporter: document.getElementById("noteReporterInput").value.trim() || "RWA"
  };
  statusEl.textContent = "Saving note…";
  try {
    const resp = await fetch("/api/notes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await resp.json();
    if (!resp.ok) {
      statusEl.textContent = data.error || "Failed to save note.";
      return;
    }
    document.getElementById("noteTextInput").value = "";
    document.getElementById("noteStopInput").value = "";
    statusEl.textContent = `Saved note ${data.note_id} for Ward #${data.ward_no}.`;
    await refreshNotes();
  } catch (err) {
    statusEl.textContent = "Network error saving note.";
  }
};
document.getElementById("notesBody").onclick = async e => {
  const btn = e.target.closest("button.note-del-btn[data-note-id]");
  if (!btn) return;
  const noteId = btn.dataset.noteId;
  if (!noteId) return;
  const statusEl = document.getElementById("noteFormStatus");
  try {
    const resp = await fetch(`/api/notes?note_id=${encodeURIComponent(noteId)}`, { method: "DELETE" });
    if (resp.ok) {
      statusEl.textContent = `Deleted note ${noteId}.`;
      await refreshNotes();
    } else {
      const data = await resp.json().catch(() => ({}));
      statusEl.textContent = data.error || "Failed to delete note.";
    }
  } catch (err) {
    statusEl.textContent = "Network error deleting note.";
  }
};
document.getElementById("guideBtn").onclick = () => {
  const box = document.getElementById("guideBox");
  box.style.display = box.style.display === "block" ? "none" : "block";
};
document.querySelectorAll("#wardChips .chip").forEach(btn => {
  btn.onclick = () => {
    document.querySelectorAll("#wardChips .chip").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    activeWardChip = btn.dataset.chip || "all";
    renderWardsTable();
  };
});
document.getElementById("ttSearchBtn").onclick = runTimetableSearch;
if (document.getElementById("ttNowBtn")) document.getElementById("ttNowBtn").onclick = runDepartingNowBoard;
document.getElementById("ttDaySel").onchange = runTimetableSearch;
setInterval(() => {
  if (document.getElementById("congestionToggle") && document.getElementById("congestionToggle").checked) {
    loadCongestion();
  }
  if (document.getElementById("departingNowToggle") && document.getElementById("departingNowToggle").checked) {
    updateDepartingNowLayer();
  }
}, 15000);
document.getElementById("ttQuery").addEventListener("keydown", e => {
  if (e.key === "Enter") runTimetableSearch();
});
document.querySelectorAll("#ttExampleChips .chip").forEach(btn => {
  btn.onclick = () => {
    document.getElementById("ttQuery").value = btn.dataset.tt || "";
    runTimetableSearch();
  };
});
if (document.getElementById("jpPlanBtn")) document.getElementById("jpPlanBtn").onclick = runJourneyPlanner;
if (document.getElementById("jpSwapBtn")) {
  document.getElementById("jpSwapBtn").onclick = () => {
    const fEl = document.getElementById("jpFromInput");
    const tEl = document.getElementById("jpToInput");
    const tmp = fEl.value;
    fEl.value = tEl.value;
    tEl.value = tmp;
    if (fEl.value.trim() && tEl.value.trim()) runJourneyPlanner();
  };
}
["jpFromInput", "jpToInput"].forEach(id => {
  const el = document.getElementById(id);
  if (el) el.addEventListener("keydown", e => { if (e.key === "Enter") runJourneyPlanner(); });
});
document.querySelectorAll("#jpExampleChips .chip").forEach(btn => {
  btn.onclick = () => {
    document.getElementById("jpFromInput").value = btn.dataset.from || "";
    document.getElementById("jpToInput").value = btn.dataset.to || "";
    runJourneyPlanner();
  };
});
/*UI_ENHANCEMENTS*/
loadAll();
loadCongestion();
</script>
</body>
</html>
"""

_studio3d_css_path = ROOT / "ui/studio3d.css"
_studio3d_css = _studio3d_css_path.read_text(encoding="utf-8") if _studio3d_css_path.is_file() else ""
HTML_PAGE = HTML_PAGE.replace("</style>", (ROOT / "ui/shared.css").read_text(encoding="utf-8") + (ROOT / "ui/lab.css").read_text(encoding="utf-8") + _studio3d_css + "</style>", 1)
_bus_cal_path = ROOT / "ui/bus_calibration.js"
_bus_cal_js = (_bus_cal_path.read_text(encoding="utf-8") + "\n") if _bus_cal_path.is_file() else ""
HTML_PAGE = HTML_PAGE.replace("/*UI_ENHANCEMENTS*/", _bus_cal_js + (ROOT / "ui/shared.js").read_text(encoding="utf-8") + (ROOT / "ui/lab.js").read_text(encoding="utf-8"))
HTML_PAGE = HTML_PAGE.replace("/*BASEMAP_CONFIG*/", "const CARTO_KEY = " + json.dumps(os.environ.get("ASTER_CARTO_BASEMAP_KEY", "")).replace("<", "\\u003c") + ";")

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
    suburban_ext_path: Path | None = None,
):
    presets = json.loads(presets_path.read_text(encoding="utf-8")).get("presets", [])
    cma_file = cma_path if cma_path is not None else ROOT / "data" / "raw" / "boundaries" / "CMA.geojson"
    phase2_file = (
        cmrl_phase2_path
        if cmrl_phase2_path is not None
        else ROOT / "data" / "qualified" / "cmrl_phase2_planned.json"
    )
    suburban_ext_file = (
        suburban_ext_path
        if suburban_ext_path is not None
        else ROOT / "cities" / "chennai" / "suburban_extensions_planned.json"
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
            self.send_header("Cache-Control", "no-cache")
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

        def _send_asset(self, file_path: Path, content_type: str) -> None:
            if not file_path.is_file():
                self._send_json({"error": f"Asset not found: {file_path.name}"}, status=404)
                return
            body = file_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)

            if parsed.path == "/":
                self._send_html(HTML_PAGE, status=HTTPStatus.OK)
                return

            if parsed.path == "/assets/map3d.js":
                self._send_asset(ROOT / "ui" / "map3d.js", "application/javascript; charset=utf-8")
                return

            if parsed.path == "/assets/hub3d.js":
                self._send_asset(ROOT / "ui" / "hub3d.js", "application/javascript; charset=utf-8")
                return

            if parsed.path == "/assets/studio3d.css":
                self._send_asset(ROOT / "ui" / "studio3d.css", "text/css; charset=utf-8")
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

            if parsed.path == "/api/suburban-extensions":
                if suburban_ext_file.exists():
                    self._send_json(json.loads(suburban_ext_file.read_text(encoding="utf-8")))
                else:
                    self._send_json({"corridors": [], "stations": [], "disclosure": ""})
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

                if parsed.path == "/api/osm-walkshed-audit":
                    if "osm_walkshed_audit" not in get_tables():
                        self._send_json([])
                        return
                    self._send_json(
                        fetch_dicts(
                            "SELECT * FROM osm_walkshed_audit ORDER BY preset_id, radius_m"
                        )
                    )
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

                if parsed.path == "/api/outer-cma-grid":
                    win = qs.get("window_id", ["weekday_am"])[0]
                    try:
                        rad = int(qs.get("radius_m", ["800"])[0])
                    except ValueError:
                        self._send_json({"error": "radius_m must be an integer"}, status=400)
                        return
                    tables = get_tables()
                    if "outer_cma_grid_cells" not in tables or "screening_outer_cma_grid" not in tables:
                        self._send_json({"type": "FeatureCollection", "features": []})
                        return
                    cur = con.execute(
                        """
                        SELECT c.unit_id, c.subregion, c.area_km2, c.geometry_json,
                               m.any_service_area_pct, m.frequent_service_area_pct,
                               m.population_modelled, m.any_service_pop_pct, m.frequent_service_pop_pct
                        FROM outer_cma_grid_cells c
                        JOIN screening_outer_cma_grid m ON c.unit_id = m.unit_id
                        WHERE m.window_id = ? AND m.radius_m = ?
                        ORDER BY c.unit_id
                        """,
                        [win, rad],
                    )
                    features = [
                        {
                            "type": "Feature",
                            "properties": {
                                "unit_id": r[0],
                                "subregion": r[1],
                                "area_km2": r[2],
                                "any_service_area_pct": r[4],
                                "frequent_service_area_pct": r[5],
                                "population_modelled": r[6],
                                "any_service_pop_pct": r[7],
                                "frequent_service_pop_pct": r[8],
                            },
                            "geometry": json.loads(r[3]),
                        }
                        for r in cur.fetchall()
                    ]
                    self._send_json({"type": "FeatureCollection", "features": features})
                    return

                if parsed.path == "/api/departing-now":
                    from lab.timetable_search import get_departing_now_board

                    q = qs.get("q", [""])[0]
                    try:
                        h_min = int(qs.get("horizon_min", ["30"])[0])
                    except ValueError:
                        h_min = 30
                    self._send_json(get_departing_now_board(db_path, query=q, horizon_minutes=h_min))
                    return

                if parsed.path == "/api/timetable":
                    from lab.timetable_search import search_timetables

                    q = qs.get("q", [""])[0]
                    day_t = qs.get("day_type", ["weekday"])[0]
                    self._send_json(search_timetables(db_path, q, day_type=day_t))
                    return

                if parsed.path == "/api/journey-plan":
                    from lab.timetable_search import plan_journey

                    from_q = qs.get("from", [""])[0]
                    to_q = qs.get("to", [""])[0]
                    day_t = qs.get("day_type", ["weekday"])[0]
                    self._send_json(plan_journey(db_path, from_q, to_q, day_type=day_t))
                    return

                if parsed.path == "/api/proposed-feeders":
                    if "proposed_feeder_loops" not in get_tables():
                        self._send_json({"type": "FeatureCollection", "features": []})
                        return
                    cur = con.execute(
                        """
                        SELECT scenario, hub_stop_id, hub_stop_name, hub_operator_id,
                               feeder_grade_before, stops_visited, estimated_road_length_km,
                               estimated_cycle_minutes, demand_served_modelled, geometry_json
                        FROM proposed_feeder_loops
                        ORDER BY demand_served_modelled DESC
                        """
                    )
                    features = [
                        {
                            "type": "Feature",
                            "properties": {
                                "scenario": r[0],
                                "hub_stop_id": r[1],
                                "hub_stop_name": r[2],
                                "hub_operator_id": r[3],
                                "feeder_grade_before": r[4],
                                "stops_visited": r[5],
                                "estimated_road_length_km": r[6],
                                "estimated_cycle_minutes": r[7],
                                "demand_served_modelled": r[8],
                            },
                            "geometry": json.loads(r[9]),
                        }
                        for r in cur.fetchall()
                    ]
                    self._send_json({"type": "FeatureCollection", "features": features})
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
                            fetch_dicts(
                                "SELECT * FROM rwa_field_notes WHERE ward_no = ? ORDER BY created_at_utc DESC, note_id ASC",
                                [wno],
                            )
                        )
                        return
                    self._send_json(
                        fetch_dicts(
                            "SELECT * FROM rwa_field_notes ORDER BY created_at_utc DESC, note_id ASC"
                        )
                    )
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

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != "/api/notes":
                self._send_json({"error": "Not found"}, status=404)
                return

            length_raw = self.headers.get("Content-Length") or self.headers.get("content-length") or "0"
            try:
                content_length = int(length_raw)
            except ValueError:
                self._send_json({"error": "Invalid Content-Length header"}, status=400)
                return
            if content_length <= 0:
                self._send_json({"error": "Request body must be non-empty JSON"}, status=400)
                return

            raw_body = self.rfile.read(content_length)
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json({"error": "Invalid JSON body"}, status=400)
                return

            if not isinstance(payload, dict):
                self._send_json({"error": "JSON body must be an object"}, status=400)
                return

            ward_raw = payload.get("ward_no")
            if isinstance(ward_raw, (bool, float)) or ward_raw is None:
                self._send_json({"error": "ward_no must be an integer >= 1"}, status=400)
                return
            try:
                ward_no = int(ward_raw)
            except (TypeError, ValueError):
                self._send_json({"error": "ward_no must be an integer >= 1"}, status=400)
                return

            try:
                record = add_note(
                    db_path=db_path,
                    ward_no=ward_no,
                    category=payload.get("category", ""),
                    note_text=payload.get("note_text", ""),
                    stop_id=payload.get("stop_id", ""),
                    reporter=payload.get("reporter", "RWA"),
                )
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=400)
                return

            self._send_json(record, status=HTTPStatus.CREATED)

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            if parsed.path != "/api/notes":
                self._send_json({"error": "Not found"}, status=404)
                return

            note_id = qs.get("note_id", [""])[0].strip()
            if not note_id:
                self._send_json({"error": "note_id query parameter is required"}, status=400)
                return

            deleted = delete_note(db_path=db_path, note_id=note_id)
            if not deleted:
                self._send_json({"note_id": note_id, "deleted": False, "error": "Note not found"}, status=404)
                return

            self._send_json({"note_id": note_id, "deleted": True}, status=HTTPStatus.OK)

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
