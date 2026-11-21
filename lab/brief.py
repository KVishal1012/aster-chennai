"""Generate printable HTML + JSON Ward Transit Briefs from the ASTER Lab DuckDB snapshot."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import sys
from typing import Any

import duckdb
from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.ops import transform as shapely_transform

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lab.field_notes import list_notes, render_notes_html

WINDOW_ORDER = [
    ("weekday_am", "Weekday AM (07–09)"),
    ("weekday_pm", "Weekday PM (17–19)"),
    ("saturday_midday", "Saturday Midday (12–14)"),
    ("late_evening", "Late Evening (21–23)"),
]
RADII_ORDER = [400, 800, 1600]


def _fmt_pct(val: float | None) -> str:
    return "—" if val is None else f"{val:.1f}%"


def build_ward_brief_data(
    db_path: Path,
    ward_no: int,
    top_stops_limit: int = 15,
) -> dict[str, Any]:
    """Query the Lab DuckDB snapshot and assemble a structured Ward Transit Brief."""
    if not db_path.exists():
        raise FileNotFoundError(f"DuckDB snapshot not found: {db_path}")

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        meta_row = con.execute(
            "SELECT city_id, metric_epsg, built_at_utc, edition, worldpop_attached FROM snapshot_meta LIMIT 1"
        ).fetchone()
        if not meta_row:
            raise ValueError("snapshot_meta table is empty")
        meta = {
            "city_id": meta_row[0],
            "metric_epsg": meta_row[1],
            "built_at_utc": meta_row[2],
            "edition": meta_row[3],
            "worldpop_attached": bool(meta_row[4]),
        }

        ward_row = con.execute(
            """
            SELECT unit_id, ward_no, zone_no, zone_name, area_km2, geometry_provenance, geometry_json
            FROM wards
            WHERE ward_no = ?
            """,
            [ward_no],
        ).fetchone()
        if not ward_row:
            raise ValueError(f"Ward {ward_no} not found in {db_path}")

        unit_id, w_no, zone_no, zone_name, area_km2, geom_prov, geom_json = ward_row

        # Fetch ward metrics across all modes, windows, and radii
        wm_rows = con.execute(
            """
            SELECT calendar_mode, window_id, radius_m, area_km2,
                   any_service_area_pct, frequent_service_area_pct,
                   population_modelled, any_service_pop_pct, frequent_service_pop_pct
            FROM screening_ward_metrics
            WHERE ward_no = ?
            ORDER BY calendar_mode, window_id, radius_m
            """,
            [ward_no],
        ).fetchall()

        coverage_by_mode: dict[str, dict[str, dict[int, dict[str, Any]]]] = {
            "all_including_expired": {},
            "active_only": {},
        }
        population_modelled = 0.0
        for r in wm_rows:
            mode, win_id, rad_m = r[0], r[1], int(r[2])
            if r[6] is not None:
                population_modelled = float(r[6])
            coverage_by_mode.setdefault(mode, {}).setdefault(win_id, {})[rad_m] = {
                "any_service_area_pct": r[4],
                "frequent_service_area_pct": r[5],
                "population_modelled": r[6],
                "any_service_pop_pct": r[7],
                "frequent_service_pop_pct": r[8],
            }

        # Expired calendars disclosure
        exp_rows = con.execute(
            "SELECT service_id, start_date, end_date FROM expired_calendars ORDER BY service_id"
        ).fetchall()
        expired_calendars = [
            {"service_id": r[0], "start_date": r[1], "end_date": r[2]} for r in exp_rows
        ]

        # City summary context
        city_rows = con.execute(
            """
            SELECT calendar_mode, window_id, window_label, radius_m,
                   active_stops_count, frequent_stops_count,
                   admin_area_any_pct, admin_area_frequent_pct,
                   population_any_pct, population_frequent_pct
            FROM screening_city_summary
            ORDER BY calendar_mode, window_id, radius_m
            """
        ).fetchall()
        city_summary = [
            {
                "calendar_mode": r[0],
                "window_id": r[1],
                "window_label": r[2],
                "radius_m": int(r[3]),
                "active_stops_count": int(r[4]),
                "frequent_stops_count": int(r[5]),
                "admin_area_any_pct": r[6],
                "admin_area_frequent_pct": r[7],
                "population_any_pct": r[8],
                "population_frequent_pct": r[9],
            }
            for r in city_rows
        ]

        # Operator summary context (if table exists)
        tables = {
            t[0]
            for t in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
            ).fetchall()
        }
        has_field_notes_table = "rwa_field_notes" in tables
        operator_summary: list[dict[str, Any]] = []
        if "screening_operator_summary" in tables:
            op_rows = con.execute(
                """
                SELECT calendar_mode, operator_id, window_id, window_label, radius_m,
                       active_stops_count, frequent_stops_count,
                       admin_area_any_pct, admin_area_frequent_pct,
                       population_any_pct, population_frequent_pct
                FROM screening_operator_summary
                ORDER BY calendar_mode, window_id, radius_m, operator_id
                """
            ).fetchall()
            operator_summary = [
                {
                    "calendar_mode": r[0],
                    "operator_id": r[1],
                    "window_id": r[2],
                    "window_label": r[3],
                    "radius_m": int(r[4]),
                    "active_stops_count": int(r[5]),
                    "frequent_stops_count": int(r[6]),
                    "admin_area_any_pct": r[7],
                    "admin_area_frequent_pct": r[8],
                    "population_any_pct": r[9],
                    "population_frequent_pct": r[10],
                }
                for r in op_rows
            ]

        # Compute nearest & top stops in metric CRS
        transformer = Transformer.from_crs("EPSG:4326", meta["metric_epsg"], always_xy=True)
        ward_geom_m = shapely_transform(transformer.transform, shape(json.loads(geom_json)))
        ward_centroid_m = ward_geom_m.centroid

        stop_rows = con.execute(
            """
            SELECT stop_id, stop_name, operator_id, stop_lat, stop_lon,
                   x_metric, y_metric, weekday_am_dep, weekday_pm_dep,
                   saturday_midday_dep, late_evening_dep, weekday_am_frequent
            FROM stops
            """
        ).fetchall()
    finally:
        con.close()

    enriched_stops: list[dict[str, Any]] = []
    for r in stop_rows:
        pt = Point(float(r[5]), float(r[6]))
        dist_ward = round(float(ward_geom_m.distance(pt)), 1)
        dist_cent = round(float(ward_centroid_m.distance(pt)), 1)
        enriched_stops.append(
            {
                "stop_id": r[0],
                "stop_name": r[1],
                "operator_id": r[2],
                "stop_lat": float(r[3]),
                "stop_lon": float(r[4]),
                "distance_to_ward_m": dist_ward,
                "centroid_distance_m": dist_cent,
                "in_ward": dist_ward == 0.0,
                "weekday_am_dep": int(r[7]),
                "weekday_pm_dep": int(r[8]),
                "saturday_midday_dep": int(r[9]),
                "late_evening_dep": int(r[10]),
                "weekday_am_frequent": bool(r[11]),
            }
        )

    nearest_stops = sorted(
        enriched_stops,
        key=lambda s: (s["distance_to_ward_m"], s["centroid_distance_m"], -s["weekday_am_dep"]),
    )[:top_stops_limit]

    within_1600 = [s for s in enriched_stops if s["distance_to_ward_m"] <= 1600.0]
    top_stops_pool = within_1600 if within_1600 else nearest_stops
    top_stops = sorted(
        top_stops_pool,
        key=lambda s: (-s["weekday_am_dep"], s["distance_to_ward_m"], s["centroid_distance_m"]),
    )[:top_stops_limit]

    # Compute active vs expired calendar delta for this ward
    calendar_deltas: list[dict[str, Any]] = []
    for win_id, win_label in WINDOW_ORDER:
        for rad_m in RADII_ORDER:
            all_m = coverage_by_mode.get("all_including_expired", {}).get(win_id, {}).get(rad_m)
            act_m = coverage_by_mode.get("active_only", {}).get(win_id, {}).get(rad_m)
            if all_m and act_m:
                d_any = round(all_m["any_service_area_pct"] - act_m["any_service_area_pct"], 2)
                d_freq = round(
                    all_m["frequent_service_area_pct"] - act_m["frequent_service_area_pct"], 2
                )
                if d_any != 0.0 or d_freq != 0.0:
                    calendar_deltas.append(
                        {
                            "window_id": win_id,
                            "window_label": win_label,
                            "radius_m": rad_m,
                            "any_area_pct_drop": d_any,
                            "frequent_area_pct_drop": d_freq,
                        }
                    )

    field_notes = list_notes(db_path=db_path, ward_no=ward_no) if has_field_notes_table else []

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "snapshot_meta": meta,
        "ward": {
            "unit_id": unit_id,
            "ward_no": int(w_no),
            "zone_no": zone_no,
            "zone_name": zone_name,
            "area_km2": float(area_km2),
            "geometry_provenance": geom_prov,
            "population_modelled": population_modelled,
            "stops_in_ward_count": sum(1 for s in enriched_stops if s["in_ward"]),
            "stops_within_1600m_count": len(within_1600),
        },
        "coverage": coverage_by_mode,
        "calendar_disclosure": {
            "note": "Scheduled GTFS departures != observed service. Expired calendars are included in all_including_expired and excluded in active_only.",
            "expired_calendars": expired_calendars,
            "ward_deltas_when_expired_excluded": calendar_deltas,
        },
        "operator_summary": operator_summary,
        "city_summary": city_summary,
        "nearest_stops": nearest_stops,
        "top_stops": top_stops,
        "field_notes": field_notes,
    }


def render_ward_brief_html(brief: dict[str, Any]) -> str:
    """Render a self-contained, printable HTML Ward Transit Brief."""
    ward = brief["ward"]
    meta = brief["snapshot_meta"]
    disclosure = brief["calendar_disclosure"]
    cov_all = brief["coverage"].get("all_including_expired", {})
    cov_act = brief["coverage"].get("active_only", {})

    # Build 4-window x 3-radius coverage rows
    cov_rows_html = []
    for win_id, win_label in WINDOW_ORDER:
        cells = []
        for rad_m in RADII_ORDER:
            m_all = cov_all.get(win_id, {}).get(rad_m, {})
            m_act = cov_act.get(win_id, {}).get(rad_m, {})
            any_all = _fmt_pct(m_all.get("any_service_area_pct"))
            freq_all = _fmt_pct(m_all.get("frequent_service_area_pct"))
            any_act = _fmt_pct(m_act.get("any_service_area_pct"))
            freq_act = _fmt_pct(m_act.get("frequent_service_area_pct"))
            pop_freq = _fmt_pct(m_all.get("frequent_service_pop_pct"))
            cells.append(
                f"<td>"
                f"<div><strong>{freq_all}</strong> freq / {any_all} any</div>"
                f"<div class='sub'>Active-only: {freq_act} freq / {any_act} any</div>"
                f"<div class='sub'>Pop (freq): {pop_freq}</div>"
                f"</td>"
            )
        cov_rows_html.append(
            f"<tr><th>{html.escape(win_label)}</th>{''.join(cells)}</tr>"
        )

    # Expired calendar disclosure
    exp_list = ", ".join(
        f"{html.escape(c['service_id'])} ({html.escape(c['start_date'])}–{html.escape(c['end_date'])})"
        for c in disclosure["expired_calendars"]
    ) or "None"
    deltas = disclosure["ward_deltas_when_expired_excluded"]
    delta_summary = (
        f"{len(deltas)} window/radius cells change when expired calendars are excluded "
        f"(max any-service drop: {max((d['any_area_pct_drop'] for d in deltas), default=0.0):.2f} pp)."
        if deltas
        else "No coverage change in this ward when expired calendars are excluded."
    )

    # Operator summary (800m Weekday AM, both modes)
    op_rows_html = []
    op_800_am_all = [
        o for o in brief.get("operator_summary", [])
        if o["calendar_mode"] == "all_including_expired"
        and o["window_id"] == "weekday_am"
        and o["radius_m"] == 800
    ]
    op_800_am_act = {
        o["operator_id"]: o
        for o in brief.get("operator_summary", [])
        if o["calendar_mode"] == "active_only"
        and o["window_id"] == "weekday_am"
        and o["radius_m"] == 800
    }
    for o in op_800_am_all:
        act_o = op_800_am_act.get(o["operator_id"], {})
        op_rows_html.append(
            f"<tr>"
            f"<td><strong>{html.escape(o['operator_id'])}</strong></td>"
            f"<td>{o['active_stops_count']} ({act_o.get('active_stops_count', '—')} active)</td>"
            f"<td>{o['frequent_stops_count']} ({act_o.get('frequent_stops_count', '—')} active)</td>"
            f"<td>{_fmt_pct(o['admin_area_any_pct'])}</td>"
            f"<td>{_fmt_pct(o['admin_area_frequent_pct'])}</td>"
            f"<td>{_fmt_pct(o['population_frequent_pct'])}</td>"
            f"</tr>"
        )

    # Top / Nearest stops
    def _stop_rows(stops_list: list[dict[str, Any]]) -> str:
        rows = []
        for s in stops_list:
            loc_tag = "In ward" if s["in_ward"] else f"{s['distance_to_ward_m']:.0f} m"
            freq_badge = "Frequent" if s["weekday_am_frequent"] else "Standard"
            rows.append(
                f"<tr>"
                f"<td class='mono'>{html.escape(s['stop_id'])}</td>"
                f"<td>{html.escape(s['stop_name'])}</td>"
                f"<td>{html.escape(s['operator_id'])}</td>"
                f"<td>{loc_tag}</td>"
                f"<td>{s['weekday_am_dep']}</td>"
                f"<td>{s['weekday_pm_dep']}</td>"
                f"<td>{s['saturday_midday_dep']}</td>"
                f"<td>{s['late_evening_dep']}</td>"
                f"<td>{freq_badge}</td>"
                f"</tr>"
            )
        return "".join(rows)

    field_notes_html = render_notes_html(brief.get("field_notes", []))

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Ward {ward['ward_no']} Transit Brief · ASTER Lab</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; color:#0f172a; background:#ffffff; margin:24px auto; max-width:980px; padding:0 16px; line-height:1.45; }}
    header {{ border-bottom:2px solid #0f172a; padding-bottom:12px; margin-bottom:18px; display:flex; justify-content:space-between; align-items:flex-end; gap:12px; flex-wrap:wrap; }}
    h1 {{ margin:0; font-size:22px; }}
    h2 {{ font-size:15px; margin:20px 0 8px; border-bottom:1px solid #cbd5e1; padding-bottom:4px; }}
    .meta {{ font-size:12px; color:#475569; }}
    .kpis {{ display:grid; grid-template-columns: repeat(4, 1fr); gap:10px; margin-bottom:16px; }}
    .kpi {{ border:1px solid #cbd5e1; border-radius:6px; padding:10px; background:#f8fafc; }}
    .kpi .label {{ font-size:11px; color:#475569; text-transform:uppercase; letter-spacing:0.03em; }}
    .kpi .val {{ font-size:18px; font-weight:700; margin-top:2px; }}
    .disclosure {{ border:1px solid #f59e0b; background:#fffbeb; border-radius:6px; padding:10px 12px; font-size:12px; margin-bottom:16px; }}
    table {{ width:100%; border-collapse:collapse; font-size:12px; margin-bottom:14px; }}
    th, td {{ border:1px solid #cbd5e1; padding:6px 8px; text-align:left; vertical-align:top; }}
    th {{ background:#f1f5f9; font-weight:600; }}
    .sub {{ font-size:11px; color:#475569; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size:11px; }}
    .rwa-field-notes h2 {{ font-size:13px; border-bottom:none; margin:8px 0 6px; color:#334155; }}
    .note-category {{ display:inline-block; padding:2px 6px; border-radius:4px; background:#e2e8f0; font-size:11px; font-weight:600; }}
    .empty-notes {{ font-size:12px; color:#475569; margin:6px 0 14px; }}
    @media print {{
      body {{ margin:0; max-width:none; }}
      .no-print {{ display:none; }}
      h2 {{ page-break-after:avoid; }}
      table {{ page-break-inside:auto; }}
      tr {{ page-break-inside:avoid; }}
    }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Ward {ward['ward_no']} Transit Screening Brief</h1>
      <div class="meta">Zone {html.escape(str(ward['zone_no']))} · {html.escape(str(ward['zone_name']))} · Unit {html.escape(str(ward['unit_id']))}</div>
    </div>
    <div class="meta">
      <div><strong>{html.escape(str(meta['city_id']))}</strong> · {html.escape(str(meta['edition']))} · {html.escape(str(meta['metric_epsg']))}</div>
      <div>Snapshot: {html.escape(str(meta['built_at_utc']))}</div>
    </div>
  </header>

  <div class="kpis">
    <div class="kpi"><div class="label">Ward Area</div><div class="val">{ward['area_km2']:.2f} km²</div></div>
    <div class="kpi"><div class="label">Modelled Pop</div><div class="val">{ward['population_modelled']:,.0f}</div></div>
    <div class="kpi"><div class="label">Stops In Ward</div><div class="val">{ward['stops_in_ward_count']}</div></div>
    <div class="kpi"><div class="label">Stops ≤ 1,600 m</div><div class="val">{ward['stops_within_1600m_count']}</div></div>
  </div>

  <div class="disclosure">
    <strong>Active vs Expired Calendar Disclosure:</strong> {html.escape(disclosure['note'])}<br />
    <strong>Expired service IDs:</strong> {exp_list}<br />
    <strong>Ward impact:</strong> {html.escape(delta_summary)}
  </div>

  <h2>Ward Coverage Matrix (4 Windows × 400 m / 800 m / 1,600 m)</h2>
  <table>
    <thead>
      <tr><th>Window</th><th>400 m Ring</th><th>800 m Ring</th><th>1,600 m Ring</th></tr>
    </thead>
    <tbody>
      {''.join(cov_rows_html)}
    </tbody>
  </table>

  <h2>Citywide Operator Breakdown (Weekday AM · 800 m Ring)</h2>
  <table>
    <thead>
      <tr><th>Operator</th><th>Active Stops</th><th>Frequent Stops (≥4/hr)</th><th>City Area Any %</th><th>City Area Freq %</th><th>City Pop Freq %</th></tr>
    </thead>
    <tbody>
      {''.join(op_rows_html) if op_rows_html else '<tr><td colspan="6">No operator summary rows available.</td></tr>'}
    </tbody>
  </table>

  <h2>Top Stops by Weekday AM Departures (within 1,600 m or nearest)</h2>
  <table>
    <thead>
      <tr><th>Stop ID</th><th>Stop Name</th><th>Operator</th><th>Distance</th><th>AM</th><th>PM</th><th>Sat</th><th>Late</th><th>AM Tier</th></tr>
    </thead>
    <tbody>
      {_stop_rows(brief['top_stops'])}
    </tbody>
  </table>

  <h2>Nearest Stops to Ward {ward['ward_no']}</h2>
  <table>
    <thead>
      <tr><th>Stop ID</th><th>Stop Name</th><th>Operator</th><th>Distance</th><th>AM</th><th>PM</th><th>Sat</th><th>Late</th><th>AM Tier</th></tr>
    </thead>
    <tbody>
      {_stop_rows(brief['nearest_stops'])}
    </tbody>
  </table>

  <h2>Local RWA Field Observations</h2>
  {field_notes_html}
</body>
</html>
"""


def write_ward_brief(
    db_path: Path,
    ward_no: int,
    out_dir: Path,
) -> dict[str, Any]:
    """Build and write both JSON and printable HTML brief files for ``ward_no``."""
    brief = build_ward_brief_data(db_path=db_path, ward_no=ward_no)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"ward_{ward_no:03d}_brief"
    json_path = out_dir / f"{stem}.json"
    html_path = out_dir / f"{stem}.html"
    json_path.write_text(json.dumps(brief, indent=2), encoding="utf-8")
    html_path.write_text(render_ward_brief_html(brief), encoding="utf-8")
    return {
        "ward_no": ward_no,
        "json_path": str(json_path),
        "html_path": str(html_path),
        "stops_in_ward_count": brief["ward"]["stops_in_ward_count"],
        "stops_within_1600m_count": brief["ward"]["stops_within_1600m_count"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate printable HTML + JSON Ward Transit Brief")
    parser.add_argument("--ward", type=int, required=True, help="GCC ward number (1..200)")
    parser.add_argument(
        "--db-path",
        type=Path,
        default=ROOT / "data" / "lab" / "aster_chennai_lab.duckdb",
        help="Path to ASTER Lab DuckDB snapshot",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "data" / "lab" / "briefs",
        help="Output directory for brief HTML and JSON files",
    )
    args = parser.parse_args()
    if not (1 <= args.ward <= 200):
        raise SystemExit(f"--ward must be between 1 and 200, got {args.ward}")
    result = write_ward_brief(db_path=args.db_path, ward_no=args.ward, out_dir=args.out_dir)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
