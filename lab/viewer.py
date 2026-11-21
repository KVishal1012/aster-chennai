"""Lightweight local ASTER Lab DuckDB viewer for Chennai.

Serves a self-contained offline-capable HTML/Canvas explorer backed by the
local DuckDB snapshot at ``data/lab/aster_chennai_lab.duckdb``.
"""

from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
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
    select { background:var(--panel); color:var(--text); border:1px solid var(--border); border-radius:6px; padding:6px 10px; font-size:13px; }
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
    .tabs { display:flex; gap:8px; margin-bottom:10px; }
    .tab { background:#0f162b; border:1px solid var(--border); color:var(--muted); padding:6px 12px; border-radius:6px; cursor:pointer; font-size:12px; }
    .tab.active { color:var(--text); border-color:var(--accent); }
    .scroll { overflow:auto; flex:1; }
    table { width:100%; border-collapse:collapse; font-size:12px; }
    th, td { text-align:left; padding:7px 8px; border-bottom:1px solid #1e2947; }
    th { position:sticky; top:0; background:var(--panel); color:var(--muted); font-weight:600; }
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
        <button class="tab" data-tab="operators">Operators</button>
        <button class="tab" data-tab="receipts">Receipts &amp; Exclusions</button>
      </div>
      <div id="tab-wards" class="scroll">
        <table>
          <thead><tr><th>Ward</th><th>Zone</th><th>Area km²</th><th>Any %</th><th>Freq %</th><th>Pop %</th><th>Brief</th></tr></thead>
          <tbody id="wardsBody"></tbody>
        </table>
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
let overviewData = null;
let wardsData = null;
let stopsData = null;
let operatorsData = [];
let cmaData = null;
let phase2Data = null;

document.querySelectorAll(".tab").forEach(btn => {
  btn.onclick = () => {
    document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById("tab-wards").style.display = btn.dataset.tab === "wards" ? "block" : "none";
    document.getElementById("tab-operators").style.display = btn.dataset.tab === "operators" ? "block" : "none";
    document.getElementById("tab-receipts").style.display = btn.dataset.tab === "receipts" ? "block" : "none";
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
  renderKPIs(win, rad, calMode);
  renderWardsTable();
  renderOperatorsTable();
  renderOuterCmaComparison(win, rad, calMode);
  drawMap();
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

function renderWardsTable() {
  const rows = [...(wardsData.features || [])].sort((a,b) => a.properties.ward_no - b.properties.ward_no);
  document.getElementById("wardsBody").innerHTML = rows.map(f => {
    const p = f.properties;
    return `<tr>
      <td><strong>#${p.ward_no}</strong></td>
      <td>${p.zone_no} · ${p.zone_name}</td>
      <td>${p.area_km2}</td>
      <td>${p.any_service_area_pct}%</td>
      <td>${p.frequent_service_area_pct}%</td>
      <td>${p.frequent_service_pop_pct != null ? p.frequent_service_pop_pct + "%" : "—"}</td>
      <td><a class="brief-link" href="/api/brief?ward=${p.ward_no}" target="_blank" rel="noopener">Brief</a></td>
    </tr>`;
  }).join("");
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

function drawMap() {
  initMap();
  if (!map) return;
  if (wardsLayer) map.removeLayer(wardsLayer);
  if (stopsLayer) map.removeLayer(stopsLayer);

  const satMode = document.getElementById("basemapSel").value === "satellite";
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
loadAll();
</script>
</body>
</html>
"""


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
            body = json.dumps(payload).encode("utf-8")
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
                if parsed.path == "/api/overview":
                    def fetch_dicts(sql: str) -> list[dict]:
                        cur = con.execute(sql)
                        cols = [d[0] for d in cur.description]
                        return [dict(zip(cols, row)) for row in cur.fetchall()]

                    tables = {
                        t[0]
                        for t in con.execute(
                            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
                        ).fetchall()
                    }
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
                    tables = {
                        t[0]
                        for t in con.execute(
                            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
                        ).fetchall()
                    }
                    if "screening_operator_summary" not in tables:
                        self._send_json([])
                        return
                    cur = con.execute(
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
                    cols = [d[0] for d in cur.description]
                    self._send_json([dict(zip(cols, row)) for row in cur.fetchall()])
                    return

                if parsed.path == "/api/wards":
                    win = qs.get("window_id", ["weekday_am"])[0]
                    rad = int(qs.get("radius_m", ["800"])[0])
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
