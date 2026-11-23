"""Publishable Chennai Transit Equity Executive Briefing Generator for ASTER Lab.

Queries ``data/lab/aster_chennai_lab.duckdb`` (handling optional tables
gracefully) and produces both a Markdown report
(``docs/chennai-transit-equity-report.md``) and a self-contained printable HTML
report (``data/lab/chennai-transit-equity-report.html``) with mandatory
methodological disclosures:
  - ``Scheduled != Observed``
  - ``Modelled 2025 WorldPop estimates``
  - ``Planned Phase 2 & OR-Tools loops separate from operating service``
  - ``© OpenStreetMap contributors (ODbL-1.0)`` attribution for OSM walkshed audits
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import sys
from typing import Any, Sequence

import duckdb

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_DB_PATH = ROOT / "data" / "lab" / "aster_chennai_lab.duckdb"
DEFAULT_OUT_MD = ROOT / "docs" / "chennai-transit-equity-report.md"
DEFAULT_OUT_HTML = ROOT / "data" / "lab" / "chennai-transit-equity-report.html"

PHASE2_SIMULATION_TAG = "planned_under_construction_simulation"
OSM_ODBL_ATTRIBUTION = "© OpenStreetMap contributors (ODbL-1.0)"

DISCLOSURE_SCHEDULED_VS_OBSERVED = (
    "Scheduled != Observed: All GTFS screening metrics reflect scheduled "
    "timetable departures, not observed real-time vehicle arrivals or headway adherence."
)
DISCLOSURE_WORLDPOP_MODELLED = (
    "Modelled 2025 WorldPop estimates: Population coverage figures use modelled "
    "2025 WorldPop 100 m gridded population estimates (CC-BY-4.0), not official "
    "Census of India enumerations."
)
DISCLOSURE_PLANNED_SEPARATION = (
    "Planned Phase 2 & OR-Tools loops separate from operating service: "
    "CMRL Phase 2 corridors (planned_under_construction_simulation) and "
    "OR-Tools proposed MTC feeder loops are planning simulations and are "
    "strictly excluded from operating transit coverage metrics."
)
DISCLOSURE_OSM_ODBL = (
    "© OpenStreetMap contributors (ODbL-1.0): Street-network walkshed barrier "
    "audits use OpenStreetMap pedestrian network data under ODbL-1.0 as a "
    "context-only physical barrier audit layer."
)

WINDOW_ORDER = (
    "weekday_am",
    "weekday_pm",
    "saturday_midday",
    "late_evening",
)
WINDOW_LABELS = {
    "weekday_am": "Weekday AM (07–09)",
    "weekday_pm": "Weekday PM (17–19)",
    "saturday_midday": "Saturday Midday (12–14)",
    "late_evening": "Late Evening (21–23)",
}


class CitySummaryDict(dict):
    """Dictionary mapping ``active_only`` and ``all_including_expired`` that also supports integer indexing into ``rows``."""

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, (int, slice)):
            return super().__getitem__("rows")[key]
        return super().__getitem__(key)


def _fmt_pct(val: float | int | None) -> str:
    if val is None:
        return "—"
    return f"{float(val):.1f}%"


def _fmt_num(val: float | int | None, decimals: int = 0) -> str:
    if val is None:
        return "—"
    if decimals <= 0:
        return f"{float(val):,.0f}"
    return f"{float(val):,.{decimals}f}"


def _fetch_table_dicts(
    con: duckdb.DuckDBPyConnection,
    sql: str,
    params: Sequence[Any] | None = None,
) -> list[dict[str, Any]]:
    cur = con.execute(sql, list(params) if params is not None else [])
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _get_table_names(con: duckdb.DuckDBPyConnection) -> set[str]:
    rows = con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
    ).fetchall()
    return {str(r[0]) for r in rows}


def build_city_report_data(db_path: Path | str) -> dict[str, Any]:
    """Query ``aster_chennai_lab.duckdb`` and assemble structured executive report data.

    Handles optional tables (``screening_outer_cma_summary``, ``proposed_feeder_loops``,
    ``phase2_impact_summary``, ``osm_walkshed_audit``, ``screening_operator_summary``)
    gracefully when absent.
    """
    db_file = Path(db_path)
    if not db_file.exists():
        raise FileNotFoundError(f"DuckDB snapshot not found: {db_file}")

    con = duckdb.connect(str(db_file), read_only=True)
    try:
        tables = _get_table_names(con)

        # 1. meta
        meta: dict[str, Any] = {
            "city_id": "in-tn-chennai",
            "metric_epsg": "EPSG:32644",
            "built_at_utc": "",
            "edition": "ASTER_LAB_PRIVATE",
            "worldpop_attached": False,
        }
        if "snapshot_meta" in tables:
            meta_rows = _fetch_table_dicts(
                con,
                "SELECT city_id, metric_epsg, built_at_utc, edition, worldpop_attached FROM snapshot_meta LIMIT 1",
            )
            if meta_rows:
                m0 = meta_rows[0]
                meta = {
                    "city_id": str(m0.get("city_id", "in-tn-chennai")),
                    "metric_epsg": str(m0.get("metric_epsg", "EPSG:32644")),
                    "built_at_utc": str(m0.get("built_at_utc", "")),
                    "edition": str(m0.get("edition", "ASTER_LAB_PRIVATE")),
                    "worldpop_attached": bool(m0.get("worldpop_attached", False)),
                }

        # 2. source_receipts
        source_receipts: list[dict[str, Any]] = []
        if "source_receipts" in tables:
            source_receipts = _fetch_table_dicts(
                con,
                """
                SELECT source_key, retrieved_at_utc, sha256, byte_size,
                       upstream_url, licence, row_count_input,
                       row_count_accepted, row_count_excluded
                FROM source_receipts
                ORDER BY source_key
                """,
            )

        # 3. exclusions_ledger
        exclusions_ledger: list[dict[str, Any]] = []
        if "exclusions_ledger" in tables:
            exclusions_ledger = _fetch_table_dicts(
                con,
                """
                SELECT source_key, source_record_id, reason_code, detail
                FROM exclusions_ledger
                ORDER BY source_key, reason_code, source_record_id
                """,
            )

        reason_counts = Counter(
            (str(e.get("source_key", "")), str(e.get("reason_code", "")))
            for e in exclusions_ledger
        )
        exclusions_summary = [
            {"source_key": src, "reason_code": code, "count": cnt}
            for (src, code), cnt in sorted(reason_counts.items())
        ]

        # 4. expired_calendars
        expired_calendars: list[dict[str, Any]] = []
        if "expired_calendars" in tables:
            expired_calendars = _fetch_table_dicts(
                con,
                """
                SELECT service_id, start_date, end_date
                FROM expired_calendars
                ORDER BY service_id
                """,
            )

        # 5. city_summary (active_only and all_including_expired)
        city_summary_rows: list[dict[str, Any]] = []
        if "screening_city_summary" in tables:
            raw_city_rows = _fetch_table_dicts(
                con,
                """
                SELECT calendar_mode, city_id, metric_epsg, window_id, window_label,
                       radius_m, active_stops_count, frequent_stops_count,
                       admin_area_any_pct, admin_area_frequent_pct,
                       population_any_pct, population_frequent_pct
                FROM screening_city_summary
                ORDER BY calendar_mode, radius_m, window_id
                """,
            )
            win_rank = {w: idx for idx, w in enumerate(WINDOW_ORDER)}
            city_summary_rows = sorted(
                raw_city_rows,
                key=lambda r: (
                    str(r.get("calendar_mode", "")),
                    win_rank.get(str(r.get("window_id", "")), 99),
                    int(r.get("radius_m", 0)),
                ),
            )

        city_active = [
            r for r in city_summary_rows if r.get("calendar_mode") == "active_only"
        ]
        city_all_exp = [
            r
            for r in city_summary_rows
            if r.get("calendar_mode") == "all_including_expired"
        ]
        city_summary = CitySummaryDict(
            {
                "active_only": city_active,
                "all_including_expired": city_all_exp,
                "rows": city_summary_rows,
            }
        )

        # Optional operator_summary
        operator_summary: list[dict[str, Any]] = []
        if "screening_operator_summary" in tables:
            operator_summary = _fetch_table_dicts(
                con,
                """
                SELECT calendar_mode, city_id, metric_epsg, operator_id,
                       window_id, window_label, radius_m,
                       active_stops_count, frequent_stops_count,
                       admin_area_any_pct, admin_area_frequent_pct,
                       population_any_pct, population_frequent_pct
                FROM screening_operator_summary
                ORDER BY calendar_mode, window_id, radius_m, operator_id
                """,
            )

        # 6. outer_cma_summary (from screening_outer_cma_summary if present)
        outer_cma_summary: list[dict[str, Any]] = []
        if "screening_outer_cma_summary" in tables:
            outer_cma_summary = _fetch_table_dicts(
                con,
                """
                SELECT *
                FROM screening_outer_cma_summary
                ORDER BY calendar_mode, window_id, radius_m
                """,
            )

        # 7, 8, 9. Ward equity rankings from screening_ward_metrics
        top_underserved_wards: list[dict[str, Any]] = []
        top_wait_gap_wards: list[dict[str, Any]] = []
        top_late_evening_dropoff_wards: list[dict[str, Any]] = []

        if "screening_ward_metrics" in tables:
            has_active_800 = (
                con.execute(
                    """
                    SELECT COUNT(*)
                    FROM screening_ward_metrics
                    WHERE calendar_mode = 'active_only' AND radius_m = 800
                    """
                ).fetchone()[0]
                > 0
            )
            target_mode = "active_only" if has_active_800 else "all_including_expired"

            # 7. top_underserved_wards (15 wards with lowest frequent_service_pop_pct or frequent_service_area_pct at 800m weekday_am active_only)
            underserved_raw = _fetch_table_dicts(
                con,
                """
                SELECT calendar_mode, unit_id, ward_no, zone_no, zone_name,
                       window_id, radius_m, area_km2,
                       any_service_area_pct, frequent_service_area_pct,
                       population_modelled, any_service_pop_pct, frequent_service_pop_pct
                FROM screening_ward_metrics
                WHERE calendar_mode = ? AND window_id = 'weekday_am' AND radius_m = 800
                ORDER BY COALESCE(frequent_service_pop_pct, frequent_service_area_pct) ASC,
                         frequent_service_area_pct ASC,
                         any_service_area_pct ASC,
                         ward_no ASC
                LIMIT 15
                """,
                [target_mode],
            )
            for row in underserved_raw:
                any_a = float(row.get("any_service_area_pct") or 0.0)
                freq_a = float(row.get("frequent_service_area_pct") or 0.0)
                gap = round(any_a - freq_a, 2)
                enriched = dict(row)
                enriched["wait_gap_area_pct"] = gap
                enriched["gap_pct"] = gap
                top_underserved_wards.append(enriched)

            # 8. top_wait_gap_wards (15 wards with highest any_service_area_pct - frequent_service_area_pct at 800m weekday_am active_only)
            wait_gap_raw = _fetch_table_dicts(
                con,
                """
                SELECT calendar_mode, unit_id, ward_no, zone_no, zone_name,
                       window_id, radius_m, area_km2,
                       any_service_area_pct, frequent_service_area_pct,
                       ROUND(any_service_area_pct - frequent_service_area_pct, 2) AS wait_gap_area_pct,
                       population_modelled, any_service_pop_pct, frequent_service_pop_pct
                FROM screening_ward_metrics
                WHERE calendar_mode = ? AND window_id = 'weekday_am' AND radius_m = 800
                ORDER BY (any_service_area_pct - frequent_service_area_pct) DESC,
                         frequent_service_area_pct ASC,
                         ward_no ASC
                LIMIT 15
                """,
                [target_mode],
            )
            for row in wait_gap_raw:
                enriched = dict(row)
                enriched["gap_pct"] = float(enriched.get("wait_gap_area_pct") or 0.0)
                top_wait_gap_wards.append(enriched)

            # 9. top_late_evening_dropoff_wards (15 wards with largest drop in frequent_service_area_pct from weekday_am to late_evening at 800m)
            dropoff_raw = _fetch_table_dicts(
                con,
                """
                SELECT am.calendar_mode AS calendar_mode,
                       am.unit_id AS unit_id,
                       am.ward_no AS ward_no,
                       am.zone_no AS zone_no,
                       am.zone_name AS zone_name,
                       am.radius_m AS radius_m,
                       am.area_km2 AS area_km2,
                       am.frequent_service_area_pct AS weekday_am_frequent_area_pct,
                       late.frequent_service_area_pct AS late_evening_frequent_area_pct,
                       ROUND(am.frequent_service_area_pct - late.frequent_service_area_pct, 2) AS frequent_area_dropoff_pct,
                       am.frequent_service_pop_pct AS weekday_am_frequent_pop_pct,
                       late.frequent_service_pop_pct AS late_evening_frequent_pop_pct
                FROM screening_ward_metrics am
                JOIN screening_ward_metrics late
                  ON am.unit_id = late.unit_id
                 AND am.calendar_mode = late.calendar_mode
                 AND am.radius_m = late.radius_m
                WHERE am.calendar_mode = ?
                  AND am.radius_m = 800
                  AND am.window_id = 'weekday_am'
                  AND late.window_id = 'late_evening'
                ORDER BY (am.frequent_service_area_pct - late.frequent_service_area_pct) DESC,
                         late.frequent_service_area_pct ASC,
                         am.ward_no ASC
                LIMIT 15
                """,
                [target_mode],
            )
            for row in dropoff_raw:
                enriched = dict(row)
                drop_val = float(enriched.get("frequent_area_dropoff_pct") or 0.0)
                enriched["dropoff_pct"] = drop_val
                enriched["frequent_service_area_dropoff_pct"] = drop_val
                am_pop = enriched.get("weekday_am_frequent_pop_pct")
                late_pop = enriched.get("late_evening_frequent_pop_pct")
                enriched["frequent_pop_dropoff_pct"] = (
                    round(float(am_pop) - float(late_pop), 2)
                    if am_pop is not None and late_pop is not None
                    else None
                )
                top_late_evening_dropoff_wards.append(enriched)

        # 10. proposed_feeder_loops (if table present)
        proposed_feeder_loops: list[dict[str, Any]] = []
        if "proposed_feeder_loops" in tables:
            raw_loops = _fetch_table_dicts(
                con,
                """
                SELECT *
                FROM proposed_feeder_loops
                ORDER BY demand_served_modelled DESC, hub_stop_id ASC
                """,
            )
            for loop in raw_loops:
                item = dict(loop)
                item.setdefault("scenario", "proposed_ortools_feeder")
                proposed_feeder_loops.append(item)

        # 11. phase2_impact_summary (if table present, strictly tagged planned_under_construction_simulation)
        phase2_impact_summary: list[dict[str, Any]] = []
        if "phase2_impact_summary" in tables:
            raw_p2 = _fetch_table_dicts(
                con,
                """
                SELECT *
                FROM phase2_impact_summary
                ORDER BY radius_m ASC
                """,
            )
            for r in raw_p2:
                item = dict(r)
                item["scenario"] = PHASE2_SIMULATION_TAG
                phase2_impact_summary.append(item)

        # 12. osm_walkshed_audit (if table present, with ODbL-1.0 attribution)
        osm_walkshed_audit: list[dict[str, Any]] = []
        if "osm_walkshed_audit" in tables:
            raw_osm = _fetch_table_dicts(
                con,
                """
                SELECT *
                FROM osm_walkshed_audit
                ORDER BY preset_id ASC, radius_m ASC
                """,
            )
            for r in raw_osm:
                item = dict(r)
                attr = str(item.get("attribution") or "").strip()
                if "ODbL-1.0" not in attr:
                    attr = OSM_ODBL_ATTRIBUTION
                item["attribution"] = attr
                osm_walkshed_audit.append(item)
    finally:
        con.close()

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "db_path": str(db_file),
        "meta": meta,
        "snapshot_meta": meta,
        "disclosures": {
            "scheduled_vs_observed": DISCLOSURE_SCHEDULED_VS_OBSERVED,
            "worldpop_modelled": DISCLOSURE_WORLDPOP_MODELLED,
            "planned_and_simulated_separation": DISCLOSURE_PLANNED_SEPARATION,
            "osm_attribution": DISCLOSURE_OSM_ODBL,
        },
        "source_receipts": source_receipts,
        "exclusions_ledger": exclusions_ledger,
        "exclusions_summary": exclusions_summary,
        "expired_calendars": expired_calendars,
        "city_summary": city_summary,
        "operator_summary": operator_summary,
        "outer_cma_summary": outer_cma_summary,
        "top_underserved_wards": top_underserved_wards,
        "top_wait_gap_wards": top_wait_gap_wards,
        "top_late_evening_dropoff_wards": top_late_evening_dropoff_wards,
        "proposed_feeder_loops": proposed_feeder_loops,
        "phase2_impact_summary": phase2_impact_summary,
        "osm_walkshed_audit": osm_walkshed_audit,
    }


def _extract_city_summary_modes(
    city_summary_obj: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if isinstance(city_summary_obj, dict):
        active = list(city_summary_obj.get("active_only", []))
        all_exp = list(city_summary_obj.get("all_including_expired", []))
        if not active and not all_exp and "rows" in city_summary_obj:
            rows = list(city_summary_obj["rows"])
            active = [r for r in rows if r.get("calendar_mode") == "active_only"]
            all_exp = [
                r for r in rows if r.get("calendar_mode") == "all_including_expired"
            ]
        return active, all_exp
    if isinstance(city_summary_obj, list):
        active = [
            r for r in city_summary_obj if r.get("calendar_mode") == "active_only"
        ]
        all_exp = [
            r
            for r in city_summary_obj
            if r.get("calendar_mode") == "all_including_expired"
        ]
        return active, all_exp
    return [], []


def render_city_report_markdown(data: dict[str, Any]) -> str:
    """Render an evidence-backed Markdown executive briefing with all mandatory disclosures."""
    meta = data.get("meta") or data.get("snapshot_meta") or {}
    city_id = meta.get("city_id", "in-tn-chennai")
    metric_epsg = meta.get("metric_epsg", "EPSG:32644")
    built_at = meta.get("built_at_utc", "—")
    edition = meta.get("edition", "ASTER_LAB_PRIVATE")
    wp_attached = bool(meta.get("worldpop_attached", False))

    active_rows, all_exp_rows = _extract_city_summary_modes(data.get("city_summary"))
    outer_rows = list(data.get("outer_cma_summary") or [])
    underserved = list(data.get("top_underserved_wards") or [])
    wait_gap = list(data.get("top_wait_gap_wards") or [])
    late_drop = list(data.get("top_late_evening_dropoff_wards") or [])
    feeder_loops = list(data.get("proposed_feeder_loops") or [])
    phase2_rows = list(data.get("phase2_impact_summary") or [])
    osm_rows = list(data.get("osm_walkshed_audit") or [])
    receipts = list(data.get("source_receipts") or [])
    exclusions = list(data.get("exclusions_ledger") or [])
    expired_cals = list(data.get("expired_calendars") or [])

    lines: list[str] = [
        "# Chennai Transit Equity Executive Briefing (சென்னை)",
        "",
        f"**City ID:** `{city_id}` · **Metric CRS:** `{metric_epsg}` · **Edition:** `{edition}` · "
        f"**Snapshot Built (UTC):** `{built_at}` · **WorldPop 100 m Attached:** `{'Yes' if wp_attached else 'No'}`",
        "",
        "## Mandatory Methodological Disclosures",
        "",
        f"- **Scheduled != Observed**: {DISCLOSURE_SCHEDULED_VS_OBSERVED}",
        f"- **Modelled 2025 WorldPop estimates**: {DISCLOSURE_WORLDPOP_MODELLED}",
        f"- **Planned Phase 2 & OR-Tools loops separate from operating service**: {DISCLOSURE_PLANNED_SEPARATION}",
        f"- **OpenStreetMap Attribution (ODbL-1.0)**: {DISCLOSURE_OSM_ODBL}",
        "",
    ]

    # Expired calendars summary
    if expired_cals:
        exp_str = ", ".join(
            f"`{c['service_id']}` ({c['start_date']}–{c['end_date']})"
            for c in expired_cals
        )
        lines.append(
            f"> **Active vs. Expired GTFS Calendars:** {len(expired_cals)} expired service calendar(s) detected in upstream GTFS ({exp_str}). "
            "Operating ward rankings below default to `active_only`."
        )
        lines.append("")

    # Section 1: Citywide Summary
    lines.extend(
        [
            "## 1. Citywide Transit Coverage Summary (`active_only` vs. `all_including_expired`)",
            "",
            "| Calendar Mode | Window | Walk Ring | Active Stops | Frequent Stops (≥4/hr) | Area Any % | Area Frequent % | Pop Any % | Pop Frequent % |",
            "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    combined_city_rows = active_rows + all_exp_rows
    if combined_city_rows:
        for r in combined_city_rows:
            w_label = r.get("window_label") or WINDOW_LABELS.get(
                str(r.get("window_id", "")), str(r.get("window_id", ""))
            )
            lines.append(
                f"| `{r.get('calendar_mode')}` | {w_label} | {int(r.get('radius_m', 0)):,} m | "
                f"{int(r.get('active_stops_count', 0)):,} | {int(r.get('frequent_stops_count', 0)):,} | "
                f"{_fmt_pct(r.get('admin_area_any_pct'))} | {_fmt_pct(r.get('admin_area_frequent_pct'))} | "
                f"{_fmt_pct(r.get('population_any_pct'))} | {_fmt_pct(r.get('population_frequent_pct'))} |"
            )
    else:
        lines.append("| — | No city summary rows available | — | — | — | — | — | — | — |")
    lines.append("")

    # Section 2: Outer CMA Summary
    lines.extend(
        [
            "## 2. GCC vs. Outer CMA Regional Screening Summary",
            "",
        ]
    )
    if outer_rows:
        lines.extend(
            [
                "| Calendar Mode | Jurisdiction | Window | Walk Ring | Area km² | Modelled Pop | Area Any % | Area Frequent % | Pop Any % | Pop Frequent % |",
                "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for r in outer_rows:
            w_label = r.get("window_label") or WINDOW_LABELS.get(
                str(r.get("window_id", "")), str(r.get("window_id", ""))
            )
            lines.append(
                f"| `{r.get('calendar_mode', 'active_only')}` | `{r.get('jurisdiction_id', 'in-tn-cma-other')}` | "
                f"{w_label} | {int(r.get('radius_m', 0)):,} m | {_fmt_num(r.get('area_km2'), 2)} | "
                f"{_fmt_num(r.get('population_modelled'), 0)} | {_fmt_pct(r.get('admin_area_any_pct'))} | "
                f"{_fmt_pct(r.get('admin_area_frequent_pct'))} | {_fmt_pct(r.get('population_any_pct'))} | "
                f"{_fmt_pct(r.get('population_frequent_pct'))} |"
            )
    else:
        lines.append(
            "_Outer CMA screening table (`screening_outer_cma_summary`) is not attached in this snapshot._"
        )
    lines.append("")

    # Section 3: Top 15 Underserved Wards
    lines.extend(
        [
            "## 3. Top 15 Underserved GCC Wards (800 m · Weekday AM · `active_only`)",
            "",
            "| Rank | Ward | Zone | Area (km²) | Modelled 2025 Pop | Frequent Pop % | Frequent Area % | Any Service Area % |",
            "| ---: | :--- | :--- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    if underserved:
        for idx, w in enumerate(underserved, start=1):
            lines.append(
                f"| {idx} | Ward {w.get('ward_no')} (`{w.get('unit_id')}`) | "
                f"Zone {w.get('zone_no')} ({w.get('zone_name')}) | {_fmt_num(w.get('area_km2'), 2)} | "
                f"{_fmt_num(w.get('population_modelled'), 0)} | {_fmt_pct(w.get('frequent_service_pop_pct'))} | "
                f"{_fmt_pct(w.get('frequent_service_area_pct'))} | {_fmt_pct(w.get('any_service_area_pct'))} |"
            )
    else:
        lines.append("| — | No ward screening metrics available | — | — | — | — | — | — |")
    lines.append("")

    # Section 4: Top 15 Wait-Gap Wards
    lines.extend(
        [
            "## 4. Top 15 Wait-Time Gap Wards (`any_service_area_pct - frequent_service_area_pct` · 800 m · Weekday AM · `active_only`)",
            "",
            "| Rank | Ward | Zone | Any Service Area % | Frequent Service Area % | Wait-Time Gap (pp) | Frequent Pop % |",
            "| ---: | :--- | :--- | ---: | ---: | ---: | ---: |",
        ]
    )
    if wait_gap:
        for idx, w in enumerate(wait_gap, start=1):
            gap_val = w.get("wait_gap_area_pct", w.get("gap_pct", 0.0))
            lines.append(
                f"| {idx} | Ward {w.get('ward_no')} (`{w.get('unit_id')}`) | "
                f"Zone {w.get('zone_no')} ({w.get('zone_name')}) | {_fmt_pct(w.get('any_service_area_pct'))} | "
                f"{_fmt_pct(w.get('frequent_service_area_pct'))} | +{float(gap_val or 0.0):.1f} pp | "
                f"{_fmt_pct(w.get('frequent_service_pop_pct'))} |"
            )
    else:
        lines.append("| — | No ward wait-gap metrics available | — | — | — | — | — |")
    lines.append("")

    # Section 5: Top 15 Late-Evening Drop-Off Wards
    lines.extend(
        [
            "## 5. Top 15 Late-Evening Service Drop-Off Wards (`weekday_am` → `late_evening` · 800 m)",
            "",
            "| Rank | Ward | Zone | Weekday AM Frequent Area % | Late Evening Frequent Area % | Evening Drop-Off (pp) |",
            "| ---: | :--- | :--- | ---: | ---: | ---: |",
        ]
    )
    if late_drop:
        for idx, w in enumerate(late_drop, start=1):
            drop_val = w.get("frequent_area_dropoff_pct", w.get("dropoff_pct", 0.0))
            lines.append(
                f"| {idx} | Ward {w.get('ward_no')} (`{w.get('unit_id')}`) | "
                f"Zone {w.get('zone_no')} ({w.get('zone_name')}) | "
                f"{_fmt_pct(w.get('weekday_am_frequent_area_pct'))} | "
                f"{_fmt_pct(w.get('late_evening_frequent_area_pct'))} | "
                f"-{float(drop_val or 0.0):.1f} pp |"
            )
    else:
        lines.append("| — | No late-evening drop-off metrics available | — | — | — | — |")
    lines.append("")

    # Section 6: Proposed OR-Tools Feeder Loops
    lines.extend(
        [
            "## 6. Proposed MTC Mini-Bus Feeder Loops (OR-Tools Simulation — Separate from Operating Service)",
            "",
            "> **Disclosure:** Planned Phase 2 & OR-Tools loops separate from operating service. "
            "These synthesized feeder loops are mathematical routing proposals and are never counted in operating GTFS metrics.",
            "",
        ]
    )
    if feeder_loops:
        lines.extend(
            [
                "| Scenario | Hub Station | Operator | Prior Feeder Grade | Stops Visited | Road Length (km) | Cycle Time (min) | Modelled Demand Served |",
                "| :--- | :--- | :--- | :--- | ---: | ---: | ---: | ---: |",
            ]
        )
        for l in feeder_loops:
            lines.append(
                f"| `{l.get('scenario', 'proposed_ortools_feeder')}` | "
                f"{l.get('hub_stop_name')} (`{l.get('hub_stop_id')}`) | "
                f"`{l.get('hub_operator_id')}` | `{l.get('feeder_grade_before')}` | "
                f"{int(l.get('stops_visited', 0))} | {_fmt_num(l.get('estimated_road_length_km'), 2)} | "
                f"{_fmt_num(l.get('estimated_cycle_minutes'), 1)} | {_fmt_num(l.get('demand_served_modelled'), 0)} |"
            )
    else:
        lines.append(
            "_No `proposed_feeder_loops` table present in this DuckDB snapshot._"
        )
    lines.append("")

    # Section 7: CMRL Phase 2 Planned Simulation
    lines.extend(
        [
            f"## 7. CMRL Phase 2 Planned Corridors Impact (`{PHASE2_SIMULATION_TAG}`)",
            "",
            f"> **Simulation Tag (`{PHASE2_SIMULATION_TAG}`):** Planned Phase 2 & OR-Tools loops separate from operating service. "
            "CMRL Phase 2 stations are under construction and are evaluated strictly as a before-vs-after simulation.",
            "",
        ]
    )
    if phase2_rows:
        lines.extend(
            [
                "| Scenario Tag | Walk Ring | P1 Stations | P2 Planned Stations | Baseline Area % | Combined Area % | Incremental Area (km² / %) | Incremental Modelled Pop | Wards Gaining Access |",
                "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for r in phase2_rows:
            inc_pop_str = (
                f"+{_fmt_num(r.get('incremental_population'), 0)} (+{_fmt_pct(r.get('incremental_pop_pct'))})"
                if r.get("incremental_population") is not None
                else "—"
            )
            lines.append(
                f"| `{r.get('scenario', PHASE2_SIMULATION_TAG)}` | {int(r.get('radius_m', 0)):,} m | "
                f"{int(r.get('baseline_stations_count', 0))} | {int(r.get('phase2_stations_count', 0))} | "
                f"{_fmt_pct(r.get('baseline_area_pct'))} | {_fmt_pct(r.get('combined_area_pct'))} | "
                f"+{_fmt_num(r.get('incremental_area_km2'), 2)} km² (+{_fmt_pct(r.get('incremental_area_pct'))}) | "
                f"{inc_pop_str} | {int(r.get('wards_gaining_access_count', 0))} |"
            )
    else:
        lines.append(
            "_No `phase2_impact_summary` table present in this DuckDB snapshot._"
        )
    lines.append("")

    # Section 8: OpenStreetMap Street-Network vs. Euclidean Walkshed Audit
    lines.extend(
        [
            "## 8. OpenStreetMap Street-Network vs. Euclidean Walkshed Barrier Audit (`ODbL-1.0`)",
            "",
            f"> **Attribution:** `{OSM_ODBL_ATTRIBUTION}` — Context-only physical barrier audit comparing Euclidean buffers against walkable street networks.",
            "",
        ]
    )
    if osm_rows:
        lines.extend(
            [
                "| Corridor Preset | Walk Ring | Snapped Stops | Straight-Line Area (km²) | Street-Network Area (km²) | Network / Euclidean Ratio | Barrier Penalty % | Attribution |",
                "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |",
            ]
        )
        for r in osm_rows:
            euc_km2 = float(r.get("euclidean_area_m2") or 0.0) / 1_000_000.0
            net_km2 = float(r.get("network_area_m2") or 0.0) / 1_000_000.0
            lines.append(
                f"| {r.get('label', r.get('preset_id'))} (`{r.get('preset_id')}`) | "
                f"{int(r.get('radius_m', 0)):,} m | {int(r.get('snapped_stops_count', 0))} | "
                f"{euc_km2:.3f} | {net_km2:.3f} | "
                f"{float(r.get('network_to_euclidean_ratio') or 0.0):.2f} | "
                f"{_fmt_pct(r.get('barrier_penalty_pct'))} | {r.get('attribution', OSM_ODBL_ATTRIBUTION)} |"
            )
    else:
        lines.append(
            "_No `osm_walkshed_audit` table present in this DuckDB snapshot._"
        )
    lines.append("")

    # Section 9: Source Receipts, Expired Calendars & Exclusions Ledger
    lines.extend(
        [
            "## 9. Data Provenance, Source Receipts & Exclusions Ledger",
            "",
            "### Qualified Source Receipts",
            "",
            "| Source Key | Licence | SHA-256 (prefix) | Input Rows | Accepted Rows | Excluded Rows | Retrieved (UTC) |",
            "| :--- | :--- | :--- | ---: | ---: | ---: | :--- |",
        ]
    )
    if receipts:
        for rc in receipts:
            sha_short = str(rc.get("sha256", ""))[:16]
            lines.append(
                f"| `{rc.get('source_key')}` | `{rc.get('licence')}` | `{sha_short}…` | "
                f"{int(rc.get('row_count_input', 0)):,} | {int(rc.get('row_count_accepted', 0)):,} | "
                f"{int(rc.get('row_count_excluded', 0)):,} | `{rc.get('retrieved_at_utc')}` |"
            )
    else:
        lines.append("| — | No source receipts recorded | — | — | — | — | — |")
    lines.append("")

    lines.extend(
        [
            f"### Exclusions Ledger ({len(exclusions)} total excluded records)",
            "",
        ]
    )
    if exclusions:
        lines.extend(
            [
                "| Source Key | Record ID | Reason Code | Detail |",
                "| :--- | :--- | :--- | :--- |",
            ]
        )
        for ex in exclusions[:25]:
            lines.append(
                f"| `{ex.get('source_key')}` | `{ex.get('source_record_id')}` | "
                f"`{ex.get('reason_code')}` | {ex.get('detail')} |"
            )
    else:
        lines.append("_Zero excluded records in `exclusions_ledger`._")
    lines.append("")

    return "\n".join(lines)


def render_city_report_html(data: dict[str, Any]) -> str:
    """Render a self-contained, printable HTML executive briefing with all mandatory disclosures."""
    meta = data.get("meta") or data.get("snapshot_meta") or {}
    city_id = str(meta.get("city_id", "in-tn-chennai"))
    metric_epsg = str(meta.get("metric_epsg", "EPSG:32644"))
    built_at = str(meta.get("built_at_utc", "—"))
    edition = str(meta.get("edition", "ASTER_LAB_PRIVATE"))
    wp_attached = bool(meta.get("worldpop_attached", False))

    active_rows, all_exp_rows = _extract_city_summary_modes(data.get("city_summary"))
    outer_rows = list(data.get("outer_cma_summary") or [])
    underserved = list(data.get("top_underserved_wards") or [])
    wait_gap = list(data.get("top_wait_gap_wards") or [])
    late_drop = list(data.get("top_late_evening_dropoff_wards") or [])
    feeder_loops = list(data.get("proposed_feeder_loops") or [])
    phase2_rows = list(data.get("phase2_impact_summary") or [])
    osm_rows = list(data.get("osm_walkshed_audit") or [])
    receipts = list(data.get("source_receipts") or [])
    exclusions = list(data.get("exclusions_ledger") or [])
    expired_cals = list(data.get("expired_calendars") or [])

    def _esc(val: Any) -> str:
        return html.escape("" if val is None else str(val))

    # City summary HTML rows
    city_tr_list: list[str] = []
    for r in active_rows + all_exp_rows:
        w_label = r.get("window_label") or WINDOW_LABELS.get(
            str(r.get("window_id", "")), str(r.get("window_id", ""))
        )
        city_tr_list.append(
            f"<tr>"
            f"<td class='mono'>{_esc(r.get('calendar_mode'))}</td>"
            f"<td>{_esc(w_label)}</td>"
            f"<td>{int(r.get('radius_m', 0)):,} m</td>"
            f"<td>{int(r.get('active_stops_count', 0)):,}</td>"
            f"<td>{int(r.get('frequent_stops_count', 0)):,}</td>"
            f"<td>{_fmt_pct(r.get('admin_area_any_pct'))}</td>"
            f"<td><strong>{_fmt_pct(r.get('admin_area_frequent_pct'))}</strong></td>"
            f"<td>{_fmt_pct(r.get('population_any_pct'))}</td>"
            f"<td><strong>{_fmt_pct(r.get('population_frequent_pct'))}</strong></td>"
            f"</tr>"
        )
    city_tbody = (
        "".join(city_tr_list)
        if city_tr_list
        else "<tr><td colspan='9'>No city summary rows available.</td></tr>"
    )

    # Outer CMA HTML rows
    outer_tr_list: list[str] = []
    for r in outer_rows:
        w_label = r.get("window_label") or WINDOW_LABELS.get(
            str(r.get("window_id", "")), str(r.get("window_id", ""))
        )
        outer_tr_list.append(
            f"<tr>"
            f"<td class='mono'>{_esc(r.get('calendar_mode', 'active_only'))}</td>"
            f"<td class='mono'>{_esc(r.get('jurisdiction_id', 'in-tn-cma-other'))}</td>"
            f"<td>{_esc(w_label)}</td>"
            f"<td>{int(r.get('radius_m', 0)):,} m</td>"
            f"<td>{_fmt_num(r.get('area_km2'), 2)}</td>"
            f"<td>{_fmt_num(r.get('population_modelled'), 0)}</td>"
            f"<td>{_fmt_pct(r.get('admin_area_any_pct'))}</td>"
            f"<td>{_fmt_pct(r.get('admin_area_frequent_pct'))}</td>"
            f"<td>{_fmt_pct(r.get('population_any_pct'))}</td>"
            f"<td>{_fmt_pct(r.get('population_frequent_pct'))}</td>"
            f"</tr>"
        )
    outer_tbody = (
        "".join(outer_tr_list)
        if outer_tr_list
        else "<tr><td colspan='10'>Outer CMA screening summary table not present in this snapshot.</td></tr>"
    )

    # Top underserved wards
    underserved_tr: list[str] = []
    for idx, w in enumerate(underserved, start=1):
        underserved_tr.append(
            f"<tr>"
            f"<td>{idx}</td>"
            f"<td><strong>Ward {_esc(w.get('ward_no'))}</strong> <span class='mono'>({_esc(w.get('unit_id'))})</span></td>"
            f"<td>Zone {_esc(w.get('zone_no'))} · {_esc(w.get('zone_name'))}</td>"
            f"<td>{_fmt_num(w.get('area_km2'), 2)}</td>"
            f"<td>{_fmt_num(w.get('population_modelled'), 0)}</td>"
            f"<td><strong>{_fmt_pct(w.get('frequent_service_pop_pct'))}</strong></td>"
            f"<td><strong>{_fmt_pct(w.get('frequent_service_area_pct'))}</strong></td>"
            f"<td>{_fmt_pct(w.get('any_service_area_pct'))}</td>"
            f"</tr>"
        )
    underserved_tbody = (
        "".join(underserved_tr)
        if underserved_tr
        else "<tr><td colspan='8'>No ward screening rows available.</td></tr>"
    )

    # Top wait gap wards
    wait_gap_tr: list[str] = []
    for idx, w in enumerate(wait_gap, start=1):
        gap_val = float(w.get("wait_gap_area_pct", w.get("gap_pct", 0.0)) or 0.0)
        wait_gap_tr.append(
            f"<tr>"
            f"<td>{idx}</td>"
            f"<td><strong>Ward {_esc(w.get('ward_no'))}</strong> <span class='mono'>({_esc(w.get('unit_id'))})</span></td>"
            f"<td>Zone {_esc(w.get('zone_no'))} · {_esc(w.get('zone_name'))}</td>"
            f"<td>{_fmt_pct(w.get('any_service_area_pct'))}</td>"
            f"<td>{_fmt_pct(w.get('frequent_service_area_pct'))}</td>"
            f"<td><strong>+{gap_val:.1f} pp</strong></td>"
            f"<td>{_fmt_pct(w.get('frequent_service_pop_pct'))}</td>"
            f"</tr>"
        )
    wait_gap_tbody = (
        "".join(wait_gap_tr)
        if wait_gap_tr
        else "<tr><td colspan='7'>No ward wait-gap rows available.</td></tr>"
    )

    # Top late evening dropoff wards
    dropoff_tr: list[str] = []
    for idx, w in enumerate(late_drop, start=1):
        drop_val = float(
            w.get("frequent_area_dropoff_pct", w.get("dropoff_pct", 0.0)) or 0.0
        )
        dropoff_tr.append(
            f"<tr>"
            f"<td>{idx}</td>"
            f"<td><strong>Ward {_esc(w.get('ward_no'))}</strong> <span class='mono'>({_esc(w.get('unit_id'))})</span></td>"
            f"<td>Zone {_esc(w.get('zone_no'))} · {_esc(w.get('zone_name'))}</td>"
            f"<td>{_fmt_pct(w.get('weekday_am_frequent_area_pct'))}</td>"
            f"<td>{_fmt_pct(w.get('late_evening_frequent_area_pct'))}</td>"
            f"<td><strong>-{drop_val:.1f} pp</strong></td>"
            f"</tr>"
        )
    dropoff_tbody = (
        "".join(dropoff_tr)
        if dropoff_tr
        else "<tr><td colspan='6'>No late-evening drop-off rows available.</td></tr>"
    )

    # Feeder loops
    feeder_tr: list[str] = []
    for l in feeder_loops:
        feeder_tr.append(
            f"<tr>"
            f"<td class='mono'>{_esc(l.get('scenario', 'proposed_ortools_feeder'))}</td>"
            f"<td><strong>{_esc(l.get('hub_stop_name'))}</strong> <span class='mono'>({_esc(l.get('hub_stop_id'))})</span></td>"
            f"<td class='mono'>{_esc(l.get('hub_operator_id'))}</td>"
            f"<td>{_esc(l.get('feeder_grade_before'))}</td>"
            f"<td>{int(l.get('stops_visited', 0))}</td>"
            f"<td>{_fmt_num(l.get('estimated_road_length_km'), 2)} km</td>"
            f"<td>{_fmt_num(l.get('estimated_cycle_minutes'), 1)} min</td>"
            f"<td>{_fmt_num(l.get('demand_served_modelled'), 0)}</td>"
            f"</tr>"
        )
    feeder_tbody = (
        "".join(feeder_tr)
        if feeder_tr
        else "<tr><td colspan='8'>No proposed_feeder_loops table present in this snapshot.</td></tr>"
    )

    # Phase 2 impact summary
    phase2_tr: list[str] = []
    for r in phase2_rows:
        inc_pop_html = (
            f"+{_fmt_num(r.get('incremental_population'), 0)} (+{_fmt_pct(r.get('incremental_pop_pct'))})"
            if r.get("incremental_population") is not None
            else "—"
        )
        phase2_tr.append(
            f"<tr>"
            f"<td class='mono'>{_esc(r.get('scenario', PHASE2_SIMULATION_TAG))}</td>"
            f"<td>{int(r.get('radius_m', 0)):,} m</td>"
            f"<td>{int(r.get('baseline_stations_count', 0))}</td>"
            f"<td>{int(r.get('phase2_stations_count', 0))}</td>"
            f"<td>{_fmt_pct(r.get('baseline_area_pct'))}</td>"
            f"<td>{_fmt_pct(r.get('combined_area_pct'))}</td>"
            f"<td>+{_fmt_num(r.get('incremental_area_km2'), 2)} km² (+{_fmt_pct(r.get('incremental_area_pct'))})</td>"
            f"<td>{inc_pop_html}</td>"
            f"<td>{int(r.get('wards_gaining_access_count', 0))}</td>"
            f"</tr>"
        )
    phase2_tbody = (
        "".join(phase2_tr)
        if phase2_tr
        else "<tr><td colspan='9'>No phase2_impact_summary table present in this snapshot.</td></tr>"
    )

    # OSM Walkshed Audit
    osm_tr: list[str] = []
    for r in osm_rows:
        euc_km2 = float(r.get("euclidean_area_m2") or 0.0) / 1_000_000.0
        net_km2 = float(r.get("network_area_m2") or 0.0) / 1_000_000.0
        osm_tr.append(
            f"<tr>"
            f"<td><strong>{_esc(r.get('label', r.get('preset_id')))}</strong> <span class='mono'>({_esc(r.get('preset_id'))})</span></td>"
            f"<td>{int(r.get('radius_m', 0)):,} m</td>"
            f"<td>{int(r.get('snapped_stops_count', 0))}</td>"
            f"<td>{euc_km2:.3f} km²</td>"
            f"<td>{net_km2:.3f} km²</td>"
            f"<td>{float(r.get('network_to_euclidean_ratio') or 0.0):.2f}</td>"
            f"<td><strong>{_fmt_pct(r.get('barrier_penalty_pct'))}</strong></td>"
            f"<td>{_esc(r.get('attribution', OSM_ODBL_ATTRIBUTION))}</td>"
            f"</tr>"
        )
    osm_tbody = (
        "".join(osm_tr)
        if osm_tr
        else "<tr><td colspan='8'>No osm_walkshed_audit table present in this snapshot.</td></tr>"
    )

    # Receipts & Expired calendars
    receipts_tr: list[str] = []
    for rc in receipts:
        sha_short = str(rc.get("sha256", ""))[:16]
        receipts_tr.append(
            f"<tr>"
            f"<td class='mono'>{_esc(rc.get('source_key'))}</td>"
            f"<td class='mono'>{_esc(rc.get('licence'))}</td>"
            f"<td class='mono'>{_esc(sha_short)}…</td>"
            f"<td>{int(rc.get('row_count_input', 0)):,}</td>"
            f"<td>{int(rc.get('row_count_accepted', 0)):,}</td>"
            f"<td>{int(rc.get('row_count_excluded', 0)):,}</td>"
            f"<td class='mono'>{_esc(rc.get('retrieved_at_utc'))}</td>"
            f"</tr>"
        )
    receipts_tbody = (
        "".join(receipts_tr)
        if receipts_tr
        else "<tr><td colspan='7'>No source receipts available.</td></tr>"
    )

    exp_list_html = (
        ", ".join(
            f"<span class='mono'>{_esc(c['service_id'])} ({_esc(c['start_date'])}–{_esc(c['end_date'])})</span>"
            for c in expired_cals
        )
        if expired_cals
        else "None"
    )

    exclusions_tr: list[str] = []
    for ex in exclusions[:25]:
        exclusions_tr.append(
            f"<tr>"
            f"<td class='mono'>{_esc(ex.get('source_key'))}</td>"
            f"<td class='mono'>{_esc(ex.get('source_record_id'))}</td>"
            f"<td class='mono'>{_esc(ex.get('reason_code'))}</td>"
            f"<td>{_esc(ex.get('detail'))}</td>"
            f"</tr>"
        )
    exclusions_tbody = (
        "".join(exclusions_tr)
        if exclusions_tr
        else "<tr><td colspan='4'>Zero excluded records in exclusions_ledger.</td></tr>"
    )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Chennai Transit Equity Executive Briefing · ASTER Lab</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; background: #ffffff; margin: 24px auto; max-width: 1120px; padding: 0 18px; line-height: 1.5; }}
    header {{ border-bottom: 2px solid #0f172a; padding-bottom: 14px; margin-bottom: 20px; display: flex; justify-content: space-between; align-items: flex-end; flex-wrap: wrap; gap: 12px; }}
    h1 {{ margin: 0; font-size: 24px; letter-spacing: -0.01em; }}
    h2 {{ font-size: 16px; margin: 24px 0 10px; border-bottom: 1px solid #cbd5e1; padding-bottom: 4px; color: #0f172a; }}
    h3 {{ font-size: 14px; margin: 16px 0 8px; color: #1e293b; }}
    .meta {{ font-size: 12px; color: #475569; }}
    .disclosure-box {{ border: 1px solid #f59e0b; background: #fffbeb; border-radius: 8px; padding: 12px 16px; font-size: 12px; margin-bottom: 18px; }}
    .disclosure-box ul {{ margin: 6px 0 0; padding-left: 18px; }}
    .disclosure-box li {{ margin-bottom: 4px; }}
    .sim-banner {{ border: 1px solid #0284c7; background: #f0f9ff; border-radius: 6px; padding: 8px 12px; font-size: 12px; margin-bottom: 10px; color: #0c4a6e; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin-bottom: 16px; }}
    th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; vertical-align: top; }}
    th {{ background: #f1f5f9; font-weight: 600; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; }}
    @media print {{
      body {{ margin: 0; max-width: none; }}
      h2 {{ page-break-after: avoid; }}
      table {{ page-break-inside: auto; }}
      tr {{ page-break-inside: avoid; }}
    }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Chennai Transit Equity Executive Briefing (சென்னை)</h1>
      <div class="meta">Evidence-Backed Spatial Transit Screening Across 200 GCC Wards &amp; Outer CMA</div>
    </div>
    <div class="meta">
      <div><strong>{_esc(city_id)}</strong> · <span class="mono">{_esc(edition)}</span> · <span class="mono">{_esc(metric_epsg)}</span></div>
      <div>Snapshot Built: <span class="mono">{_esc(built_at)}</span> · WorldPop Attached: <strong>{'Yes' if wp_attached else 'No'}</strong></div>
    </div>
  </header>

  <section class="disclosure-box">
    <strong>Mandatory Methodological Disclosures</strong>
    <ul>
      <li><strong>Scheduled != Observed:</strong> {_esc(DISCLOSURE_SCHEDULED_VS_OBSERVED)}</li>
      <li><strong>Modelled 2025 WorldPop estimates:</strong> {_esc(DISCLOSURE_WORLDPOP_MODELLED)}</li>
      <li><strong>Planned Phase 2 &amp; OR-Tools loops separate from operating service:</strong> {_esc(DISCLOSURE_PLANNED_SEPARATION)}</li>
      <li><strong>OpenStreetMap Attribution (ODbL-1.0):</strong> {_esc(DISCLOSURE_OSM_ODBL)}</li>
      <li><strong>Expired GTFS Calendars ({len(expired_cals)}):</strong> {exp_list_html}</li>
    </ul>
  </section>

  <h2>1. Citywide Transit Coverage Summary (active_only vs. all_including_expired)</h2>
  <table>
    <thead>
      <tr><th>Calendar Mode</th><th>Window</th><th>Walk Ring</th><th>Active Stops</th><th>Frequent Stops (≥4/hr)</th><th>Area Any %</th><th>Area Frequent %</th><th>Pop Any %</th><th>Pop Frequent %</th></tr>
    </thead>
    <tbody>
      {city_tbody}
    </tbody>
  </table>

  <h2>2. GCC vs. Outer CMA Regional Screening Summary</h2>
  <table>
    <thead>
      <tr><th>Calendar Mode</th><th>Jurisdiction</th><th>Window</th><th>Walk Ring</th><th>Area km²</th><th>Modelled Pop</th><th>Area Any %</th><th>Area Frequent %</th><th>Pop Any %</th><th>Pop Frequent %</th></tr>
    </thead>
    <tbody>
      {outer_tbody}
    </tbody>
  </table>

  <h2>3. Top 15 Underserved GCC Wards (800 m · Weekday AM · active_only)</h2>
  <table>
    <thead>
      <tr><th>Rank</th><th>Ward</th><th>Zone</th><th>Area (km²)</th><th>Modelled 2025 Pop</th><th>Frequent Pop %</th><th>Frequent Area %</th><th>Any Service Area %</th></tr>
    </thead>
    <tbody>
      {underserved_tbody}
    </tbody>
  </table>

  <h2>4. Top 15 Wait-Time Gap Wards (any_service_area_pct - frequent_service_area_pct · 800 m · Weekday AM · active_only)</h2>
  <table>
    <thead>
      <tr><th>Rank</th><th>Ward</th><th>Zone</th><th>Any Service Area %</th><th>Frequent Service Area %</th><th>Wait-Time Gap (pp)</th><th>Frequent Pop %</th></tr>
    </thead>
    <tbody>
      {wait_gap_tbody}
    </tbody>
  </table>

  <h2>5. Top 15 Late-Evening Service Drop-Off Wards (weekday_am → late_evening · 800 m)</h2>
  <table>
    <thead>
      <tr><th>Rank</th><th>Ward</th><th>Zone</th><th>Weekday AM Frequent Area %</th><th>Late Evening Frequent Area %</th><th>Evening Drop-Off (pp)</th></tr>
    </thead>
    <tbody>
      {dropoff_tbody}
    </tbody>
  </table>

  <h2>6. Proposed MTC Mini-Bus Feeder Loops (OR-Tools Simulation — Separate from Operating Service)</h2>
  <div class="sim-banner">
    <strong>Disclosure:</strong> Planned Phase 2 &amp; OR-Tools loops separate from operating service. Synthesized OR-Tools feeder loops are planning proposals and are never merged into operating GTFS service counts.
  </div>
  <table>
    <thead>
      <tr><th>Scenario</th><th>Hub Station</th><th>Operator</th><th>Prior Feeder Grade</th><th>Stops Visited</th><th>Road Length</th><th>Cycle Time</th><th>Modelled Demand Served</th></tr>
    </thead>
    <tbody>
      {feeder_tbody}
    </tbody>
  </table>

  <h2>7. CMRL Phase 2 Planned Corridors Impact ({_esc(PHASE2_SIMULATION_TAG)})</h2>
  <div class="sim-banner">
    <strong>Simulation Tag (<span class="mono">{_esc(PHASE2_SIMULATION_TAG)}</span>):</strong> Planned Phase 2 &amp; OR-Tools loops separate from operating service. CMRL Phase 2 corridors are under construction and evaluated strictly as a non-operating simulation.
  </div>
  <table>
    <thead>
      <tr><th>Scenario Tag</th><th>Walk Ring</th><th>P1 Stations</th><th>P2 Planned Stations</th><th>Baseline Area %</th><th>Combined Area %</th><th>Incremental Area</th><th>Incremental Modelled Pop</th><th>Wards Gaining Access</th></tr>
    </thead>
    <tbody>
      {phase2_tbody}
    </tbody>
  </table>

  <h2>8. OpenStreetMap Street-Network vs. Euclidean Walkshed Barrier Audit (ODbL-1.0)</h2>
  <div class="sim-banner">
    <strong>Attribution:</strong> {_esc(OSM_ODBL_ATTRIBUTION)} — Context-only street-network barrier audit.
  </div>
  <table>
    <thead>
      <tr><th>Corridor Preset</th><th>Walk Ring</th><th>Snapped Stops</th><th>Straight-Line Area</th><th>Street-Network Area</th><th>Network / Euclidean Ratio</th><th>Barrier Penalty %</th><th>Attribution</th></tr>
    </thead>
    <tbody>
      {osm_tbody}
    </tbody>
  </table>

  <h2>9. Data Provenance, Source Receipts &amp; Exclusions Ledger</h2>
  <h3>Qualified Source Receipts</h3>
  <table>
    <thead>
      <tr><th>Source Key</th><th>Licence</th><th>SHA-256</th><th>Input Rows</th><th>Accepted Rows</th><th>Excluded Rows</th><th>Retrieved (UTC)</th></tr>
    </thead>
    <tbody>
      {receipts_tbody}
    </tbody>
  </table>

  <h3>Exclusions Ledger ({len(exclusions)} total excluded records)</h3>
  <table>
    <thead>
      <tr><th>Source Key</th><th>Record ID</th><th>Reason Code</th><th>Detail</th></tr>
    </thead>
    <tbody>
      {exclusions_tbody}
    </tbody>
  </table>
</body>
</html>
"""


def export_city_report(
    db_path: Path | str = DEFAULT_DB_PATH,
    out_md: Path | str = DEFAULT_OUT_MD,
    out_html: Path | str = DEFAULT_OUT_HTML,
) -> dict[str, Any]:
    """Build city report data from DuckDB and write both Markdown and HTML reports."""
    db_file = Path(db_path)
    md_file = Path(out_md)
    html_file = Path(out_html)

    data = build_city_report_data(db_file)
    md_text = render_city_report_markdown(data)
    html_text = render_city_report_html(data)

    md_file.parent.mkdir(parents=True, exist_ok=True)
    html_file.parent.mkdir(parents=True, exist_ok=True)
    md_file.write_text(md_text, encoding="utf-8")
    html_file.write_text(html_text, encoding="utf-8")

    return {
        "db_path": str(db_file),
        "out_md": str(md_file),
        "out_html": str(html_file),
        "city_id": data["meta"]["city_id"],
        "metric_epsg": data["meta"]["metric_epsg"],
        "top_underserved_count": len(data["top_underserved_wards"]),
        "top_wait_gap_count": len(data["top_wait_gap_wards"]),
        "top_late_evening_dropoff_count": len(data["top_late_evening_dropoff_wards"]),
        "outer_cma_rows": len(data["outer_cma_summary"]),
        "proposed_feeder_loops_count": len(data["proposed_feeder_loops"]),
        "phase2_impact_rows": len(data["phase2_impact_summary"]),
        "osm_walkshed_audit_rows": len(data["osm_walkshed_audit"]),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Export publishable Chennai Transit Equity Executive Briefing (Markdown + HTML)"
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="Path to ASTER Lab DuckDB snapshot (default: data/lab/aster_chennai_lab.duckdb)",
    )
    parser.add_argument(
        "--out-md",
        type=Path,
        default=DEFAULT_OUT_MD,
        help="Output Markdown path (default: docs/chennai-transit-equity-report.md)",
    )
    parser.add_argument(
        "--out-html",
        type=Path,
        default=DEFAULT_OUT_HTML,
        help="Output HTML path (default: data/lab/chennai-transit-equity-report.html)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    summary = export_city_report(
        db_path=args.db_path,
        out_md=args.out_md,
        out_html=args.out_html,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
