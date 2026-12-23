"""Build the zero-backend ASTER Public static explorer distribution.

Reads ONLY qualified public sources (``chennai_unified_gtfs`` and
``gcc_wards_200``) plus ``cities/chennai/city.config.json``,
``cities/chennai/presets.json``, and ``cities/chennai/sources.json``.
Computes spatial screening in ``EPSG:32644`` without population or planned
corridor layers, emits static assets and ``data-public/`` JSON bundles into
``dist-public/``, and runs ``core.boundary_check.check_public_build`` fail-closed.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.ops import transform as shapely_transform
from shapely.prepared import prep

from public.collect_reliability_archive import empty_archive
from public.pwa_assets import render_aster_icon_png, render_og_preview_png, render_service_worker_js
from public.transfer_graph import build_transfer_graph
from public.transit_catalog import build_transit_catalog, compact_transit_catalog
from core.boundary_check import check_public_build
from core.contracts import CityConfig, load_city_config, sha256_file
from core.gtfs_screening import compute_stop_window_departures, run_spatial_screening

ALLOWED_PUBLIC_SOURCE_KEYS = ("chennai_unified_gtfs", "gcc_wards_200")
OPTIONAL_PUBLIC_SOURCE_KEYS = (
    "cmrl_official_headways",
    "worldpop_india_100m",
    "cmrl_phase2_planned",
    "osm_chennai_metro_boundaries",
)


def _verify_public_sources(sources_path: Path) -> dict[str, dict[str, Any]]:
    """Ensure only qualified public-edition sources are admitted."""
    raw = json.loads(sources_path.read_text(encoding="utf-8"))
    by_key = {s["source_key"]: s for s in raw.get("sources", [])}
    verified: dict[str, dict[str, Any]] = {}
    for key in ALLOWED_PUBLIC_SOURCE_KEYS:
        entry = by_key.get(key)
        if not entry:
            raise ValueError(f"Required public source missing from sources.json: {key}")
        if entry.get("status") != "qualified":
            raise ValueError(
                f"Public source {key} is not qualified (status={entry.get('status')})"
            )
        if entry.get("edition_target") != "public":
            raise ValueError(
                f"Public source {key} has non-public edition_target={entry.get('edition_target')}"
            )
        verified[key] = entry
    for key in OPTIONAL_PUBLIC_SOURCE_KEYS:
        entry = by_key.get(key)
        if (
            entry
            and entry.get("status") == "qualified"
            and entry.get("edition_target") == "public"
        ):
            verified[key] = entry
    return verified


def _match_localities_to_wards(
    cfg: CityConfig,
    localities_raw: dict[str, Any] | None,
    wards_fc: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    """Match each locality's center_wgs84 to its containing or nearest GCC ward."""
    transformer = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )
    ward_shapes: list[dict[str, Any]] = []
    for feat in wards_fc.get("features", []):
        props = feat["properties"]
        uid = props["source_record_id"]
        ward_no = int(props.get("ward_no", props.get("Ward_No")))
        zone_no = str(props.get("zone_no", props.get("Zone_No", "")))
        zone_name = str(props.get("zone_name", props.get("Zone_Name", "")))
        geom_m = shapely_transform(transformer.transform, shape(feat["geometry"]))
        ward_shapes.append(
            {
                "unit_id": uid,
                "ward_no": ward_no,
                "zone_no": zone_no,
                "zone_name": zone_name,
                "geom_m": geom_m,
            }
        )

    enriched_localities: list[dict[str, Any]] = []
    by_unit_id: dict[str, list[dict[str, Any]]] = {}

    for loc in (localities_raw or {}).get("localities", []):
        lon = float(loc["center_wgs84"][0])
        lat = float(loc["center_wgs84"][1])
        if loc.get("local_body_id") or (loc.get("jurisdiction_id") and loc["jurisdiction_id"] != "in-tn-gcc"):
            enriched_outer: dict[str, Any] = {
                "locality_id": str(loc["locality_id"]),
                "name": str(loc["name"]),
                "name_local": str(loc["name_local"]),
                "kind": str(loc["kind"]),
                "center_wgs84": [lon, lat],
                "ward_no": None,
                "zone_no": "",
                "zone_name": str(loc.get("local_body_name") or loc.get("local_body_id") or ""),
                "unit_id": "",
                "jurisdiction_id": str(loc.get("jurisdiction_id") or "in-tn-metro-outer"),
                "local_body_id": str(loc.get("local_body_id") or ""),
            }
            enriched_localities.append(enriched_outer)
            continue

        xm, ym = transformer.transform(lon, lat)
        pt_m = Point(xm, ym)

        matched_ward: dict[str, Any] | None = None
        for w in ward_shapes:
            if w["geom_m"].covers(pt_m):
                matched_ward = w
                break
        if matched_ward is None and ward_shapes:
            matched_ward = min(
                ward_shapes,
                key=lambda w: (w["geom_m"].distance(pt_m), w["ward_no"]),
            )

        enriched: dict[str, Any] = {
            "locality_id": str(loc["locality_id"]),
            "name": str(loc["name"]),
            "name_local": str(loc["name_local"]),
            "kind": str(loc["kind"]),
            "center_wgs84": [lon, lat],
            "ward_no": matched_ward["ward_no"] if matched_ward else None,
            "zone_no": matched_ward["zone_no"] if matched_ward else "",
            "zone_name": matched_ward["zone_name"] if matched_ward else "",
            "unit_id": matched_ward["unit_id"] if matched_ward else "",
        }
        enriched_localities.append(enriched)
        if matched_ward is not None:
            by_unit_id.setdefault(matched_ward["unit_id"], []).append(enriched)

    payload = {
        "schema_version": (localities_raw or {}).get(
            "schema_version", "aster-localities/v1"
        ),
        "city_id": cfg.city_id,
        "localities": enriched_localities,
    }
    return payload, by_unit_id


def _polygon_centroid_wgs84(geometry: dict[str, Any]) -> list[float]:
    """Compute a lightweight bounding-box centroid in EPSG:4326 for map focus."""
    gtype = geometry.get("type")
    coords = geometry.get("coordinates", [])
    pts: list[list[float]] = []
    if gtype == "Polygon" and coords:
        pts = coords[0]
    elif gtype == "MultiPolygon" and coords and coords[0]:
        pts = coords[0][0]
    if not pts:
        return [80.2707, 13.0827]
    xs = [float(p[0]) for p in pts]
    ys = [float(p[1]) for p in pts]
    return [round((min(xs) + max(xs)) / 2.0, 5), round((min(ys) + max(ys)) / 2.0, 5)]


def _extract_key_stops_by_ward(
    wards_fc: dict[str, Any],
    stops: list[dict[str, Any]],
    stop_window_metrics: dict[str, Any],
    max_per_ward: int = 3,
) -> dict[str, list[str]]:
    """Assign up to `max_per_ward` representative GTFS stop names inside each ward polygon."""
    ward_entries: list[tuple[str, Any]] = []
    for feat in wards_fc.get("features", []):
        props = feat.get("properties") or {}
        uid = props.get("source_record_id")
        geom = feat.get("geometry")
        if uid and geom:
            ward_entries.append((str(uid), prep(shape(geom))))

    rail_ops = {"CMRL_P1", "SRR", "MRTS"}
    per_ward: dict[str, dict[str, tuple[int, int, str]]] = {}

    def _clean_key(name: str) -> str:
        s = re.sub(r"\s*\([^)]*\)\s*$", "", name.strip())
        return re.sub(r"\s+", " ", s).strip().lower()

    for stop in stops:
        lat = stop.get("stop_lat", stop.get("lat"))
        lon = stop.get("stop_lon", stop.get("lon"))
        raw_name = str(stop.get("stop_name", stop.get("name", "")) or "").strip()
        if lat is None or lon is None or not raw_name:
            continue
        pt = Point(float(lon), float(lat))
        matched_uid: str | None = None
        for uid, pgeom in ward_entries:
            if pgeom.contains(pt):
                matched_uid = uid
                break
        if matched_uid is None:
            continue
        op = str(stop.get("operator_id", stop.get("operator", "")) or "")
        is_rail = 1 if op in rail_ops else 0
        sid = str(stop.get("stop_id", stop.get("id", "")) or "")
        dep_am = int(
            (stop_window_metrics.get(sid) or {}).get("weekday_am", {}).get("departures", 0) or 0
        )
        key = _clean_key(raw_name)
        if not key or len(key) < 3 or re.fullmatch(r"[a-z]\d{1,2}|\d+", key):
            continue
        display_name = re.sub(r"\s+", " ", raw_name).strip()
        cand = (is_rail, dep_am, display_name)
        ward_map = per_ward.setdefault(matched_uid, {})
        prev = ward_map.get(key)
        if prev is None or (cand[0], cand[1]) > (prev[0], prev[1]):
            ward_map[key] = cand

    out: dict[str, list[str]] = {}
    for uid, ward_map in per_ward.items():
        ranked = sorted(ward_map.values(), key=lambda x: (-x[0], -x[1], x[2]))
        out[uid] = [item[2] for item in ranked[:max_per_ward]]
    return out


def _render_index_html(display_name: str, display_name_local: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
  <meta name="description" content="Arugil (அருகில்) — Explore walk-access scores, live MTC bus positions, traffic bottlenecks, and multi-modal trip planning across Chennai Metro Region (200 GCC wards + 12 outer municipalities). Powered by ASTER." />
  <meta name="theme-color" content="#0f172a" />
  <meta property="og:title" content="Arugil (அருகில்) · {display_name} ({display_name_local}) Transit Nearby" />
  <meta property="og:description" content="Chennai Metro Region (200 GCC wards + 12 outer municipalities) walk-access audit, live road-calibrated MTC buses, and multi-modal trip explorer. Powered by ASTER." />
  <meta property="og:type" content="website" />
  <meta property="og:image" content="__OG_IMAGE_URL__" />
  <meta property="og:image:width" content="1200" />
  <meta property="og:image:height" content="630" />
  <meta property="og:image:alt" content="Arugil (அருகில்) Chennai Metro Region — Transit Walk-Access Map &amp; Live MTC Bus Explorer" />
  <meta name="twitter:card" content="summary_large_image" />
  <meta name="twitter:image" content="__OG_IMAGE_URL__" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
  <link rel="manifest" href="./assets/manifest.webmanifest" />
  <link rel="icon" type="image/svg+xml" href="./assets/icon.svg" />
  <link rel="apple-touch-icon" sizes="180x180" href="./assets/apple-touch-icon.png" />
  <meta name="aster-hub3d-src" content="./assets/hub3d.js" />
  <title>Arugil (அருகில்) · {display_name} ({display_name_local})</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Noto+Sans+Tamil:wght@500;600;700&family=Plus+Jakarta+Sans:wght@500;600;700;800&display=swap" />
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" integrity="sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=" crossorigin="" onerror="this.onerror=null;this.href='https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css';" />
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" integrity="sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=" crossorigin="" onerror="var s=document.createElement('script');s.src='https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js';s.integrity='sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=';s.crossOrigin='';document.head.appendChild(s);"></script>
  <script>
    window.va = window.va || function () {{ (window.vaq = window.vaq || []).push(arguments); }};
    if (!['localhost', '127.0.0.1'].includes(location.hostname) && !location.hostname.endsWith('.github.io')) {{
      var vaScript = document.createElement('script');
      vaScript.defer = true;
      vaScript.src = '/_vercel/insights/script.js';
      document.head.appendChild(vaScript);
    }}
  </script>
  <style>
    :root {{
      --bg: #0f172a;
      --panel: #1e293b;
      --border: #334155;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --cov-critical: #e11d48;
      --cov-low: #f97316;
      --cov-moderate: #f59e0b;
      --cov-good: #06b6d4;
      --cov-high: #10b981;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.45;
    }}
    header {{
      padding: 14px 16px;
      border-bottom: 1px solid var(--border);
      background: #0b1220;
    }}
    header h1 {{
      margin: 0;
      font-size: 1.1rem;
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: baseline;
    }}
    .badge {{
      font-size: 0.72rem;
      padding: 2px 8px;
      border-radius: 999px;
      background: #0ea5e922;
      color: var(--accent);
      border: 1px solid #0ea5e955;
    }}
    .disclosure {{
      margin: 12px 16px 0;
      padding: 10px 12px;
      border-radius: 8px;
      background: #f59e0b18;
      border: 1px solid #f59e0b55;
      font-size: 0.85rem;
      color: #fde68a;
    }}
    .layout {{
      display: grid;
      grid-template-columns: 1fr;
      gap: 12px;
      padding: 12px 16px 24px;
    }}
    @media (min-width: 900px) {{
      .layout {{
        grid-template-columns: 360px 1fr;
        align-items: start;
      }}
    }}
    .card {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px;
    }}
    .controls {{
      display: grid;
      gap: 10px;
    }}
    label {{
      display: block;
      font-size: 0.78rem;
      color: var(--muted);
      margin-bottom: 4px;
    }}
    input, select {{
      width: 100%;
      padding: 8px 10px;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: var(--bg);
      color: var(--text);
      font-size: 0.92rem;
    }}
    .preset-list, .ward-list {{
      display: grid;
      gap: 6px;
      max-height: 220px;
      overflow-y: auto;
      margin-top: 8px;
    }}
    .item-btn {{
      text-align: left;
      width: 100%;
      padding: 8px 10px;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: #0f172a99;
      color: var(--text);
      cursor: pointer;
      font-size: 0.85rem;
    }}
    .item-btn:hover, .item-btn.active {{
      border-color: var(--accent);
      background: #0ea5e922;
    }}
    .item-sub {{
      display: block;
      font-size: 0.76rem;
      color: var(--muted);
    }}
    .item-locs {{
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
      margin: 4px 0 2px;
    }}
    .loc-tag {{
      font-size: 0.72rem;
      padding: 1px 6px;
      border-radius: 999px;
      background: #0ea5e922;
      color: var(--accent);
      border: 1px solid #0ea5e955;
    }}
    .summary-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
      gap: 8px;
      margin-bottom: 12px;
    }}
    .stat {{
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 8px 10px;
    }}
    .stat-val {{
      font-size: 1.15rem;
      font-weight: 700;
      color: var(--accent);
    }}
    .stat-lbl {{
      font-size: 0.75rem;
      color: var(--muted);
    }}
    #map-wrap {{
      width: 100%;
      height: 520px;
      min-height: 420px;
      background: #090e1a;
      border: 1px solid var(--border);
      border-radius: 8px;
      overflow: hidden;
      position: relative;
    }}
    svg#ward-map, #leaflet-map {{
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      display: block;
    }}
    #map3dContainer, #hub3dContainer {{
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      background: #090e1a;
      overflow: hidden;
    }}
    .view-mode-switcher {{
      margin-bottom: 0;
      box-shadow: var(--shadow);
    }}
    #leaflet-map {{
      background: #090e1a;
    }}
    .brief-btn {{
      display: inline-block;
      padding: 4px 10px;
      border-radius: 6px;
      border: 1px solid var(--accent);
      background: #0ea5e922;
      color: var(--accent);
      font-size: 0.78rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .brief-btn:hover {{
      background: #0ea5e944;
    }}
    .map-caption {{
      font-size: 0.75rem;
      color: var(--muted);
      margin-top: 6px;
      display: flex;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 6px;
    }}
    .legend-bar {{
      margin-top: 8px;
      padding: 8px 10px;
      border-radius: 6px;
      background: var(--bg);
      border: 1px solid var(--border);
      font-size: 0.76rem;
      color: var(--muted);
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
    }}
    .legend-item {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      color: var(--text);
    }}
    .legend-swatch {{
      display: inline-block;
      width: 10px;
      height: 10px;
      border-radius: 2px;
      flex-shrink: 0;
    }}
    .guide-box {{
      margin: 10px 16px 0;
      padding: 10px 12px;
      border-radius: 8px;
      background: var(--panel);
      border: 1px solid var(--border);
      font-size: 0.8rem;
      color: var(--muted);
    }}
    .guide-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 8px;
      margin-top: 6px;
    }}
    .guide-item strong {{
      color: var(--text);
    }}
    .stat-sub {{
      font-size: 0.72rem;
      color: var(--muted);
      margin-top: 2px;
    }}
    .ward-dot {{
      display: inline-block;
      width: 9px;
      height: 9px;
      border-radius: 50%;
      margin-right: 6px;
      vertical-align: middle;
    }}
    .receipts {{
      margin-top: 12px;
      font-size: 0.8rem;
      color: var(--muted);
    }}
    .receipts code {{
      color: var(--text);
      word-break: break-all;
    }}
  </style>
</head>
<body>
  <header class="app-header">
    <h1>
      <svg class="brand-emblem" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
        <defs>
          <linearGradient id="arugilGrad" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stop-color="#38bdf8"/>
            <stop offset="100%" stop-color="#10b981"/>
          </linearGradient>
        </defs>
        <path d="M12 2.2c-4.3 0-7.8 3.45-7.8 7.75 0 5.3 6.55 11.15 7.25 11.75.31.27.79.27 1.1 0 .7-.6 7.25-6.45 7.25-11.75C19.8 5.65 16.3 2.2 12 2.2z" fill="url(#arugilGrad)"/>
        <path d="M8.8 11.6L12 7.2l3.2 4.4M10 10h4" stroke="#081120" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
        <circle cx="12" cy="14.2" r="1.4" fill="#081120"/>
      </svg>
      <span>Arugil · அருகில்<span class="brand-city"> · {display_name}</span></span>
      <span class="badge">Explore transit access across Chennai.</span>
    </h1>
    <div class="mode-switch" role="group" aria-label="App Mode">
      <button type="button" data-app-mode="commute" aria-pressed="true">Commute</button>
      <button type="button" data-app-mode="equity" aria-pressed="false">Civic Equity</button>
    </div>
    <nav class="civic-nav" role="tablist" aria-label="Civic Workspace">
      <button type="button" data-civic-tab="audit" aria-pressed="true">Ward Audit</button>
      <button type="button" data-civic-tab="table" aria-pressed="false">Area Table</button>
      <button type="button" data-civic-tab="live" aria-pressed="false">Live Ops</button>
      <button type="button" data-civic-tab="transit" aria-pressed="false">Lines &amp; Stations</button>
    </nav>
    <button id="mobileMenuBtn" class="brief-btn mobile-menu-btn" type="button" aria-label="More options" aria-expanded="false" aria-controls="headerActionsMenu">⋯</button>
    <div id="headerActionsMenu" class="header-actions"><button id="langToggle" class="brief-btn" type="button" aria-label="Switch language between English and Tamil">தமிழ்</button><button id="themeToggle" class="brief-btn" aria-label="Toggle light or dark theme">☀ Light</button><button id="guideBtn" class="brief-btn" aria-controls="metric-guide" aria-expanded="false">? Methodology</button><a id="feedbackLink" class="brief-btn feedback-link" href="https://github.com/KVishal1012/aster-chennai/issues/new?labels=public-feedback&amp;title=Arugil+Chennai+Feedback%3A+" target="_blank" rel="noopener noreferrer" title="Report a data issue, locality spelling, or UI bug">💬 Feedback</a></div>
  </header>

  <div class="guide-box guide-popover" id="metric-guide" hidden>
    <div class="guide-head"><strong id="guideTitleText">Quick Guide · How to read this map</strong><button id="closeGuideBtn" class="brief-btn" type="button" aria-label="Close methodology guide">✕</button></div>
    <div class="guide-grid">
      <div class="guide-item"><strong>Frequent buses &amp; trains:</strong> How much of your area is a short walk from a bus or train arriving every <strong>15 minutes or faster</strong>.</div>
      <div class="guide-item"><strong>Any nearby stop:</strong> How much of your area has a bus stop or train station within walking distance — even if buses come rarely.</div>
      <div class="guide-item"><strong>Long waits:</strong> Places that <em>have</em> a stop nearby, but riders still wait <strong>more than 15 minutes</strong> between buses or trains.</div>
      <div class="guide-item"><strong>Live buses &amp; traffic:</strong> Turn on <strong>Live buses</strong> or <strong>Live traffic</strong> (or open <strong>Live Ops</strong>) to track MTC buses on the road right now, check arrival times at stops, or print a 1-page summary for your area.</div>
    </div>
    <p style="margin:8px 0 0;font-size:11.5px;color:var(--muted);">Spotted a missing stop, locality spelling, or bug? <a id="guideFeedbackLink" href="https://github.com/KVishal1012/aster-chennai/issues/new?labels=public-feedback&amp;title=Arugil+Chennai+Feedback%3A+" target="_blank" rel="noopener noreferrer" style="color:var(--accent);">Report an issue on GitHub</a>.</p>
    <details style="margin-top:10px;font-size:11.5px;color:var(--muted);">
      <summary style="cursor:pointer;">Data &amp; technical notes</summary>
      <div class="disclosure" id="disclosure-banner" style="margin:6px 0 0;">
        <strong>Scheduled vs. Observed Disclosure:</strong> Ward walk-access scores are
        computed from scheduled static GTFS timetables in <code>EPSG:32644</code> and
        projected to <code>EPSG:4326</code> for display. Powered by ASTER open transit engine.
        Real-time observed MTC bus
        positions (road-calibrated), next-stop ETAs, live road speeds, and traffic police
        alerts come from Reclaim City open feeds via <strong>Live buses</strong>,
        <strong>Live traffic</strong>, and <strong>Live Ops</strong>.
      </div>
    </details>
  </div>

  <main class="layout" id="civicMain">
    <aside id="commuteDrawer" class="commute-drawer" aria-label="Near Me Live Transit"></aside>
    <section class="card controls" id="civicSidebar">
      <div class="explorer-head"><strong id="explorerHeadTitle">Explore Areas</strong><button id="collapseSidebarBtn" class="brief-btn" type="button" aria-label="Hide explorer panel">⟨ Hide</button></div>
      <div class="segmented sidebar-tabs"><button data-public-view="wards" aria-pressed="true">Areas</button><button data-public-view="transit" aria-pressed="false">Lines &amp; Stations</button></div>
      <div id="publicTransit" hidden><label for="transitQuery">Find line, station or stop code</label><input id="transitQuery" type="search" placeholder="South Line, TBM, Blue, 29A…"/><label for="transitMode">Mode</label><select id="transitMode"><option value="">All modes</option><option value="MTC">MTC</option><option value="CMRL_P1">Metro</option><option value="SRR">Suburban / MRTS</option></select><label for="transitCorridor">Corridor filter</label><select id="transitCorridor"><option value="">All corridors</option><option>South Line</option><option>North Line</option><option>West Line</option><option>South West Line</option><option>MRTS Line</option><option>Blue Line (C1)</option><option>Green Line (C2)</option></select><p id="transitStatus" role="status" class="item-sub">Open this view to load qualified static transit data.</p><div id="transitResults"></div></div>
      <div id="publicWards">
      <div class="segmented region-scope-switch" role="group" aria-label="Region Scope">
        <button type="button" data-region-scope="metro" aria-pressed="true">Full Metro</button>
        <button type="button" data-region-scope="gcc" aria-pressed="false">GCC (200)</button>
        <button type="button" data-region-scope="outer" aria-pressed="false">Outer (12)</button>
      </div>
      <div class="phase2-sim-control">
        <button type="button" id="phase2SimPill" class="phase2-sim-pill" aria-pressed="false">🚧 Simulate Phase 2 Opening (Projected)</button>
        <div id="phase2SimBanner" class="phase2-sim-banner" hidden role="status"></div>
      </div>
      <div>
        <label for="search-input">Search Ward, Town or Locality (English / தமிழ்)</label>
        <input id="search-input" type="search" placeholder="e.g. Tambaram, Ward 136, வேளச்சேரி..." />
        <div id="search-status" class="search-status" hidden></div>
      </div>

      <div class="scope-grid">
        <div>
          <label for="window-select">Time of Day</label>
          <select id="window-select"></select>
        </div>
        <div>
          <label for="radius-select">Walking Distance</label>
          <select id="radius-select">
            <option value="400">5-min walk (400 m)</option>
            <option value="800" selected>10-min walk (800 m)</option>
            <option value="1600">20-min walk (1,600 m)</option>
          </select>
        </div>
      </div>

      <details class="presets-drawer">
        <summary>Featured Corridors (9)</summary>
        <p class="item-sub presets-hint">Jump the map to 9 key Chennai Metro transit corridors:</p>
        <div id="preset-list" class="preset-list"></div>
      </details>

      <div class="public-filter-row"><select id="zoneFilter" aria-label="Filter wards by zone"><option value="">All 15 Zones</option></select><select id="wardSort" aria-label="Sort wards"><option value="number">Area / Ward order</option><option value="frequent">Least frequent coverage</option><option value="gap">Largest frequent transit coverage gap</option></select></div><div class="segmented"><button data-ward-filter="all" aria-pressed="true">All</button><button data-ward-filter="underserved" aria-pressed="false">Underserved &lt;60%</button><button data-ward-filter="gap" aria-pressed="false">Gap ≥15%</button></div>
      <div>
        <div class="list-head-row"><label id="matchingAreasLbl">Matching Areas (<span id="ward-count">0</span>)</label><button id="quickExportCsvBtn" class="brief-btn" type="button">⬇ Export CSV</button></div>
        <div id="ward-list" class="ward-list"></div>
      </div>
      </div>
      <details class="purpose-card">
        <summary>How to use for civic work</summary>
        <p>Audit walk-access to frequent buses, Metro, Suburban Rail, and MRTS across Chennai Metro Region (200 GCC wards + 12 outer municipalities):</p>
        <ul>
          <li><strong>Audit an area:</strong> Search any ward, town, or locality (English / தமிழ்) for exact access gaps and nearby live traffic.</li>
          <li><strong>Export evidence:</strong> Print a 1-page <strong>Area Brief</strong>, copy a ready-to-send <strong>MTC/CUMTA memo</strong>, or download CSV/GeoJSON in <strong>Area Table</strong>.</li>
          <li><strong>Monitor live ops:</strong> Switch to <strong>Live Ops</strong> for live MTC buses, delays, and slowest road bottlenecks.</li>
        </ul>
      </details>
      <details class="audit-drawer">
        <summary>Advanced: Timetable Scope (Audit)</summary>
        <div class="audit-drawer-body">
          <label for="cal-select">Schedule Calendar Scope</label>
          <select id="cal-select">
            <option value="all_including_expired" selected>All Chennai transit (MTC, Suburban &amp; Metro GTFS)</option>
            <option value="active_only">Strict active calendars only (hides 2021 Metro GTFS lines)</option>
          </select>
          <p class="item-sub">CMRL&apos;s public GTFS carries a 2021 date tag even though Metro Phase 1 operates daily; keep the default to include all Metro lines alongside MTC &amp; Suburban Rail.</p>
        </div>
      </details>
      <details><summary>Data sources &amp; receipts</summary><div class="receipts" id="receipts-panel"></div></details>
    </section>

    <section class="card workspace-stage" id="auditStage">
      <button id="expandSidebarBtn" class="brief-btn expand-sidebar-btn" type="button" hidden>☰ Explore Areas</button>
      <div class="stage-top-bar">
        <div class="kpi-glass-strip" id="kpiGlassStrip">
          <div id="summary-scope" class="summary-scope">Chennai Metro Region Snapshot</div>
          <div class="summary-grid" id="summary-grid"></div>
        </div>
        <div class="segmented view-mode-switcher" role="group" aria-label="Map View Mode"><button id="view2dBtn" type="button" aria-pressed="true">🗺 2D Map</button><button id="view3dCityBtn" type="button" aria-pressed="false">🏙 3D Buildings</button><button id="view3dHubBtn" type="button" aria-pressed="false" hidden>🏛 3D Hubs</button></div>
      </div>
      <div class="map-tools"><button id="resetView">↺ Reset View</button><details class="layers-drawer"><summary>Map Layers</summary><div class="layers-content">      <div>
        <label for="basemap-select">Map Style</label>
        <select id="basemap-select">
          <option value="street" selected>Street Map (OSM)</option>
          <option value="satellite">Satellite (Esri)</option>
          <option value="svg">Minimal Offline SVG</option>
        </select>
      </div>

<p id="basemapStatus" role="status" class="item-sub"></p><label class="layer-toggle"><input type="checkbox" id="toggleOuterCma" /> <span id="lblToggleOuterCma">Metro 1 km² Grid (Outer CMA + Corridors)</span></label><label class="layer-toggle"><input type="checkbox" id="togglePlannedMetro" /> <span id="lblTogglePlannedMetro">Planned Metro Phase 2 (Under Construction · Not Operating)</span></label><label class="layer-toggle"><input type="checkbox" id="togglePhase2Sim" /> <span id="lblTogglePhase2Sim">Simulate Metro Phase 2 Opening (Projected)</span></label><p class="item-sub" id="layersHintText">Area colour shows scheduled frequent land coverage; toggle <strong>Live traffic</strong> or <strong>Live buses</strong> for real-time Reclaim City feeds.</p></div></details></div>
      <div id="map-wrap">
        <div id="leaflet-map" aria-label="Chennai Wards Interactive Map"></div>
        <svg id="ward-map" viewBox="0 0 800 600" role="img" aria-label="Chennai Wards EPSG:4326 Map" style="display:none;"></svg>
        <div id="map3dContainer" hidden></div>
        <div id="hub3dContainer" hidden></div>
      </div>
      <section id="wardInspector" class="inspector" aria-label="Selected ward" hidden></section>
      <div class="legend-bar" id="coverage-legend" aria-label="Frequent (≥4/hr) coverage color scale">
        <span><strong>Frequent (≥4/hr) Access Tiers:</strong></span>
        <span class="legend-item"><span class="legend-swatch" style="background:#e11d48"></span>&lt;35% Critical</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#f97316"></span>35–54% Low</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#f59e0b"></span>55–74% Moderate</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#06b6d4"></span>75–89% Good</span>
        <span class="legend-item"><span class="legend-swatch" style="background:#10b981"></span>≥90% Strong</span>
      </div>
      <div class="map-caption">
        <span id="selected-detail">Tap a ward or preset to inspect coverage.</span>
        <span style="display:inline-flex; align-items:center; gap:8px;">
          <button id="print-brief-btn" class="brief-btn" type="button" style="display:none;">Print Ward Brief</button>
          <span>Display CRS: EPSG:4326 · Metric CRS: EPSG:32644</span>
        </span>
      </div>
    </section>

    <section class="card full-workspace" id="tableStage" hidden>
      <div class="workspace-header">
        <div>
          <h2>Chennai Metro Transit Access Table</h2>
          <p id="tableScopeNote" class="item-sub">Click any column header to sort, select an area to inspect on map, or export filtered rows for reports.</p>
        </div>
        <div class="workspace-actions">
          <input id="tableSearch" type="search" placeholder="Filter town, ward, zone, locality…" aria-label="Filter area table" />
          <select id="tableRegionFilter" aria-label="Filter table by region scope">
            <option value="metro">All Areas (GCC + Outer)</option>
            <option value="gcc">GCC Core (200 Wards)</option>
            <option value="outer">Outer Metro (11 Areas)</option>
          </select>
          <select id="tableZoneFilter" aria-label="Filter table by zone"><option value="">All Zones &amp; Rings</option></select>
          <select id="tableTierFilter" aria-label="Filter table by access tier">
            <option value="all">All Tiers</option>
            <option value="critical">Critical (&lt;35%)</option>
            <option value="low">Low (35–54%)</option>
            <option value="gap">High Wait Gap (≥15%)</option>
            <option value="dropoff">Night Drop-off (≥20 pp)</option>
            <option value="strong">Strong (≥90%)</option>
          </select>
          <button id="exportCsvBtn" class="brief-btn" type="button">⬇ Export CSV</button>
          <button id="exportGeoJsonBtn" class="brief-btn" type="button">⬇ Export GeoJSON</button>
        </div>
      </div>
      <div id="zoneRollupStrip" class="zone-rollup-strip" aria-label="15-Zone Rollup Summary"></div>
      <div id="wardCompareBar" class="compare-bar" hidden></div>
      <div class="civic-table-wrap">
        <table class="civic-table" id="wardsDataTable">
          <thead>
            <tr>
              <th data-sort-col="ward_no">Ward #</th>
              <th data-sort-col="zone_name">Zone</th>
              <th>Localities / Key Stops</th>
              <th data-sort-col="area_km2">Area (km²)</th>
              <th data-sort-col="frequent">Frequent (≥4/hr)</th>
              <th data-sort-col="any">Any Transit</th>
              <th data-sort-col="gap">Frequent Transit Coverage Gap</th>
              <th data-sort-col="dropoff" title="Weekday Morning Peak minus Late Evening (9–11 PM) frequent coverage">AM→Eve Drop</th>
              <th>Status</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody id="wardsTableBody"></tbody>
        </table>
      </div>
    </section>

    <section class="card full-workspace" id="liveStage" hidden>
      <div class="workspace-header">
        <div>
          <h2>Chennai Live Transit &amp; Traffic Operations</h2>
          <p id="liveOpsSummary" class="item-sub">Real-time MTC bus GPS, live stop-to-stop road speeds, and Greater Chennai Traffic Police alerts (via Reclaim City open APIs).</p>
        </div>
        <div class="workspace-actions">
          <input id="liveBusSearch" type="search" placeholder="Filter bus route (e.g. 21G, V51, M70)…" aria-label="Filter live MTC buses" />
          <select id="liveMinBuses" aria-label="Minimum MTC bus sample size per hour" title="Minimum MTC buses that drove each road segment in the last 60 min (≥3 filters out single-bus stop noise)">
            <option value="1">Sample: ≥1 bus/hr (All roads)</option>
            <option value="3" selected>Sample: ≥3 buses/hr (Reliable)</option>
            <option value="5">Sample: ≥5 buses/hr (Major arterials)</option>
          </select>
          <button id="refreshLiveOpsBtn" class="brief-btn" type="button">↻ Refresh Live Data</button>
          <button id="exportBottlenecksCsvBtn" class="brief-btn" type="button">⬇ Export Bottlenecks CSV</button>
        </div>
      </div>
      <div class="live-ops-kpis" id="liveOpsKpis"></div>
      <div class="live-speed-chart" id="liveSpeedChart" hidden></div>
      <div class="live-speed-chart" id="liveReliabilityArchive" hidden></div>
      <div class="live-ops-grid">
        <div class="live-panel">
          <h3>🐢 Slowest Corridors Right Now</h3>
          <div class="civic-table-wrap">
            <table class="civic-table">
              <thead><tr><th>Corridor (From → To)</th><th>Speed Now</th><th>Typical</th><th>Slowdown</th><th>Buses/hr</th><th>Map</th></tr></thead>
              <tbody id="liveBottlenecksBody"></tbody>
            </table>
          </div>
        </div>
        <div class="live-panel">
          <h3>🚌 Live MTC Buses &amp; Next-Stop ETAs</h3>
          <div class="civic-table-wrap">
            <table class="civic-table">
              <thead><tr><th>Route</th><th>Bus ID</th><th>Status / Delay</th><th>Next Stop ETA</th><th>Map</th></tr></thead>
              <tbody id="liveBusesBody"></tbody>
            </table>
          </div>
          <h3 style="margin-top:12px;">🚨 Active Traffic Police Alerts</h3>
          <div id="liveAlertsList" class="live-alerts-list"></div>
        </div>
      </div>
    </section>
  </main>

  <script defer src="./assets/map3d.js"></script>
  <script type="module" src="./assets/app.js"></script>
</body>
</html>
"""


def _render_app_js() -> str:
    return """import { initCommuteMode } from "./modules/commute/commute_view.js";

const state = {
  wardsData: null,
  metroBodiesData: null,
  presetsData: null,
  receiptsData: null,
  localitiesData: null,
  regionScope: "metro",
  windowId: "weekday_am",
  radiusM: 800,
  calMode: "all_including_expired",
  basemap: "street",
  query: "",
  zone: "",
  wardFilter: "all",
  wardSort: "number",
  selectedWardNo: null,
  selectedOuterBodyId: null,
  selectedPresetId: null,
  lastMatchedWards: [],
  lastMatchedOuterBodies: [],
  phase2SimEnabled: false,
  phase2SimData: null,
};

let leafMap = null;
let streetTiles = null;
let satTiles = null;
let cartoTiles = null;
let wardsGeoLayer = null;
let presetsLayer = null;

function openWardBrief(ward) {
  if (!ward) return;
  const winList = state.wardsData?.windows || [];
  const radii = [400, 800, 1600];
  const byCal = ward.metrics?.[state.calMode] || {};
  const mNow = getWardMetric(ward);
  const gapNow = waitTimeGapPct(mNow.any_service_area_pct, mNow.frequent_service_area_pct);
  const grade = typeof wardAssessment === "function" ? wardAssessment(mNow.frequent_service_area_pct, gapNow) : { tier: "", summary: "" };
  const dropoffPp = typeof wardDropoffPp === "function" ? wardDropoffPp(ward) : 0;
  const hasWardPop = ward.population_modelled != null;
  const rowsHtml = winList
    .map((w) =>
      radii
        .map((r) => {
          const m = byCal?.[w.window_id]?.[String(r)] || {
            any_service_area_pct: 0,
            frequent_service_area_pct: 0,
          };
          const gap = waitTimeGapPct(m.any_service_area_pct, m.frequent_service_area_pct);
          const popCell = hasWardPop
            ? `<td>${m.frequent_service_pop_pct != null ? `${m.frequent_service_pop_pct}%` : "—"}</td>`
            : "";
          return `<tr><td>${escapeText(formatWindowLabel(w))}</td><td>${escapeText(walkRadiusLabel(r))}</td><td>${m.any_service_area_pct}%</td><td><strong>${m.frequent_service_area_pct}%</strong></td><td>${gap}%</td>${popCell}</tr>`;
        })
        .join("")
    )
    .join("");
  const locsStr = (ward.localities || []).join(" · ");
  const keyStopsStr = (ward.key_stops || []).join(" · ");
  const popSummaryHtml = hasWardPop
    ? ` · Est. 2025 Residents (WorldPop): ~${Math.round(Number(ward.population_modelled)).toLocaleString()}`
    : "";
  const popColHead = hasWardPop ? "<th>Residents Freq (2025 est.)</th>" : "";
  const ctx = window._lastWardCivicContext || {};
  const dossierItems = [];
  if (ctx.trafficPolice) dossierItems.push(`<li><strong>Traffic Police Jurisdiction:</strong> ${escapeText(ctx.trafficPolice)}</li>`);
  if (ctx.lawOrderPolice) dossierItems.push(`<li><strong>Law &amp; Order Police Station:</strong> ${escapeText(ctx.lawOrderPolice)}</li>`);
  const riderAddendum = typeof window._arugilRiderMemoAddendum === "function" ? window._arugilRiderMemoAddendum(ward.ward_no) : "";
  if (riderAddendum) dossierItems.push(`<li><strong>Rider-Reported Signals (Crowdsourced, separate from GTFS):</strong> ${escapeText(riderAddendum.trim())}</li>`);
  if (ctx.airWeather) dossierItems.push(`<li><strong>Nearby Air &amp; Weather:</strong> ${escapeText(ctx.airWeather)}</li>`);
  const arch = typeof reliabilityArchiveData !== "undefined" ? reliabilityArchiveData?.summary : null;
  if (arch && arch.snapshot_count > 0) {
    const span = arch.first_ist && arch.last_ist && arch.first_ist !== arch.last_ist ? `${arch.first_ist} to ${arch.last_ist}` : arch.last_ist || "recent runs";
    dossierItems.push(
      `<li><strong>Multi-Day Live MTC Reliability (${arch.snapshot_count} checks / ${arch.days_covered} day${arch.days_covered === 1 ? "" : "s"}, ${escapeText(span)}):</strong> ` +
      `Citywide median ${arch.avg_city_median_kmph ?? "–"} km/h` +
      `${arch.am_peak_median_kmph != null ? ` · AM peak ${arch.am_peak_median_kmph} km/h` : ""}` +
      `${arch.pm_peak_median_kmph != null ? ` · PM peak ${arch.pm_peak_median_kmph} km/h` : ""}</li>`
    );
    const wc = ward.centroid_wgs84 || ward.center_wgs84;
    const nearby = (arch.chronic_bottlenecks || []).filter((b) => wc && b.lat != null && b.lon != null && Math.hypot((b.lon - wc[0]) * 108, (b.lat - wc[1]) * 111.3) <= 2.5).slice(0, 4);
    if (nearby.length) {
      dossierItems.push(
        `<li><strong>Nearby Chronic Slowdowns (≤2.5 km):</strong> ${nearby.map((b) => `${escapeText(b.from_stop)} → ${escapeText(b.to_stop)} (${b.avg_speed_kmph ?? "–"} km/h, ${b.avg_slowdown_pct ?? "–"}% slower, ${b.appearances}×)`).join("; ")}</li>`
      );
    }
  }
  const dossierHtml = dossierItems.length ? `<h3>Local Civic &amp; Live Reliability Context</h3><ul>${dossierItems.join("")}</ul>` : "";
  const receiptsHtml = (state.receiptsData?.receipts || [])
    .map((r) => `<li><code>${escapeText(r.source_key)}</code> (${escapeText(r.licence)}) — SHA-256: <code>${escapeText(r.sha256)}</code></li>`)
    .join("");
  const attrList = state.receiptsData?.attributions || [
    "© OpenStreetMap contributors (ODbL-1.0) — https://www.openstreetmap.org/copyright",
  ];
  const liveFeedDisclosures = (state.receiptsData?.live_feeds || [])
    .map((f) => `<li><strong>${escapeText(f.name)}:</strong> ${escapeText(f.disclosure || f.scope || "")}</li>`)
    .join("");
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"/><title>Ward ${ward.ward_no} Transit Brief · Arugil (அருகில்) Chennai</title>
  <style>body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;max-width:860px;margin:24px auto;padding:0 16px;color:#0f172a;line-height:1.5;}
  h1{margin:0 0 4px;} h3{margin:16px 0 6px;} .sub{color:#475569;margin-bottom:10px;font-size:13.5px;}
  .tier-box{background:#f8fafc;border:1px solid #cbd5e1;padding:10px 12px;border-radius:6px;margin:10px 0;font-size:13.5px;}
  .note{background:#fef3c7;border:1px solid #f59e0b;padding:10px 12px;border-radius:6px;font-size:12.5px;margin:12px 0;}
  table{width:100%;border-collapse:collapse;font-size:12.5px;margin-top:10px;} th,td{border:1px solid #cbd5e1;padding:6px 8px;text-align:left;} th{background:#f1f5f9;}
  .print-btn{padding:8px 14px;background:#0284c7;color:#fff;border:none;border-radius:6px;cursor:pointer;font-weight:600;margin-bottom:12px;}
  @media print{.print-btn{display:none;}}</style></head><body>
  <button class="print-btn" onclick="window.print()">Print / Save PDF</button>
  <h1>GCC Ward #${ward.ward_no} — Transit Coverage Brief</h1>
  <div class="sub">Arugil (அருகில்) · Zone ${escapeText(ward.zone_no)} · ${escapeText(ward.zone_name)} · Land Area: ${ward.area_km2} km²${popSummaryHtml} · Calendar Scope: ${escapeText(state.calMode)}</div>
  ${locsStr ? `<div class="sub"><strong>Localities:</strong> ${escapeText(locsStr)}</div>` : ""}
  ${keyStopsStr ? `<div class="sub"><strong>Key Transit Stops:</strong> ${escapeText(keyStopsStr)}</div>` : ""}
  <div class="tier-box"><strong>${escapeText(grade.tier)}</strong> (${escapeText(walkRadiusLabel(state.radiusM))}, AM→Late-Eve Drop: -${dropoffPp.toFixed(1)} pp) — ${escapeText(grade.summary)}</div>
  <div class="note"><strong>Methodological Disclosures:</strong> Scheduled coverage is computed from static GTFS timetables in EPSG:32644 (not live arrivals). Powered by ASTER open transit engine.${hasWardPop ? " Population figures are modelled 2025 WorldPop R2025A 100 m estimates (CC-BY-4.0), not official Census counts." : ""} Live road speeds and MTC bus observations come from Reclaim City open feeds.</div>
  <table><thead><tr><th>Service Window</th><th>Walking Distance</th><th>Any Transit</th><th>Frequent (≥4/hr)</th><th>Frequent Transit Coverage Gap</th>${popColHead}</tr></thead><tbody>${rowsHtml}</tbody></table>
  ${dossierHtml}
  <h3>Verified Public Source Receipts &amp; Attributions</h3>
  <ul>${receiptsHtml}${liveFeedDisclosures}</ul>
  <p style="font-size:12px;color:#475569;">${attrList.map(escapeText).join(" · ")}</p>
  </body></html>`;
  const win = window.open("", "_blank");
  if (win) {
    win.document.open();
    win.document.write(html);
    win.document.close();
  }
}

window.__asterOpenWardBrief = (wardNo) => {
  const w = (state.wardsData?.wards || []).find((x) => x.ward_no === Number(wardNo));
  if (w) openWardBrief(w);
};

const WALK_RADIUS_LABELS = {
  400: "5-min walk (400 m)",
  800: "10-min walk (800 m)",
  1600: "20-min walk (1,600 m)",
};

function formatHour12(h) {
  const n = ((Number(h) % 24) + 24) % 24;
  if (n === 0) return "12 AM";
  if (n < 12) return `${n} AM`;
  if (n === 12) return "12 PM";
  return `${n - 12} PM`;
}

function formatWindowHours(w) {
  if (!w || w.start_hour == null || w.end_hour == null) return "";
  const sh = Number(w.start_hour);
  const eh = Number(w.end_hour);
  if (!Number.isFinite(sh) || !Number.isFinite(eh)) return "";
  const startPeriod = sh < 12 ? "AM" : "PM";
  const endPeriod = eh < 12 ? "AM" : "PM";
  const s12 = ((sh % 12) || 12);
  const e12 = ((eh % 12) || 12);
  if (startPeriod === endPeriod) {
    return `${s12}–${e12} ${endPeriod}`;
  }
  return `${formatHour12(sh)}–${formatHour12(eh)}`;
}

function formatWindowLabel(w) {
  if (!w) return "";
  const hours = formatWindowHours(w);
  return hours ? `${w.label} (${hours})` : (w.label || w.window_id || "");
}

function normalizeSearchText(str) {
  return String(str || "")
    .toLowerCase()
    .replace(/[._/-]+/g, " ")
    .replace(/\\s+/g, " ")
    .trim();
}

function wardMatchesQuery(w, rawQuery) {
  const q = normalizeSearchText(rawQuery);
  if (!q) return true;
  const raw = `ward ${w.ward_no} ${w.zone_name} ${w.zone_no} ${w.unit_id} ${w.localities_search || ""} ${(w.localities || []).join(" ")}`;
  return normalizeSearchText(raw).includes(q);
}

function outerBodyMatchesQuery(b, rawQuery) {
  const q = normalizeSearchText(rawQuery);
  if (!q) return true;
  const raw = `${b.id} ${b.name} ${b.name_local || ""} ${b.ring || ""} ${b.localities_search || ""} ${(b.localities || []).join(" ")} ${(b.localities_local || []).join(" ")} ${(b.key_stops || []).join(" ")}`;
  return normalizeSearchText(raw).includes(q);
}

function getOuterBodyMetric(body) {
  const byCal = body?.metrics?.[state.calMode] || {};
  const byWin = byCal[state.windowId] || {};
  return byWin[String(state.radiusM)] || { any_service_area_pct: 0, frequent_service_area_pct: 0 };
}

function fitMapToFeatures(wards, bodies) {
  if (!leafMap || typeof window.L === "undefined") return;
  const items = [...(wards || []), ...(bodies || [])];
  if (!items.length) return;
  const bounds = window.L.latLngBounds([]);
  for (const item of items) {
    const geom = item.geometry;
    if (geom && geom.coordinates) {
      const rings = geom.type === "Polygon" ? [geom.coordinates[0]] : geom.coordinates.map((p) => p[0]);
      for (const ring of rings) {
        for (const pt of ring || []) {
          if (Array.isArray(pt) && pt.length >= 2) bounds.extend([pt[1], pt[0]]);
        }
      }
    } else if (Array.isArray(item.centroid_wgs84) && item.centroid_wgs84.length >= 2) {
      bounds.extend([item.centroid_wgs84[1], item.centroid_wgs84[0]]);
    }
  }
  if (bounds.isValid()) {
    leafMap.fitBounds(bounds, { padding: [36, 36], maxZoom: 14 });
  }
}

function fitMapToWards(wards) {
  fitMapToFeatures(wards, []);
}

function walkRadiusLabel(radiusM) {
  const num = Number(radiusM);
  return WALK_RADIUS_LABELS[num] || `${num.toLocaleString()} m`;
}

function colorForPct(pct) {
  if (pct >= 90) return "#10b981";
  if (pct >= 75) return "#06b6d4";
  if (pct >= 55) return "#f59e0b";
  if (pct >= 35) return "#f97316";
  return "#e11d48";
}

function waitTimeGapPct(anyPct, freqPct) {
  return Math.max(0, Number(((Number(anyPct) || 0) - (Number(freqPct) || 0)).toFixed(1)));
}

function getWardMetric(ward) {
  const byCal = ward.metrics?.[state.calMode] || {};
  const byWin = byCal[state.windowId] || {};
  return byWin[String(state.radiusM)] || { any_service_area_pct: 0, frequent_service_area_pct: 0 };
}

function getPhase2WardDelta(wardNo) {
  if (!state.phase2SimEnabled || !state.phase2SimData) return null;
  return state.phase2SimData.wards?.[String(wardNo)]?.[state.calMode]?.[state.windowId]?.[String(state.radiusM)] || null;
}

function getPhase2OuterDelta(bodyId) {
  if (!state.phase2SimEnabled || !state.phase2SimData) return null;
  return state.phase2SimData.outer_bodies?.[String(bodyId)]?.[state.calMode]?.[state.windowId]?.[String(state.radiusM)] || null;
}

function getPhase2SummaryDelta() {
  if (!state.phase2SimEnabled || !state.phase2SimData) return null;
  const scope = state.regionScope === "gcc" ? "gcc" : state.regionScope === "outer" ? "outer" : "metro";
  return state.phase2SimData.summary?.[scope]?.[state.calMode]?.[state.windowId]?.[String(state.radiusM)] || null;
}

function renderSummary() {
  const scopeEl = document.getElementById("summary-scope");
  const grid = document.getElementById("summary-grid");
  const rows = state.wardsData.city_summary?.[state.calMode] || [];
  const match = rows.find(
    (r) => r.window_id === state.windowId && Number(r.radius_m) === Number(state.radiusM)
  );
  if (!match) {
    if (scopeEl) scopeEl.textContent = "Chennai-Wide Snapshot (200 GCC Wards)";
    grid.innerHTML = "";
    return;
  }
  const winObj = (state.wardsData?.windows || []).find((w) => w.window_id === state.windowId);
  const winLbl = winObj ? formatWindowLabel(winObj) : state.windowId;
  const walkLbl = walkRadiusLabel(state.radiusM);
  const isTa = typeof civicLang !== "undefined" && civicLang === "ta";

  const wards = state.wardsData?.wards || [];
  const outerBodies = state.metroBodiesData?.bodies || [];
  const outerAll = state.metroBodiesData?.regional_summary?.outer_all;
  const outerMatch = outerAll?.[state.calMode]?.[state.windowId]?.[String(state.radiusM)];

  let areaFreq = Number(match.admin_area_frequent_pct || 0);
  let areaAny = Number(match.admin_area_any_pct || 0);
  let activeStops = Number(match.active_stops_count || 0);
  let freqStops = Number(match.frequent_stops_count || 0);
  let popFreqPct = match.pop_frequent_pct != null ? Number(match.pop_frequent_pct) : null;
  let scopePrefix = isTa
    ? `GCC மையம் (${wards.length} வார்டுகள்)`
    : `GCC Core (${wards.length} Wards)`;

  if (state.regionScope === "outer" && outerAll && outerMatch) {
    areaFreq = Number(outerMatch.area_freq_pct || 0);
    areaAny = Number(outerMatch.area_any_pct || 0);
    activeStops = Number(outerMatch.active_stops_count || 0);
    freqStops = Number(outerMatch.frequent_stops_count || 0);
    popFreqPct = outerMatch.pop_freq_pct != null ? Number(outerMatch.pop_freq_pct) : null;
    scopePrefix = isTa
      ? `வெளி மெட்ரோ (${outerBodies.length} பகுதிகள் · ${Math.round(outerAll.total_area_km2).toLocaleString()} கி.மீ²)`
      : `Outer Metro (${outerBodies.length} Areas · ${Math.round(outerAll.total_area_km2).toLocaleString()} km²)`;
  } else if (state.regionScope === "metro" && outerAll && outerMatch) {
    const gccArea = wards.reduce((acc, w) => acc + (Number(w.area_km2) || 0), 0) || 428.61;
    const outerArea = Number(outerAll.total_area_km2 || 0);
    const totArea = gccArea + outerArea;
    areaFreq = Number((((gccArea * areaFreq) + (outerArea * Number(outerMatch.area_freq_pct || 0))) / totArea).toFixed(1));
    areaAny = Number((((gccArea * areaAny) + (outerArea * Number(outerMatch.area_any_pct || 0))) / totArea).toFixed(1));
    const gccPop = Number(match.total_population_modelled || wards.reduce((acc, w) => acc + (Number(w.population_modelled) || 0), 0) || 0);
    const outerPop = Number(outerAll.total_population_modelled || 0);
    if (popFreqPct != null && outerMatch.pop_freq_pct != null && gccPop > 0 && outerPop > 0) {
      popFreqPct = Number((((gccPop * popFreqPct) + (outerPop * Number(outerMatch.pop_freq_pct))) / (gccPop + outerPop)).toFixed(1));
    }
    scopePrefix = isTa
      ? `சென்னை மெட்ரோ (200 வார்டு + ${outerBodies.length} வெளி · ${Math.round(totArea).toLocaleString()} கி.மீ²)`
      : `Chennai Metro (${wards.length} GCC + ${outerBodies.length} Outer · ${Math.round(totArea).toLocaleString()} km²)`;
  }

  if (scopeEl) {
    scopeEl.textContent = `${scopePrefix} · ${winLbl} · ${walkLbl}`;
  }
  const p2Sum = getPhase2SummaryDelta();
  const gapPct = waitTimeGapPct(areaAny, areaFreq);
  const simAreaAfter = p2Sum ? Number((areaFreq + Number(p2Sum.d_freq || 0)).toFixed(1)) : null;
  const simAreaDelta = p2Sum ? Number(p2Sum.d_freq || 0) : 0;
  const simPopAfter = p2Sum && popFreqPct != null && p2Sum.d_pop != null ? Number((popFreqPct + Number(p2Sum.d_pop || 0)).toFixed(1)) : null;
  const simPopDelta = p2Sum && p2Sum.d_pop != null ? Number(p2Sum.d_pop || 0) : 0;
  const simResGain = p2Sum && p2Sum.res_gain != null ? Number(p2Sum.res_gain) : null;
  const freqColor = colorForPct(simAreaAfter != null ? simAreaAfter : areaFreq);
  const stopShare = activeStops > 0 ? Math.round((freqStops / activeStops) * 100) : 0;
  const lblFreq = p2Sum
    ? (isTa ? "அடிக்கடி (கட்டம் 2 திட்டம்)" : "Frequent (Phase 2 Sim)")
    : (isTa ? "அடிக்கடி சேவை (≥4/மணி)" : "Frequent (≥4/hr)");
  const subFreq = isTa ? "≤15 நிமிடத்தில் பேருந்து/ரயில்" : "Walkable to a bus/train every ≤15 min";
  const lblAny = isTa ? "ஏதேனும் போக்குவரத்து" : "Any Transit";
  const subAny = isTa ? `${walkLbl} தூரத்தில் குறைந்தபட்சம் 1 பயணம்` : `Within ${walkLbl} of ≥1 scheduled trip`;
  const lblGap = isTa ? "அடிக்கடி சேவை இடைவெளி" : "Frequent Transit Coverage Gap";
  const subGap = isTa ? "நிறுத்தம் உள்ளது, ஆனால் >15 நிமிடம் காத்திருப்பு" : "Stops exist nearby, but waits &gt;15 min";
  const lblStops = isTa ? "அடிக்கடி / செயல் நிறுத்தங்கள்" : "Frequent / Active Stops";
  const subStops = isTa ? `செயல் நிறுத்தங்களில் ${stopShare}% ≤15 நிமிட சேவை` : `${stopShare}% of active stops run ≤15 min`;
  const lblPop = p2Sum
    ? (isTa ? "மக்கள் அணுகல் (திட்டம்)" : "Residents (Phase 2 Sim)")
    : (isTa ? "மக்கள் தொகை அணுகல் (மதிப்பீடு)" : "Residents Frequent (est.)");
  const subPop = simResGain != null && simResGain > 0
    ? (isTa ? `+${simResGain.toLocaleString()} மக்கள் ≤15 நிமி அணுகல்` : `+${simResGain.toLocaleString()} est. residents gain ≤15m transit`)
    : (isTa ? "2025 WorldPop மதிப்பீடு (CC-BY-4.0); கணக்கெடுப்பு அல்ல" : "Modelled 2025 WorldPop (CC-BY-4.0); not census");
  const freqValHtml = simAreaAfter != null
    ? `${areaFreq.toFixed(1)}% → ${simAreaAfter.toFixed(1)}% <span class="p2-delta-chip">+${simAreaDelta.toFixed(1)} pp</span>`
    : `${areaFreq}%`;
  const popValHtml = popFreqPct != null
    ? (simPopAfter != null
        ? `${popFreqPct.toFixed(1)}% → ${simPopAfter.toFixed(1)}% <span class="p2-delta-chip">+${simPopDelta.toFixed(1)} pp</span>`
        : `${popFreqPct}%`)
    : "";
  const popKpiHtml = popFreqPct != null
    ? `
    <div class="stat${p2Sum ? " stat-projected" : ""}" title="${subPop}">
      <div class="stat-val" style="color:${colorForPct(simPopAfter != null ? simPopAfter : popFreqPct)}">${popValHtml}</div>
      <div class="stat-lbl">${lblPop}</div>
      <div class="stat-sub">${subPop}</div>
    </div>`
    : "";
  const metroKpiHtml = p2Sum && p2Sum.m_a != null
    ? `
    <div class="stat stat-projected" title="${isTa ? "திட்டமிட்ட மெட்ரோ நடை-அணுகல் (P1 → P1+P2)" : "Grade-separated Metro walk-access (CMRL P1 → P1+P2)"}">
      <div class="stat-val" style="color:#fbbf24">${Number(p2Sum.m_b || 0).toFixed(1)}% → ${Number(p2Sum.m_a || 0).toFixed(1)}% <span class="p2-delta-chip">+${Number(p2Sum.m_d || 0).toFixed(1)} pp</span></div>
      <div class="stat-lbl">${isTa ? "மெட்ரோ நடை (P1 → P1+P2)" : "Metro Walk (P1 → P1+P2)"}</div>
      <div class="stat-sub">${p2Sum.m_res != null ? (isTa ? `+${Number(p2Sum.m_res).toLocaleString()} மக்கள் மெட்ரோ அணுகல்` : `+${Number(p2Sum.m_res).toLocaleString()} est. residents gain Metro walk`) : ""}</div>
    </div>`
    : "";
  grid.innerHTML = `
    <div class="stat${p2Sum ? " stat-projected" : ""}" title="${subFreq}">
      <div class="stat-val" style="color:${freqColor}">${freqValHtml}</div>
      <div class="stat-lbl">${lblFreq}</div>
      <div class="stat-sub">${subFreq}</div>
    </div>
    ${metroKpiHtml}
    <div class="stat" title="${subAny}">
      <div class="stat-val">${areaAny}%</div>
      <div class="stat-lbl">${lblAny}</div>
      <div class="stat-sub">${subAny}</div>
    </div>
    <div class="stat" title="${subGap}">
      <div class="stat-val">${gapPct}%</div>
      <div class="stat-lbl">${lblGap}</div>
      <div class="stat-sub">${subGap}</div>
    </div>
    <div class="stat" title="${subStops}">
      <div class="stat-val">${freqStops.toLocaleString()} / ${activeStops.toLocaleString()}</div>
      <div class="stat-lbl">${lblStops}</div>
      <div class="stat-sub">${subStops}</div>
    </div>${popKpiHtml}
  `;
}

function renderPresets() {
  const wrap = document.getElementById("preset-list");
  if (!wrap) return;
  const presets = state.presetsData?.presets || [];
  wrap.innerHTML = "";
  for (const p of presets) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "item-btn" + (state.selectedPresetId === p.preset_id ? " active" : "");
    btn.innerHTML = `<strong>${p.label}</strong><span class="item-sub">${p.label_local || ""} · ${walkRadiusLabel(p.radius_m)}</span>`;
    btn.onclick = () => {
      state.selectedWardNo = null;
      state.selectedOuterBodyId = null;
      state.selectedPresetId = p.preset_id;
      if (p.region === "metro" && state.regionScope === "gcc") {
        state.regionScope = "metro";
        document.querySelectorAll("[data-region-scope]").forEach((n) => {
          n.setAttribute("aria-pressed", String(n.dataset.regionScope === "metro"));
        });
      }
      state.radiusM = p.radius_m;
      document.getElementById("radius-select").value = String(p.radius_m);
      document.getElementById("selected-detail").textContent =
        `${p.label} (${p.label_local || ""}) — ${p.focus_question}`;
      renderAll();
      if (leafMap && Array.isArray(p.center_wgs84) && p.center_wgs84.length >= 2) {
        leafMap.flyTo([p.center_wgs84[1], p.center_wgs84[0]], p.region === "metro" ? 12 : 13, { duration: 0.7 });
      }
      if (typeof flyPublic3dToPreset === "function") flyPublic3dToPreset(p.preset_id);
      if (typeof syncUrlState === "function") syncUrlState();
    };
    wrap.appendChild(btn);
  }
}

function renderSearchStatus(matchedWards, matchedOuter) {
  const box = document.getElementById("search-status");
  if (!box) return;
  const rawQ = state.query.trim();
  if (!rawQ) {
    box.hidden = true;
    box.replaceChildren();
    return;
  }
  const outerMatches = Array.isArray(matchedOuter) ? matchedOuter : (state.lastMatchedOuterBodies || []);
  const totalCount = matchedWards.length + outerMatches.length;
  box.hidden = false;
  box.replaceChildren();
  const msg = document.createElement("span");
  msg.className = "search-status-text";
  const ta = typeof civicLang !== "undefined" && civicLang === "ta";
  if (totalCount > 0) {
    if (outerMatches.length > 0 && matchedWards.length > 0) {
      msg.textContent = ta
        ? `"${rawQ}" — ${matchedWards.length} வார்டு, ${outerMatches.length} வெளி பகுதி`
        : `${matchedWards.length} ward${matchedWards.length === 1 ? "" : "s"} + ${outerMatches.length} outer area${outerMatches.length === 1 ? "" : "s"} match "${rawQ}"`;
    } else if (outerMatches.length > 0) {
      msg.textContent = ta
        ? `"${rawQ}" — ${outerMatches.length} வெளி பகுதிகள்`
        : `${outerMatches.length} outer area${outerMatches.length === 1 ? "" : "s"} match "${rawQ}"`;
    } else {
      msg.textContent = ta
        ? `"${rawQ}" — ${matchedWards.length} வார்டுகள்`
        : `${matchedWards.length} ward${matchedWards.length === 1 ? "" : "s"} match "${rawQ}"`;
    }
  } else {
    msg.textContent = ta
      ? `"${rawQ}" — பொருந்தும் பகுதி இல்லை`
      : `No areas match "${rawQ}"`;
  }
  box.appendChild(msg);

  const actions = document.createElement("span");
  actions.className = "search-status-actions";
  if (totalCount > 0) {
    const zoomBtn = document.createElement("button");
    zoomBtn.type = "button";
    zoomBtn.className = "brief-btn";
    zoomBtn.textContent = ta ? "வரைபடத்தில் காட்டு" : "Zoom map";
    zoomBtn.onclick = () => fitMapToFeatures(matchedWards, outerMatches);
    actions.appendChild(zoomBtn);
  } else if (state.zone || state.wardFilter !== "all" || state.regionScope !== "metro") {
    const unfilteredW = (state.wardsData?.wards || []).filter((w) => wardMatchesQuery(w, rawQ));
    const unfilteredO = (state.metroBodiesData?.bodies || []).filter((b) => outerBodyMatchesQuery(b, rawQ));
    if (unfilteredW.length + unfilteredO.length > 0) {
      msg.textContent = `${unfilteredW.length + unfilteredO.length} match "${rawQ}" outside current filter/scope`;
      const resetBtn = document.createElement("button");
      resetBtn.type = "button";
      resetBtn.className = "brief-btn";
      resetBtn.textContent = "Reset filters";
      resetBtn.onclick = () => {
        state.zone = "";
        state.wardFilter = "all";
        state.regionScope = "metro";
        const zf = document.getElementById("zoneFilter");
        if (zf) zf.value = "";
        document.querySelectorAll("[data-ward-filter]").forEach((n) => {
          n.setAttribute("aria-pressed", String(n.dataset.wardFilter === "all"));
        });
        document.querySelectorAll("[data-region-scope]").forEach((n) => {
          n.setAttribute("aria-pressed", String(n.dataset.regionScope === "metro"));
        });
        renderAll();
      };
      actions.appendChild(resetBtn);
    }
  }
  const clearBtn = document.createElement("button");
  clearBtn.type = "button";
  clearBtn.className = "brief-btn";
  clearBtn.textContent = ta ? "அழி" : "Clear";
  clearBtn.onclick = () => {
    const si = document.getElementById("search-input");
    if (si) si.value = "";
    state.query = "";
    renderWardsList();
    renderMap();
  };
  actions.appendChild(clearBtn);
  box.appendChild(actions);
}

function renderWardsList() {
  const wrap = document.getElementById("ward-list");
  const countEl = document.getElementById("ward-count");
  const rawQ = state.query.trim();
  const hasQ = Boolean(rawQ);
  const ta = typeof civicLang !== "undefined" && civicLang === "ta";

  const includeWards = state.regionScope !== "outer" || hasQ;
  const wards = includeWards
    ? (state.wardsData?.wards || []).filter((w) => {
        if (state.regionScope === "outer" && !hasQ) return false;
        const metric = getWardMetric(w);
        if (state.zone && w.zone_no !== state.zone) return false;
        if (state.wardFilter === "underserved" && !(metric.frequent_service_area_pct < 60)) return false;
        if (state.wardFilter === "gap" && !(waitTimeGapPct(metric.any_service_area_pct, metric.frequent_service_area_pct) >= 15)) return false;
        return wardMatchesQuery(w, state.query);
      })
    : [];
  wards.sort((a, b) =>
    state.wardSort === "frequent"
      ? getWardMetric(a).frequent_service_area_pct - getWardMetric(b).frequent_service_area_pct
      : state.wardSort === "gap"
        ? waitTimeGapPct(getWardMetric(b).any_service_area_pct, getWardMetric(b).frequent_service_area_pct) - waitTimeGapPct(getWardMetric(a).any_service_area_pct, getWardMetric(a).frequent_service_area_pct)
        : a.ward_no - b.ward_no
  );

  const includeOuter = state.regionScope !== "gcc" || hasQ;
  const outerBodies = (includeOuter && (!state.zone || hasQ))
    ? (state.metroBodiesData?.bodies || []).filter((b) => {
        const metric = getOuterBodyMetric(b);
        if (state.wardFilter === "underserved" && !(metric.frequent_service_area_pct < 60)) return false;
        if (state.wardFilter === "gap" && !(waitTimeGapPct(metric.any_service_area_pct, metric.frequent_service_area_pct) >= 15)) return false;
        return outerBodyMatchesQuery(b, state.query);
      })
    : [];
  if (state.wardSort === "frequent") {
    outerBodies.sort((a, b) => getOuterBodyMetric(a).frequent_service_area_pct - getOuterBodyMetric(b).frequent_service_area_pct);
  } else if (state.wardSort === "gap") {
    outerBodies.sort((a, b) => {
      const ma = getOuterBodyMetric(a), mb = getOuterBodyMetric(b);
      return waitTimeGapPct(mb.any_service_area_pct, mb.frequent_service_area_pct) - waitTimeGapPct(ma.any_service_area_pct, ma.frequent_service_area_pct);
    });
  }

  state.lastMatchedWards = wards;
  state.lastMatchedOuterBodies = outerBodies;
  renderSearchStatus(wards, outerBodies);
  countEl.textContent = String(wards.length + outerBodies.length);
  wrap.innerHTML = "";

  const appendOuterCard = (b) => {
    const m = getOuterBodyMetric(b);
    const gap = waitTimeGapPct(m.any_service_area_pct, m.frequent_service_area_pct);
    const dotColor = colorForPct(m.frequent_service_area_pct);
    const grade = typeof wardAssessment === "function" ? wardAssessment(m.frequent_service_area_pct, gap) : { tier: "", tone: "" };
    const ringLabel = b.ring === "outer_cma"
      ? (ta ? "வெளி CMA" : "Outer CMA")
      : (ta ? "விரிவு மெட்ரோ" : "Extended Metro");
    const ringCls = b.ring === "outer_cma" ? "outer-cma" : "extended-metro";
    const tierHtml = grade.tier ? `<span class="ward-tier-badge ${grade.tone}">${grade.tier}</span>` : "";
    const locsList = (ta && b.localities_local?.length ? b.localities_local : b.localities || []).slice(0, 4);
    const locTags = locsList.map((loc) => `<span class="loc-tag">${escapeText(loc)}</span>`).join(" ");
    const locRow = locTags ? `<span class="item-locs">${locTags}</span>` : "";
    const titleName = ta && b.name_local ? b.name_local : b.name;
    const subName = ta ? b.name : (b.name_local || "");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ward-card outer-body-card" + (state.selectedOuterBodyId === b.id ? " active" : "");
    btn.style.setProperty("--ward-color", dotColor);
    btn.innerHTML = `<div class="ward-card-main"><div class="ward-card-title"><strong>${escapeText(titleName)}</strong><span class="ring-badge ${ringCls}">${escapeText(ringLabel)}</span>${tierHtml}</div>${subName ? `<span class="ward-card-zone">${escapeText(subName)} · ${Number(b.area_km2 || 0).toFixed(0)} ${ta ? "கி.மீ²" : "km²"}</span>` : ""}${locRow}<span class="item-sub">Any ${m.any_service_area_pct}% · Gap ${gap}%</span></div><div class="ward-card-pct">${m.frequent_service_area_pct}%<small>Freq</small></div>`;
    btn.onclick = () => {
      if (state.regionScope === "gcc") {
        state.regionScope = "metro";
        document.querySelectorAll("[data-region-scope]").forEach((n) => {
          n.setAttribute("aria-pressed", String(n.dataset.regionScope === "metro"));
        });
      }
      if (typeof selectOuterBody === "function") selectOuterBody(b);
      renderAll();
    };
    wrap.appendChild(btn);
  };

  const appendWardCard = (w) => {
    const m = getWardMetric(w);
    const gap = waitTimeGapPct(m.any_service_area_pct, m.frequent_service_area_pct);
    const dotColor = colorForPct(m.frequent_service_area_pct);
    const grade = typeof wardAssessment === "function"
      ? wardAssessment(m.frequent_service_area_pct, gap)
      : { tier: "", tone: "" };
    const tierHtml = grade.tier
      ? `<span class="ward-tier-badge ${grade.tone}">${grade.tier}</span>`
      : "";
    const curTags = (w.localities || [])
      .map((loc) => `<span class="loc-tag">${escapeText(loc)}</span>`);
    const fallbackTags = (!curTags.length ? (w.key_stops || []).slice(0, 2) : [])
      .map((st) => `<span class="loc-tag loc-tag-stop">${escapeText(st)}</span>`);
    const locTags = curTags.concat(fallbackTags).join(" ");
    const locRow = locTags ? `<span class="item-locs">${locTags}</span>` : "";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ward-card" + (state.selectedWardNo === w.ward_no ? " active" : "");
    btn.style.setProperty("--ward-color", dotColor);
    btn.innerHTML = `<div class="ward-card-main"><div class="ward-card-title"><strong>Ward ${w.ward_no}</strong><span class="ward-card-zone">${w.zone_name}</span>${tierHtml}</div>${locRow}<span class="item-sub">Any ${m.any_service_area_pct}% · Gap ${gap}%</span></div><div class="ward-card-pct">${m.frequent_service_area_pct}%<small>Freq</small></div>`;
    btn.onclick = () => {
      if (state.regionScope === "outer") {
        state.regionScope = "metro";
        document.querySelectorAll("[data-region-scope]").forEach((n) => {
          n.setAttribute("aria-pressed", String(n.dataset.regionScope === "metro"));
        });
      }
      selectWard(w);
      renderAll();
    };
    wrap.appendChild(btn);
  };

  if (state.regionScope === "outer" || (hasQ && outerBodies.length && !wards.length)) {
    outerBodies.forEach(appendOuterCard);
    wards.forEach(appendWardCard);
  } else {
    if (hasQ && outerBodies.length) outerBodies.forEach(appendOuterCard);
    wards.forEach(appendWardCard);
    if (!hasQ && outerBodies.length) outerBodies.forEach(appendOuterCard);
  }

  if (!wards.length && !outerBodies.length) wrap.textContent = "No areas match these filters.";
}

function selectWard(ward) {
  if (!ward) return;
  state.selectedOuterBodyId = null;
  state.selectedWardNo = ward.ward_no;
  renderWardInspector(ward);
  const m = getWardMetric(ward);
  const gap = waitTimeGapPct(m.any_service_area_pct, m.frequent_service_area_pct);
  document.getElementById("selected-detail").textContent =
    `Ward ${ward.ward_no} (${ward.zone_name}) · Area ${ward.area_km2} km² · Frequent (≥4/hr) ${m.frequent_service_area_pct}% · Any Transit ${m.any_service_area_pct}% · Frequent Transit Coverage Gap ${gap}%`;
  const briefBtn = document.getElementById("print-brief-btn");
  const inspector = document.getElementById("wardInspector");
  if (briefBtn) {
    const inspectorVisible = inspector && !inspector.hidden;
    briefBtn.style.display = inspectorVisible ? "none" : "inline-block";
    briefBtn.textContent = `Print Ward #${ward.ward_no} Brief`;
    briefBtn.onclick = () => openWardBrief(ward);
  }
}

function initLeafletMap() {
  if (leafMap || typeof window.L === "undefined") return;
  leafMap = window.L.map("leaflet-map", { preferCanvas: true, zoomControl: false }).setView([13.0827, 80.2707], 11);
  window.L.control.zoom({ position: "bottomright" }).addTo(leafMap);
  streetTiles = window.L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: "&copy; OpenStreetMap contributors (ODbL-1.0)",
  });
  satTiles = window.L.tileLayer(
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    {
      maxZoom: 19,
      attribution: "Tiles &copy; Esri, Maxar, Earthstar Geographics",
    }
  );
}

function renderMap() {
  if (typeof activePublicViewMode !== "undefined" && activePublicViewMode !== "2d") return;
  const svg = document.getElementById("ward-map");
  const leafEl = document.getElementById("leaflet-map");
  const wards = state.wardsData?.wards || [];
  if (!wards.length) return;

  const useLeaflet = state.basemap !== "svg" && typeof window.L !== "undefined";
  if (useLeaflet && leafEl) {
    leafEl.style.display = "block";
    svg.style.display = "none";
    initLeafletMap();
    if (leafMap.hasLayer(streetTiles)) leafMap.removeLayer(streetTiles);
    if (leafMap.hasLayer(satTiles)) leafMap.removeLayer(satTiles);
    if (cartoTiles) {leafMap.removeLayer(cartoTiles); cartoTiles=null;}
    if (state.basemap.startsWith("carto-")) {cartoTiles=makeCartoLayer(state.basemap); if(cartoTiles)cartoTiles.addTo(leafMap);else streetTiles.addTo(leafMap);}
    else if (state.basemap === "satellite") satTiles.addTo(leafMap);
    else streetTiles.addTo(leafMap);

    if (wardsGeoLayer) leafMap.removeLayer(wardsGeoLayer);
    if (presetsLayer) leafMap.removeLayer(presetsLayer);

    const satMode = state.basemap === "satellite";
    const fc = {
      type: "FeatureCollection",
      features: wards.map((w) => ({
        type: "Feature",
        properties: w,
        geometry: w.geometry,
      })),
    };
    const hasQuery = Boolean(state.query.trim());
    const outerFocus = state.regionScope === "outer";
    wardsGeoLayer = window.L.geoJSON(fc, {
      style: (f) => {
        const w = f.properties;
        const m = getWardMetric(w);
        const p2 = getPhase2WardDelta(w.ward_no);
        const displayFreq = p2 ? Number(m.frequent_service_area_pct || 0) + Number(p2.d_freq || 0) : Number(m.frequent_service_area_pct || 0);
        const isSel = state.selectedWardNo === w.ward_no;
        const isMatch = !hasQuery || wardMatchesQuery(w, state.query);
        if (outerFocus && !isSel && !(hasQuery && isMatch)) {
          return {
            color: satMode ? "#cbd5e1" : "#64748b",
            weight: 0.6,
            fillColor: colorForPct(displayFreq),
            fillOpacity: 0.08,
          };
        }
        return {
          color: isSel ? "#ffffff" : (hasQuery && isMatch) ? "#f8fafc" : satMode ? "#f8fafc" : "#1e293b",
          weight: isSel ? 2.6 : (hasQuery && isMatch) ? 1.7 : hasQuery ? 0.5 : 0.9,
          fillColor: colorForPct(displayFreq),
          fillOpacity: isSel ? 0.68 : (hasQuery && !isMatch) ? 0.10 : (hasQuery && isMatch) ? 0.50 : satMode ? 0.42 : 0.36,
        };
      },
      onEachFeature: (f, layer) => {
        const w = f.properties;
        const p2 = getPhase2WardDelta(w.ward_no);
        if (p2) {
          const m = getWardMetric(w);
          const bf = Number(m.frequent_service_area_pct || 0);
          const af = Math.min(100, bf + Number(p2.d_freq || 0));
          layer.bindTooltip(`<strong>Ward ${w.ward_no}</strong> · ${bf.toFixed(1)}% → ${af.toFixed(1)}% (+${Number(p2.d_freq || 0).toFixed(1)} pp · PROJECTED)`);
        }
        layer.on("click", () => {
          selectWard(w);
          renderWardsList();
          renderMap();
        });
      },
    }).addTo(leafMap);

    if (typeof renderMetroBodiesLayer === "function") {
      renderMetroBodiesLayer();
    }

    presetsLayer = window.L.layerGroup();
    (state.presetsData?.presets || []).forEach((p) => {
      window.L.circleMarker([p.center_wgs84[1], p.center_wgs84[0]], {
        radius: 5.5,
        color: "#0f172a",
        fillColor: "#f8fafc",
        fillOpacity: 0.95,
        weight: 1.8,
      })
        .bindTooltip(`${p.label} (${p.label_local || ""})`)
        .addTo(presetsLayer);
    });
    presetsLayer.addTo(leafMap);

    const fitActiveScope = () => {
      const grp = window.L.featureGroup();
      if (state.regionScope !== "outer" && wardsGeoLayer) grp.addLayer(wardsGeoLayer);
      if (state.regionScope !== "gcc" && typeof metroBodiesLayer !== "undefined" && metroBodiesLayer) {
        grp.addLayer(metroBodiesLayer);
      }
      const b = grp.getLayers().length ? grp.getBounds() : wardsGeoLayer?.getBounds();
      if (b && b.isValid()) leafMap.fitBounds(b, { padding: [14, 14] });
    };

    if (!leafMap._fitted) {
      fitActiveScope();
      leafMap._fitted = true;
    }
    leafMap.invalidateSize();
    setTimeout(() => {
      if (leafMap) {
        leafMap.invalidateSize();
        if (!leafMap._initialFitDone && !state.selectedWardNo && !state.selectedOuterBodyId) {
          fitActiveScope();
          leafMap._initialFitDone = true;
        }
      }
    }, 150);
    return;
  }

  if (leafEl) leafEl.style.display = "none";
  svg.style.display = "block";

  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  const ringPoints = [];
  for (const w of wards) {
    const geom = w.geometry;
    const rings = geom.type === "Polygon" ? [geom.coordinates[0]] : geom.coordinates.map((p) => p[0]);
    for (const ring of rings) {
      for (const [lon, lat] of ring) {
        if (lon < minX) minX = lon;
        if (lon > maxX) maxX = lon;
        if (lat < minY) minY = lat;
        if (lat > maxY) maxY = lat;
      }
    }
    ringPoints.push({ w, rings });
  }
  const pad = 24;
  const W = 800, H = 600;
  const spanX = Math.max(maxX - minX, 0.001);
  const spanY = Math.max(maxY - minY, 0.001);
  const scale = Math.min((W - 2 * pad) / spanX, (H - 2 * pad) / spanY);
  const proj = (lon, lat) => [
    pad + (lon - minX) * scale,
    H - pad - (lat - minY) * scale,
  ];

  const paths = ringPoints.map(({ w, rings }) => {
    const m = getWardMetric(w);
    const fill = colorForPct(m.frequent_service_area_pct);
    const isSel = state.selectedWardNo === w.ward_no;
    const d = rings
      .map((ring) =>
        ring
          .map(([lon, lat], idx) => {
            const [x, y] = proj(lon, lat);
            return `${idx === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
          })
          .join(" ") + " Z"
      )
      .join(" ");
    const gap = waitTimeGapPct(m.any_service_area_pct, m.frequent_service_area_pct);
    return `<path d="${d}" fill="${fill}" fill-opacity="${isSel ? 0.95 : 0.78}" stroke="${isSel ? "#ffffff" : "#0f172a"}" stroke-width="${isSel ? 2 : 0.7}" data-ward="${w.ward_no}"><title>Ward ${w.ward_no} (${w.zone_name}): Frequent (≥4/hr) ${m.frequent_service_area_pct}% · Any Transit ${m.any_service_area_pct}% · Frequent Transit Coverage Gap ${gap}%</title></path>`;
  });

  const presetDots = (state.presetsData?.presets || []).map((p) => {
    const [x, y] = proj(p.center_wgs84[0], p.center_wgs84[1]);
    return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4.5" fill="#f8fafc" stroke="#0f172a" stroke-width="1.5"><title>${p.label} (${p.label_local || ""})</title></circle>`;
  });

  svg.innerHTML = paths.join("") + presetDots.join("");
  svg.querySelectorAll("path[data-ward]").forEach((el) => {
    el.addEventListener("click", () => {
      const wno = Number(el.getAttribute("data-ward"));
      const ward = wards.find((w) => w.ward_no === wno);
      if (ward) {
        state.selectedWardNo = wno;
        const m = getWardMetric(ward);
        const gap = waitTimeGapPct(m.any_service_area_pct, m.frequent_service_area_pct);
        document.getElementById("selected-detail").textContent =
          `Ward ${ward.ward_no} (${ward.zone_name}) · Frequent (≥4/hr) ${m.frequent_service_area_pct}% · Any Transit ${m.any_service_area_pct}% · Frequent Transit Coverage Gap ${gap}%`;
        renderAll();
      }
    });
  });
}

function renderReceipts() {
  const el = document.getElementById("receipts-panel");
  const receipts = state.receiptsData?.receipts || [];
  const liveFeeds = state.receiptsData?.live_feeds || [];
  const attrs = state.receiptsData?.attributions || [];
  const liveHtml = liveFeeds.length
    ? "<br/><br/><strong>Live Open Feeds (browser-direct, real-time only):</strong><br/>" +
      liveFeeds.map((f) => `<code>${escapeText(f.name)}</code> — ${escapeText(f.scope || "")}`).join("<br/>")
    : "";
  const attrHtml = attrs.length
    ? `<br/><br/><strong>Map &amp; Context Attributions:</strong><br/>${attrs.map(escapeText).join("<br/>")}`
    : "";
  el.innerHTML =
    "<strong>Verified Public Source Receipts:</strong><br/>" +
    receipts
      .map(
        (r) =>
          `<code>${escapeText(r.source_key)}</code> (${escapeText(r.licence)}) · accepted=${r.row_count_accepted}, excluded=${r.row_count_excluded} · sha256=<code>${escapeText(String(r.sha256 || "").slice(0, 16))}…</code>`
      )
      .join("<br/>") +
    liveHtml +
    attrHtml;
}

function renderAll() {
  renderSummary();
  renderPresets();
  renderWardsList();
  renderMap();
  if (typeof refreshPublicOverlays === "function") refreshPublicOverlays();
  if (typeof refreshPublic3dTwin === "function") refreshPublic3dTwin();
  renderReceipts();
  const selected = state.wardsData?.wards.find((w) => w.ward_no === state.selectedWardNo);
  if (selected) selectWard(selected);
  else if (state.selectedOuterBodyId && typeof selectOuterBody === "function") {
    const selectedOuter = state.metroBodiesData?.bodies?.find((b) => b.id === state.selectedOuterBodyId);
    if (selectedOuter) selectOuterBody(selectedOuter);
  }
}

async function init() {
  const [wardsRes, presetsRes, receiptsRes, localitiesRes, metroRes] = await Promise.all([
    fetch("./data-public/wards_summary.json"),
    fetch("./data-public/presets.json"),
    fetch("./data-public/receipts.json"),
    fetch("./data-public/localities.json").catch(() => null),
    fetch("./data-public/metro_local_bodies.json").catch(() => null),
  ]);
  state.wardsData = await wardsRes.json();
  state.presetsData = await presetsRes.json();
  state.receiptsData = await receiptsRes.json();
  state.localitiesData = localitiesRes && localitiesRes.ok ? await localitiesRes.json() : null;
  state.metroBodiesData = metroRes && metroRes.ok ? await metroRes.json() : null;

  const winSel = document.getElementById("window-select");
  for (const w of state.wardsData.windows || []) {
    const opt = document.createElement("option");
    opt.value = w.window_id;
    opt.textContent = formatWindowLabel(w);
    winSel.appendChild(opt);
  }
  winSel.value = state.windowId;
  winSel.onchange = (e) => {
    state.windowId = e.target.value;
    renderAll();
    renderTransit();
  };

  const radSel = document.getElementById("radius-select");
  radSel.innerHTML = "";
  for (const r of state.wardsData.radii_metres || []) {
    const opt = document.createElement("option");
    opt.value = String(r);
    opt.textContent = walkRadiusLabel(r);
    radSel.appendChild(opt);
  }
  radSel.value = String(state.radiusM);
  radSel.onchange = (e) => {
    state.radiusM = Number(e.target.value);
    renderAll();
  };

  document.getElementById("basemap-select").onchange = (e) => {
    state.basemap = e.target.value;
    renderMap();
  };
  document.getElementById("cal-select").onchange = (e) => {
    state.calMode = e.target.value;
    renderAll();
    renderTransit();
  };

  const searchInp = document.getElementById("search-input");
  searchInp.oninput = (e) => {
    state.query = e.target.value;
    renderWardsList();
    renderMap();
  };
  searchInp.onkeydown = (e) => {
    if (e.key === "Enter") {
      const mOuter = Array.isArray(state.lastMatchedOuterBodies) ? state.lastMatchedOuterBodies : [];
      const mWards = Array.isArray(state.lastMatchedWards) ? state.lastMatchedWards : [];
      if (mOuter.length && (state.regionScope === "outer" || !mWards.length)) {
        e.preventDefault();
        if (typeof selectOuterBody === "function") selectOuterBody(mOuter[0]);
        renderWardsList();
        renderMap();
        fitMapToFeatures([], [mOuter[0]]);
        return;
      }
      if (mWards.length) {
        e.preventDefault();
        const topWard = mWards[0];
        selectWard(topWard);
        renderWardsList();
        renderMap();
        fitMapToFeatures([topWard], []);
      }
    }
  };

  setupPublicUI();
  renderAll();
  window._arugilCommute = initCommuteMode({
    getMap: () => leafMap,
    loadCatalog: loadTransitCatalog,
    loadLiveOps,
    getLiveOpsCache: () => liveOpsCache,
    getLang: () => civicLang,
    setCivicTab,
    focusLivePoint: (lat, lon) => {
      if (leafMap && Number.isFinite(lat) && Number.isFinite(lon)) {
        leafMap.setView([lat, lon], 16);
      }
      const bb = document.getElementById("liveBusesBtn");
      if (bb && bb.getAttribute("aria-pressed") !== "true") bb.click();
    },
    plotRouteStops: plotPublicStops,
    getLocalities: () => state.localitiesData?.localities || [],
    getWards: () => state.wardsData?.wards || [],
    getOuterBodies: () => state.metroBodiesData?.bodies || [],
    selectWardByNo: (wardNo) => {
      const w = (state.wardsData?.wards || []).find((x) => Number(x.ward_no) === Number(wardNo));
      if (w) {
        selectWard(w);
        renderWardsList();
        renderMap();
        fitMapToWards([w]);
      }
    },
    setWardLayerVisible: (visible) => {
      if (!leafMap) return;
      if (wardsGeoLayer) {
        if (visible && !leafMap.hasLayer(wardsGeoLayer)) wardsGeoLayer.addTo(leafMap);
        if (!visible && leafMap.hasLayer(wardsGeoLayer)) leafMap.removeLayer(wardsGeoLayer);
      }
      if (typeof metroBodiesLayer !== "undefined" && metroBodiesLayer) {
        if (visible && state.regionScope !== "gcc" && !leafMap.hasLayer(metroBodiesLayer)) metroBodiesLayer.addTo(leafMap);
        if (!visible && leafMap.hasLayer(metroBodiesLayer)) leafMap.removeLayer(metroBodiesLayer);
      }
      if (presetsLayer) {
        if (visible && !leafMap.hasLayer(presetsLayer)) presetsLayer.addTo(leafMap);
        if (!visible && leafMap.hasLayer(presetsLayer)) leafMap.removeLayer(presetsLayer);
      }
    },
  });
}

/*PUBLIC_UI*/
init().catch((err) => {
  console.error("Failed to initialize ASTER Public explorer:", err);
  document.getElementById("selected-detail").textContent="Unable to load public data. Reload or try again later.";
});
"""


def build_public_dist(
    qualified_dir: Path,
    dist_dir: Path,
    city_config_path: Path,
    presets_path: Path,
    sources_path: Path,
    localities_path: Path | None = None,
    worldpop_equity_path: Path | None = None,
    outer_cma_grid_path: Path | None = None,
    phase2_planned_path: Path | None = None,
    metro_local_bodies_path: Path | None = None,
    phase2_impact_path: Path | None = None,
) -> dict[str, Any]:
    """Build the static ASTER Public distribution and validate its boundary."""
    cfg = load_city_config(city_config_path)
    verified_sources = _verify_public_sources(sources_path)
    presets_data = json.loads(presets_path.read_text(encoding="utf-8"))

    if localities_path is None:
        candidate_localities = city_config_path.parent / "localities.json"
        if not candidate_localities.exists():
            candidate_localities = ROOT / "cities" / "chennai" / "localities.json"
        localities_path = candidate_localities

    localities_raw: dict[str, Any] | None = None
    if localities_path.exists():
        localities_raw = json.loads(localities_path.read_text(encoding="utf-8"))

    gtfs_receipt = json.loads((qualified_dir / "gtfs_receipt.json").read_text(encoding="utf-8"))
    wards_receipt = json.loads((qualified_dir / "wards_receipt.json").read_text(encoding="utf-8"))
    stops = json.loads((qualified_dir / "gtfs_stops.json").read_text(encoding="utf-8"))
    calendar_rows = json.loads((qualified_dir / "gtfs_calendar.json").read_text(encoding="utf-8"))
    departures_csv = qualified_dir / "gtfs_stop_departures.csv"
    wards_fc = json.loads((qualified_dir / "gcc_wards.geojson").read_text(encoding="utf-8"))

    cmrl_official_cal_path = qualified_dir / "cmrl_official_calendar.json"
    cmrl_official_dep_path = qualified_dir / "cmrl_official_departures.csv"
    cmrl_official_rcpt_path = qualified_dir / "cmrl_official_receipt.json"
    cmrl_official_receipt: dict[str, Any] | None = None
    active_calendar_rows = list(calendar_rows)
    active_supplements: list[Path] = []
    if cmrl_official_cal_path.exists() and cmrl_official_dep_path.exists():
        if "cmrl_official_headways" not in verified_sources:
            raise ValueError(
                "Public source cmrl_official_headways is not qualified for public edition in sources.json"
            )
        active_calendar_rows.extend(
            json.loads(cmrl_official_cal_path.read_text(encoding="utf-8"))
        )
        active_supplements.append(cmrl_official_dep_path)
        if cmrl_official_rcpt_path.exists():
            cmrl_official_receipt = json.loads(
                cmrl_official_rcpt_path.read_text(encoding="utf-8")
            )

    stop_window_all = compute_stop_window_departures(
        cfg, calendar_rows, departures_csv, include_expired_calendars=True
    )
    stop_window_active = compute_stop_window_departures(
        cfg,
        active_calendar_rows,
        departures_csv,
        include_expired_calendars=False,
        supplement_departures_paths=active_supplements or None,
    )

    screening_all = run_spatial_screening(
        cfg=cfg,
        stops=stops,
        stop_window_metrics=stop_window_all,
        admin_units_geojson=wards_fc,
        population_cells=None,
    )
    screening_active = run_spatial_screening(
        cfg=cfg,
        stops=stops,
        stop_window_metrics=stop_window_active,
        admin_units_geojson=wards_fc,
        population_cells=None,
    )

    # Index unit metrics by unit_id -> cal_mode -> window_id -> radius_m
    ward_metrics: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
    for mode_name, res in (
        ("all_including_expired", screening_all),
        ("active_only", screening_active),
    ):
        for row in res["unit_metrics"]:
            uid = row["unit_id"]
            ward_metrics.setdefault(uid, {}).setdefault(mode_name, {}).setdefault(
                row["window_id"], {}
            )[str(row["radius_m"])] = {
                "any_service_area_pct": row["any_service_area_pct"],
                "frequent_service_area_pct": row["frequent_service_area_pct"],
            }

    # Preserve area_km2 from screening_all
    area_by_uid = {
        row["unit_id"]: row["area_km2"] for row in screening_all["unit_metrics"]
    }

    localities_payload, localities_by_uid = _match_localities_to_wards(
        cfg=cfg,
        localities_raw=localities_raw,
        wards_fc=wards_fc,
    )
    key_stops_by_uid = _extract_key_stops_by_ward(
        wards_fc=wards_fc,
        stops=stops,
        stop_window_metrics=stop_window_all,
    )

    wards_out: list[dict[str, Any]] = []
    for feat in wards_fc.get("features", []):
        props = feat["properties"]
        uid = props["source_record_id"]
        matched_locs = localities_by_uid.get(uid, [])
        locality_labels = [
            f"{loc['name']} ({loc['name_local']})" if loc.get("name_local") else loc["name"]
            for loc in matched_locs
        ]
        key_stops = key_stops_by_uid.get(uid, [])
        localities_search = " ".join(
            [
                f"{loc['name']} {loc.get('name_local', '')} {loc['locality_id']}"
                for loc in matched_locs
            ]
            + key_stops
        ).strip()
        wards_out.append(
            {
                "unit_id": uid,
                "ward_no": int(props.get("ward_no", props.get("Ward_No"))),
                "zone_no": str(props.get("zone_no", props.get("Zone_No", ""))),
                "zone_name": str(props.get("zone_name", props.get("Zone_Name", ""))),
                "area_km2": area_by_uid.get(uid, 0.0),
                "centroid_wgs84": _polygon_centroid_wgs84(feat["geometry"]),
                "localities": locality_labels,
                "key_stops": key_stops,
                "localities_search": localities_search,
                "metrics": ward_metrics.get(uid, {}),
                "geometry": feat["geometry"],
            }
        )

    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    (dist_dir / ".vite").mkdir(parents=True, exist_ok=True)
    (dist_dir / "assets").mkdir(parents=True, exist_ok=True)
    (dist_dir / "data-public").mkdir(parents=True, exist_ok=True)

    (dist_dir / ".nojekyll").write_text("", encoding="utf-8")

    manifest = {
        "public/index.html": {
            "file": "assets/app.js",
            "src": "public/index.html",
            "isEntry": True,
        }
    }
    (dist_dir / ".vite" / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )

    display_name_local = cfg.raw.get("display_name_local", "சென்னை")
    studio3d_css_path = ROOT / "ui/studio3d.css"
    studio3d_css = studio3d_css_path.read_text(encoding="utf-8") if studio3d_css_path.is_file() else ""
    commute_css_path = ROOT / "ui/commute.css"
    commute_css = commute_css_path.read_text(encoding="utf-8") if commute_css_path.is_file() else ""

    # Copy V2.0 ES modules into dist-public/assets/modules/ and hash-bust all inter-module imports
    module_precache_urls: list[str] = []
    module_hashes: dict[str, str] = {}
    copied_modules: list[tuple[str, Path]] = []
    for mod_subdir in ("core", "commute", "signals"):
        src_mod_dir = ROOT / "ui" / mod_subdir
        if not src_mod_dir.is_dir():
            continue
        dst_mod_dir = dist_dir / "assets" / "modules" / mod_subdir
        dst_mod_dir.mkdir(parents=True, exist_ok=True)
        for src_mod in sorted(src_mod_dir.glob("*.js")):
            dst_mod = dst_mod_dir / src_mod.name
            shutil.copy2(src_mod, dst_mod)
            rel_mod = f"modules/{mod_subdir}/{src_mod.name}"
            copied_modules.append((rel_mod, dst_mod))

    # Pass 1: hash leaf modules (core/) first, then rewrite relative imports in all modules
    for rel_mod, dst_mod in copied_modules:
        module_hashes[rel_mod] = hashlib.sha256(dst_mod.read_bytes()).hexdigest()[:8]

    for rel_mod, dst_mod in copied_modules:
        text = dst_mod.read_text(encoding="utf-8")
        updated = text
        for target_rel, target_sha in module_hashes.items():
            target_name = Path(target_rel).name
            target_dir = Path(target_rel).parent.name
            for prefix in (f"./{target_name}", f"../{target_dir}/{target_name}"):
                updated = updated.replace(f'"{prefix}"', f'"{prefix}?v={target_sha}"')
                updated = updated.replace(f"'{prefix}'", f"'{prefix}?v={target_sha}'")
        if updated != text:
            dst_mod.write_text(updated, encoding="utf-8")
            module_hashes[rel_mod] = hashlib.sha256(dst_mod.read_bytes()).hexdigest()[:8]
        module_precache_urls.append(f"./assets/{rel_mod}?v={module_hashes[rel_mod]}")

    bus_cal_path = ROOT / "ui/bus_calibration.js"
    bus_cal_js = (bus_cal_path.read_text(encoding="utf-8") + "\n") if bus_cal_path.is_file() else ""
    ui_js = bus_cal_js + (ROOT / "ui/shared.js").read_text(encoding="utf-8") + (ROOT / "ui/public.js").read_text(encoding="utf-8")
    ui_js = ui_js.replace("/*BASEMAP_CONFIG*/", "const CARTO_KEY = " + json.dumps(os.environ.get("ASTER_CARTO_BASEMAP_KEY", "")) + ";")
    app_js_text = _render_app_js().replace("/*PUBLIC_UI*/", ui_js)
    commute_view_sha = module_hashes.get("modules/commute/commute_view.js")
    if commute_view_sha:
        app_js_text = app_js_text.replace(
            './modules/commute/commute_view.js"',
            f'./modules/commute/commute_view.js?v={commute_view_sha}"',
        )
    (dist_dir / "assets" / "app.js").write_text(app_js_text, encoding="utf-8")
    asset_hashes: dict[str, str] = {
        "app.js": hashlib.sha256(app_js_text.encode("utf-8")).hexdigest()[:8],
    }
    for asset_name in ("map3d.js", "hub3d.js"):
        src_asset = ROOT / "ui" / asset_name
        if src_asset.is_file():
            dst_asset = dist_dir / "assets" / asset_name
            shutil.copy2(src_asset, dst_asset)
            asset_hashes[asset_name] = hashlib.sha256(dst_asset.read_bytes()).hexdigest()[:8]

    icon_svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <defs>
    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0f172a"/>
      <stop offset="100%" stop-color="#0369a1"/>
    </linearGradient>
  </defs>
  <rect width="128" height="128" rx="28" fill="url(#bg)"/>
  <circle cx="64" cy="54" r="24" fill="none" stroke="#38bdf8" stroke-width="6"/>
  <path d="M64 26v56M36 54h56" stroke="#34d399" stroke-width="5" stroke-linecap="round"/>
  <circle cx="64" cy="54" r="8" fill="#fbbf24"/>
  <text x="64" y="106" text-anchor="middle" font-family="system-ui,-apple-system,sans-serif" font-size="18" font-weight="800" fill="#f8fafc">ARUGIL</text>
</svg>
"""
    (dist_dir / "assets" / "icon.svg").write_text(icon_svg, encoding="utf-8")
    asset_hashes["icon.svg"] = hashlib.sha256(icon_svg.encode("utf-8")).hexdigest()[:8]
    for png_name, px in (
        ("apple-touch-icon.png", 180),
        ("icon-192.png", 192),
        ("icon-512.png", 512),
    ):
        png_bytes = render_aster_icon_png(px)
        (dist_dir / "assets" / png_name).write_bytes(png_bytes)
        asset_hashes[png_name] = hashlib.sha256(png_bytes).hexdigest()[:8]

    og_bytes = render_og_preview_png(wards_out)
    (dist_dir / "assets" / "og-preview.png").write_bytes(og_bytes)
    asset_hashes["og-preview.png"] = hashlib.sha256(og_bytes).hexdigest()[:8]

    pwa_manifest = {
        "name": f"Arugil (அருகில்) · {cfg.display_name} ({display_name_local})",
        "short_name": "Arugil",
        "description": "Arugil (அருகில்) — Walk-access scores, live road-calibrated MTC buses, and multi-modal trip explorer across Chennai Metro Region (200 GCC wards + 12 outer municipalities). Powered by ASTER.",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#0f172a",
        "theme_color": "#0f172a",
        "icons": [
            {
                "src": "./icon-192.png",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": "./icon-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any maskable",
            },
            {
                "src": "./icon.svg",
                "sizes": "any",
                "type": "image/svg+xml",
                "purpose": "any maskable",
            },
        ],
    }
    manifest_text = json.dumps(pwa_manifest, indent=2, ensure_ascii=False) + "\n"
    (dist_dir / "assets" / "manifest.webmanifest").write_text(manifest_text, encoding="utf-8")
    asset_hashes["manifest.webmanifest"] = hashlib.sha256(manifest_text.encode("utf-8")).hexdigest()[:8]

    index_html = _render_index_html(cfg.display_name, display_name_local).replace(
        "</style>",
        (ROOT / "ui/shared.css").read_text(encoding="utf-8")
        + (ROOT / "ui/public.css").read_text(encoding="utf-8")
        + commute_css
        + studio3d_css
        + "</style>",
        1,
    )
    for asset_name, short_sha in asset_hashes.items():
        index_html = index_html.replace(f"./assets/{asset_name}", f"./assets/{asset_name}?v={short_sha}")
    raw_site_url = (
        os.environ.get("ASTER_PUBLIC_SITE_URL")
        or os.environ.get("VERCEL_PROJECT_PRODUCTION_URL")
        or os.environ.get("VERCEL_URL")
        or ""
    ).strip().rstrip("/")
    if raw_site_url:
        base_url = raw_site_url if raw_site_url.startswith(("http://", "https://")) else f"https://{raw_site_url}"
        og_image_url = f"{base_url}/assets/og-preview.png?v={asset_hashes['og-preview.png']}"
    else:
        og_image_url = f"./assets/og-preview.png?v={asset_hashes['og-preview.png']}"
    index_html = index_html.replace("__OG_IMAGE_URL__", og_image_url)
    (dist_dir / "index.html").write_text(index_html, encoding="utf-8")

    transit_catalog = build_transit_catalog(qualified_dir)
    for stop in transit_catalog["stops"]:
        stop["windows"] = {
            mode: {win: metric["operators"] for win, metric in metrics.get(stop["id"], {}).items() if metric["departures"] > 0}
            for mode, metrics in (("all_including_expired", stop_window_all), ("active_only", stop_window_active))
        }
    compact_catalog = compact_transit_catalog(transit_catalog)
    (dist_dir / "data-public" / "transit_catalog.json").write_text(
        json.dumps(compact_catalog, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    transfer_graph = build_transfer_graph(
        transit_catalog["stops"],
        max_transfer_m=400,
        max_neighbors_per_stop=8,
        city_id=cfg.city_id,
    )
    (dist_dir / "data-public" / "transfer_graph.json").write_text(
        json.dumps(transfer_graph, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    hub_guides_src = city_config_path.parent / "hub_interchanges.json"
    if hub_guides_src.is_file():
        hub_guides_payload = json.loads(hub_guides_src.read_text(encoding="utf-8"))
    else:
        hub_guides_payload = {
            "schema_version": "arugil-hub-interchanges/v1",
            "city_id": cfg.city_id,
            "hubs": [],
        }
    (dist_dir / "data-public" / "hub_interchanges.json").write_text(
        json.dumps(hub_guides_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    archive_src = ROOT / "data" / "public_archive" / "chennai_reliability_archive.json"
    archive_dst = dist_dir / "data-public" / "reliability_archive.json"
    if archive_src.is_file():
        shutil.copy2(archive_src, archive_dst)
    else:
        archive_dst.write_text(json.dumps(empty_archive(), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    gtfs_rcpt_inner = gtfs_receipt.get("receipt", gtfs_receipt)
    wards_rcpt_inner = wards_receipt.get("receipt", wards_receipt)
    cmrl_rcpt_sha = (
        cmrl_official_receipt.get("receipt", cmrl_official_receipt).get("sha256")
        if cmrl_official_receipt is not None
        else None
    )

    worldpop_equity: dict[str, Any] | None = None
    if (
        "worldpop_india_100m" in verified_sources
        and worldpop_equity_path is not None
        and worldpop_equity_path.is_file()
    ):
        try:
            candidate_wp = json.loads(worldpop_equity_path.read_text(encoding="utf-8"))
        except Exception:
            candidate_wp = None
        if isinstance(candidate_wp, dict):
            bound = candidate_wp.get("bound_receipts") or {}
            wp_sha = verified_sources["worldpop_india_100m"].get("verified_sha256")
            if (
                bound.get("gtfs_sha256") == gtfs_rcpt_inner.get("sha256")
                and bound.get("wards_sha256") == wards_rcpt_inner.get("sha256")
                and bound.get("worldpop_sha256") == wp_sha
                and (
                    bound.get("cmrl_official_sha256") is None
                    or bound.get("cmrl_official_sha256") == cmrl_rcpt_sha
                )
            ):
                worldpop_equity = candidate_wp

    if worldpop_equity is not None:
        wp_wards = worldpop_equity.get("wards") or {}
        wp_city = worldpop_equity.get("city_summary") or {}
        for w_out in wards_out:
            wp_w = wp_wards.get(w_out["unit_id"])
            if not wp_w:
                continue
            w_out["population_modelled"] = wp_w.get("population_modelled")
            wp_m = wp_w.get("metrics") or {}
            for mode_name, win_map in w_out["metrics"].items():
                for win_id, rad_map in win_map.items():
                    for rad_str, cell in rad_map.items():
                        pop_cell = wp_m.get(mode_name, {}).get(win_id, {}).get(rad_str)
                        if pop_cell:
                            cell["any_service_pop_pct"] = pop_cell.get("any_service_pop_pct")
                            cell["frequent_service_pop_pct"] = pop_cell.get("frequent_service_pop_pct")
        for mode_name, summary_rows in (
            ("all_including_expired", screening_all["city_summary"]),
            ("active_only", screening_active["city_summary"]),
        ):
            for s_row in summary_rows:
                wp_c = wp_city.get(mode_name, {}).get(s_row["window_id"], {}).get(str(s_row["radius_m"]))
                if wp_c:
                    s_row["population_any_pct"] = wp_c.get("any_service_pop_pct")
                    s_row["population_frequent_pct"] = wp_c.get("frequent_service_pop_pct")
                    s_row["pop_any_pct"] = wp_c.get("any_service_pop_pct")
                    s_row["pop_frequent_pct"] = wp_c.get("frequent_service_pop_pct")
                    s_row["total_population_modelled"] = wp_c.get("total_population_modelled")

    wards_summary_payload = {
        "schema_version": "aster-public-wards/v1",
        "city_id": cfg.city_id,
        "display_name": cfg.display_name,
        "display_name_local": display_name_local,
        "display_epsg": cfg.crs.display_epsg,
        "metric_epsg": cfg.crs.metric_epsg,
        "radii_metres": list(cfg.radii_metres),
        "windows": cfg.raw["screening_defaults"]["windows"],
        "disclosure": (
            "Metrics reflect scheduled static GTFS service only, not real-time observed "
            "vehicle positions. Spatial calculations use EPSG:32644 and are displayed in EPSG:4326."
        ),
        "city_summary": {
            "all_including_expired": screening_all["city_summary"],
            "active_only": screening_active["city_summary"],
        },
        "wards": wards_out,
    }
    if worldpop_equity is not None:
        wards_summary_payload["worldpop_disclosure"] = worldpop_equity.get("disclosure")
    (dist_dir / "data-public" / "wards_summary.json").write_text(
        json.dumps(wards_summary_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    (dist_dir / "data-public" / "presets.json").write_text(
        json.dumps(presets_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    (dist_dir / "data-public" / "localities.json").write_text(
        json.dumps(localities_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    qualified_sources_used = list(ALLOWED_PUBLIC_SOURCE_KEYS)
    receipt_items: list[dict[str, Any]] = [
        {
            **gtfs_rcpt_inner,
            "source_name": verified_sources["chennai_unified_gtfs"]["name"],
            "expired_calendars": gtfs_receipt.get("expired_calendars", []),
        },
        {
            **wards_rcpt_inner,
            "source_name": verified_sources["gcc_wards_200"]["name"],
            "accepted_wards": wards_receipt.get("accepted_wards"),
        },
    ]
    if cmrl_official_receipt is not None:
        qualified_sources_used.append("cmrl_official_headways")
        cmrl_rcpt_inner = cmrl_official_receipt.get("receipt", cmrl_official_receipt)
        receipt_items.append(
            {
                **cmrl_rcpt_inner,
                "source_name": verified_sources["cmrl_official_headways"]["name"],
                "valid_start_date": cmrl_official_receipt.get("valid_start_date"),
                "valid_end_date": cmrl_official_receipt.get("valid_end_date"),
                "stops_covered": cmrl_official_receipt.get("stops_covered"),
            }
        )
    if worldpop_equity is not None:
        qualified_sources_used.append("worldpop_india_100m")
        wp_rcpt_inner = worldpop_equity.get("receipt") or {}
        receipt_items.append(
            {
                **wp_rcpt_inner,
                "source_name": verified_sources["worldpop_india_100m"]["name"],
                "gcc_200_wards_modelled_population_2025": worldpop_equity.get(
                    "gcc_200_wards_modelled_population_2025"
                ),
                "gcc_census_2011_baseline": worldpop_equity.get(
                    "gcc_census_2011_baseline"
                ),
                "disclosure": worldpop_equity.get("disclosure"),
            }
        )

    if outer_cma_grid_path is not None and outer_cma_grid_path.is_file():
        try:
            outer_cma_doc = json.loads(outer_cma_grid_path.read_text(encoding="utf-8"))
        except Exception:
            outer_cma_doc = None
        if isinstance(outer_cma_doc, dict):
            ob = outer_cma_doc.get("bound_receipts") or {}
            if (
                ob.get("gtfs_sha256") == gtfs_rcpt_inner.get("sha256")
                and ob.get("wards_sha256") == wards_rcpt_inner.get("sha256")
            ):
                (dist_dir / "data-public" / "outer_cma_grid.json").write_text(
                    json.dumps(outer_cma_doc, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8",
                )

    if (
        "cmrl_phase2_planned" in verified_sources
        and phase2_planned_path is not None
        and phase2_planned_path.is_file()
    ):
        p2_sha = sha256_file(phase2_planned_path)
        p2_meta = verified_sources["cmrl_phase2_planned"]
        if p2_sha == p2_meta.get("verified_sha256"):
            p2_raw = json.loads(phase2_planned_path.read_text(encoding="utf-8"))
            p2_stations = p2_raw.get("stations") or []
            for st in p2_stations:
                if (
                    st.get("lifecycle") != "planned_under_construction"
                    or st.get("original_status") != "planned_under_construction"
                ):
                    raise ValueError(
                        f"Planned Phase 2 station {st.get('station_id')} must have lifecycle='planned_under_construction'"
                    )
            planned_payload = {
                "schema_version": "aster-public-planned-metro/v1",
                "city_id": cfg.city_id,
                "operator_id": "CMRL_P2",
                "lifecycle": "planned_under_construction",
                "exclude_from_operating_metrics": True,
                "disclosure": p2_raw.get(
                    "disclosure",
                    "PLANNED / UNDER-CONSTRUCTION ASSETS ONLY: Excluded from operating transit coverage.",
                ),
                "corridors": p2_raw.get("corridors") or [],
                "stations": p2_stations,
            }
            (dist_dir / "data-public" / "planned_metro.json").write_text(
                json.dumps(planned_payload, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            qualified_sources_used.append("cmrl_phase2_planned")
            receipt_items.append(
                {
                    "source_key": "cmrl_phase2_planned",
                    "source_name": p2_meta["name"],
                    "sha256": p2_sha,
                    "licence": p2_meta["licence"],
                    "row_count_input": len(p2_stations),
                    "row_count_accepted": len(p2_stations),
                    "row_count_excluded": 0,
                    "lifecycle": "planned_under_construction",
                    "exclude_from_operating_metrics": True,
                }
            )
            if phase2_impact_path is not None and phase2_impact_path.is_file():
                try:
                    p2_imp = json.loads(phase2_impact_path.read_text(encoding="utf-8"))
                except Exception:
                    p2_imp = None
                if isinstance(p2_imp, dict) and p2_imp.get("exclude_from_operating_metrics") is True:
                    ib = p2_imp.get("bound_receipts") or {}
                    if (
                        ib.get("gtfs_sha256") == gtfs_rcpt_inner.get("sha256")
                        and ib.get("wards_sha256") == wards_rcpt_inner.get("sha256")
                        and ib.get("cmrl_phase2_sha256") == p2_sha
                    ):
                        (dist_dir / "data-public" / "phase2_impact.json").write_text(
                            json.dumps(p2_imp, ensure_ascii=False, separators=(",", ":")),
                            encoding="utf-8",
                        )

    has_metro_bodies = False
    if (
        "osm_chennai_metro_boundaries" in verified_sources
        and metro_local_bodies_path is not None
        and metro_local_bodies_path.is_file()
    ):
        try:
            mb_doc = json.loads(metro_local_bodies_path.read_text(encoding="utf-8"))
        except Exception:
            mb_doc = None
        if isinstance(mb_doc, dict):
            mb_bound = mb_doc.get("bound_receipts") or {}
            mb_meta = verified_sources["osm_chennai_metro_boundaries"]
            if (
                mb_bound.get("gtfs_sha256") == gtfs_rcpt_inner.get("sha256")
                and mb_bound.get("wards_sha256") == wards_rcpt_inner.get("sha256")
                and (
                    not mb_meta.get("verified_sha256")
                    or mb_bound.get("osm_metro_sha256") == mb_meta.get("verified_sha256")
                )
            ):
                (dist_dir / "data-public" / "metro_local_bodies.json").write_text(
                    json.dumps(mb_doc, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8",
                )
                has_metro_bodies = True
                qualified_sources_used.append("osm_chennai_metro_boundaries")
                mb_bodies = mb_doc.get("bodies") or []
                receipt_items.append(
                    {
                        "source_key": "osm_chennai_metro_boundaries",
                        "source_name": mb_meta["name"],
                        "sha256": mb_bound.get("osm_metro_sha256") or mb_meta.get("verified_sha256"),
                        "licence": mb_meta["licence"],
                        "row_count_input": len(mb_bodies),
                        "row_count_accepted": len(mb_bodies),
                        "row_count_excluded": 0,
                    }
                )

    receipts_payload = {
        "schema_version": "aster-public-receipts/v1",
        "city_id": cfg.city_id,
        "qualified_sources": qualified_sources_used,
        "receipts": receipt_items,
        "live_feeds": [
            {
                "name": "Reclaim City Open Traffic & MTC GTFS-RT",
                "endpoints": [
                    "https://api.reclaim.city/traffic/v1/chennai",
                    "https://maps.reclaim.city/mapsv2/rt/vehicle_positions.json",
                    "https://maps.reclaim.city/mapsv2/rt/trip_updates.json",
                ],
                "scope": "Browser-direct live MTC bus positions, next-stop ETAs, road speeds, and @ChennaiTraffic alerts",
                "disclosure": "Real-time observed feeds kept distinct from scheduled static GTFS walk-access scores.",
            },
            {
                "name": "Reclaim Chennai Police Geo Lookup & Open-Meteo",
                "endpoints": [
                    "https://api.reclaimchennai.city/geo/api/lookup",
                    "https://api.open-meteo.com/v1/forecast",
                    "https://air-quality-api.open-meteo.com/v1/air-quality",
                ],
                "licence": "CC-BY-4.0 (Open-Meteo)",
                "scope": "Ward-level Traffic/L&O police jurisdiction and live air/weather context",
            },
        ],
        "attributions": [
            "© OpenStreetMap contributors (ODbL-1.0) — https://www.openstreetmap.org/copyright",
            "Esri, Maxar, Earthstar Geographics (Satellite basemap option)",
        ],
    }
    (dist_dir / "data-public" / "receipts.json").write_text(
        json.dumps(receipts_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    release_validation = {
        "schema_version": "aster-release-validation/v1",
        "edition": "ASTER_PUBLIC",
        "city_id": cfg.city_id,
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "display_epsg": cfg.crs.display_epsg,
        "metric_epsg": cfg.crs.metric_epsg,
        "qualified_sources": qualified_sources_used,
        "wards_count": len(wards_out),
        "presets_count": len(presets_data.get("presets", [])),
        "localities_count": len(localities_payload["localities"]),
        "boundary_check_passed": True,
    }
    (dist_dir / "release-validation.json").write_text(
        json.dumps(release_validation, indent=2), encoding="utf-8"
    )

    wards_sha = hashlib.sha256((dist_dir / "data-public" / "wards_summary.json").read_bytes()).hexdigest()[:8]
    sw_version = hashlib.sha256(f"{asset_hashes['app.js']}:{wards_sha}".encode("utf-8")).hexdigest()[:10]
    precache_urls = [
        "./",
        "./index.html",
        f"./assets/app.js?v={asset_hashes['app.js']}",
        f"./assets/manifest.webmanifest?v={asset_hashes['manifest.webmanifest']}",
        *module_precache_urls,
        "./data-public/wards_summary.json",
        "./data-public/presets.json",
        "./data-public/localities.json",
        "./data-public/receipts.json",
        "./data-public/transfer_graph.json",
        "./data-public/hub_interchanges.json",
    ]
    if has_metro_bodies:
        precache_urls.append("./data-public/metro_local_bodies.json")
    (dist_dir / "sw.js").write_text(
        render_service_worker_js(sw_version, precache_urls),
        encoding="utf-8",
    )

    # Fail closed if any Lab module, marker, or non-allowlisted file leaked.
    check_public_build(dist_dir)

    return {
        "dist_dir": str(dist_dir),
        "city_id": cfg.city_id,
        "wards_count": len(wards_out),
        "presets_count": len(presets_data.get("presets", [])),
        "localities_count": len(localities_payload["localities"]),
        "qualified_sources": qualified_sources_used,
        "boundary_check_passed": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build ASTER Public static distribution in dist-public/"
    )
    parser.add_argument(
        "--qualified-dir",
        type=Path,
        default=ROOT / "data" / "qualified",
    )
    parser.add_argument(
        "--dist-dir",
        type=Path,
        default=ROOT / "dist-public",
    )
    parser.add_argument(
        "--city-config",
        type=Path,
        default=ROOT / "cities" / "chennai" / "city.config.json",
    )
    parser.add_argument(
        "--presets",
        type=Path,
        default=ROOT / "cities" / "chennai" / "presets.json",
    )
    parser.add_argument(
        "--sources",
        type=Path,
        default=ROOT / "cities" / "chennai" / "sources.json",
    )
    parser.add_argument(
        "--localities",
        type=Path,
        default=ROOT / "cities" / "chennai" / "localities.json",
    )
    parser.add_argument(
        "--worldpop-equity",
        type=Path,
        default=ROOT / "data" / "public_archive" / "chennai_worldpop_ward_equity.json",
    )
    parser.add_argument(
        "--outer-cma-grid",
        type=Path,
        default=ROOT / "data" / "public_archive" / "chennai_outer_cma_grid.json",
    )
    parser.add_argument(
        "--phase2-planned",
        type=Path,
        default=ROOT / "cities" / "chennai" / "cmrl_phase2_planned.json",
    )
    parser.add_argument(
        "--metro-local-bodies",
        type=Path,
        default=ROOT / "data" / "public_archive" / "chennai_metro_local_bodies.json",
    )
    parser.add_argument(
        "--phase2-impact",
        type=Path,
        default=ROOT / "data" / "public_archive" / "chennai_phase2_impact.json",
    )
    args = parser.parse_args()
    summary = build_public_dist(
        qualified_dir=args.qualified_dir,
        dist_dir=args.dist_dir,
        city_config_path=args.city_config,
        presets_path=args.presets,
        sources_path=args.sources,
        localities_path=args.localities,
        worldpop_equity_path=args.worldpop_equity,
        outer_cma_grid_path=args.outer_cma_grid,
        phase2_planned_path=args.phase2_planned,
        metro_local_bodies_path=args.metro_local_bodies,
        phase2_impact_path=args.phase2_impact,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
