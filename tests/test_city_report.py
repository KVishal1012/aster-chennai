"""Unit tests for the Chennai Transit Equity Executive Briefing Generator (`lab/export_city_report.py`)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import duckdb

from lab.export_city_report import (
    DEFAULT_OUT_HTML,
    DEFAULT_OUT_MD,
    OSM_ODBL_ATTRIBUTION,
    PHASE2_SIMULATION_TAG,
    build_city_report_data,
    build_parser,
    export_city_report,
    render_city_report_html,
    render_city_report_markdown,
)

ROOT = Path(__file__).resolve().parents[1]


def _create_synthetic_report_duckdb(
    db_path: Path,
    *,
    include_optional_tables: bool = True,
    include_worldpop: bool = True,
    num_wards: int = 20,
) -> None:
    """Create a synthetic ASTER Lab DuckDB snapshot with core and optional tables."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    con = duckdb.connect(str(db_path))
    try:
        con.execute(
            """
            CREATE TABLE snapshot_meta (
                city_id VARCHAR,
                metric_epsg VARCHAR,
                built_at_utc VARCHAR,
                edition VARCHAR,
                worldpop_attached BOOLEAN
            )
            """
        )
        con.execute(
            "INSERT INTO snapshot_meta VALUES ('in-tn-chennai', 'EPSG:32644', '2026-11-23T12:00:00+00:00', 'ASTER_LAB_PRIVATE', ?)",
            [include_worldpop],
        )

        con.execute(
            """
            CREATE TABLE source_receipts (
                source_key VARCHAR,
                retrieved_at_utc VARCHAR,
                sha256 VARCHAR,
                byte_size BIGINT,
                upstream_url VARCHAR,
                licence VARCHAR,
                row_count_input BIGINT,
                row_count_accepted BIGINT,
                row_count_excluded BIGINT
            )
            """
        )
        con.executemany(
            "INSERT INTO source_receipts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "chennai_unified_gtfs",
                    "2026-11-23T10:00:00+00:00",
                    "a" * 64,
                    123456,
                    "https://cumta.tn.gov.in/gtfs.zip",
                    "CC-BY-4.0",
                    4000,
                    3980,
                    20,
                ),
                (
                    "gcc_wards_200",
                    "2026-11-23T10:05:00+00:00",
                    "b" * 64,
                    65432,
                    "https://chennaicorporation.gov.in/wards.geojson",
                    "ODbL-1.0",
                    200,
                    200,
                    0,
                ),
            ],
        )

        con.execute(
            """
            CREATE TABLE exclusions_ledger (
                source_key VARCHAR,
                source_record_id VARCHAR,
                reason_code VARCHAR,
                detail VARCHAR
            )
            """
        )
        con.executemany(
            "INSERT INTO exclusions_ledger VALUES (?, ?, ?, ?)",
            [
                (
                    "chennai_unified_gtfs",
                    "STOP-BAD-01",
                    "OUT_OF_BOUNDS_COORDINATES",
                    "Stop coordinates outside Chennai bounding box",
                ),
                (
                    "chennai_unified_gtfs",
                    "TRIP-ORPHAN-02",
                    "UNREFERENCED_CALENDAR",
                    "Trip service_id missing from calendar.txt",
                ),
            ],
        )

        con.execute(
            """
            CREATE TABLE expired_calendars (
                service_id VARCHAR,
                start_date VARCHAR,
                end_date VARCHAR
            )
            """
        )
        con.execute(
            "INSERT INTO expired_calendars VALUES ('CMRL-WD', '20210420', '20211231')"
        )

        con.execute(
            """
            CREATE TABLE screening_city_summary (
                calendar_mode VARCHAR,
                city_id VARCHAR,
                metric_epsg VARCHAR,
                window_id VARCHAR,
                window_label VARCHAR,
                radius_m INTEGER,
                active_stops_count INTEGER,
                frequent_stops_count INTEGER,
                admin_area_any_pct DOUBLE,
                admin_area_frequent_pct DOUBLE,
                population_any_pct DOUBLE,
                population_frequent_pct DOUBLE
            )
            """
        )
        city_rows = [
            (
                "active_only",
                "in-tn-chennai",
                "EPSG:32644",
                "weekday_am",
                "Weekday AM (07–09)",
                800,
                2100,
                840,
                84.5,
                61.2,
                88.0 if include_worldpop else None,
                67.4 if include_worldpop else None,
            ),
            (
                "active_only",
                "in-tn-chennai",
                "EPSG:32644",
                "late_evening",
                "Late Evening (21–23)",
                800,
                1450,
                310,
                71.0,
                32.5,
                76.2 if include_worldpop else None,
                38.1 if include_worldpop else None,
            ),
            (
                "all_including_expired",
                "in-tn-chennai",
                "EPSG:32644",
                "weekday_am",
                "Weekday AM (07–09)",
                800,
                2142,
                882,
                86.1,
                65.8,
                89.5 if include_worldpop else None,
                72.0 if include_worldpop else None,
            ),
        ]
        con.executemany(
            "INSERT INTO screening_city_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            city_rows,
        )

        con.execute(
            """
            CREATE TABLE screening_ward_metrics (
                calendar_mode VARCHAR,
                unit_id VARCHAR,
                ward_no INTEGER,
                zone_no VARCHAR,
                zone_name VARCHAR,
                window_id VARCHAR,
                radius_m INTEGER,
                area_km2 DOUBLE,
                any_service_area_pct DOUBLE,
                frequent_service_area_pct DOUBLE,
                population_modelled DOUBLE,
                any_service_pop_pct DOUBLE,
                frequent_service_pop_pct DOUBLE
            )
            """
        )

        ward_rows = []
        for w in range(1, num_wards + 1):
            # Vary metrics deterministically across wards 1..num_wards:
            # - Lower ward_no => lower frequent_service_pop_pct and frequent_service_area_pct
            # - Higher ward_no => larger wait gap (any_service_area_pct - frequent_service_area_pct)
            #   and larger late_evening dropoff
            freq_area_am = round(10.0 + w * 2.5, 2)
            wait_gap = round(5.0 + w * 1.2, 2)
            any_area_am = round(min(100.0, freq_area_am + wait_gap), 2)
            freq_pop_am = round(8.0 + w * 2.6, 2) if include_worldpop else None
            any_pop_am = (
                round(min(100.0, (freq_pop_am or 0.0) + wait_gap), 2)
                if include_worldpop
                else None
            )
            pop_mod = float(25000 + w * 1000) if include_worldpop else 0.0

            # Late evening frequent service drops more for higher ward numbers
            dropoff = round(4.0 + w * 1.5, 2)
            freq_area_late = round(max(0.0, freq_area_am - dropoff), 2)
            freq_pop_late = (
                round(max(0.0, (freq_pop_am or 0.0) - dropoff), 2)
                if include_worldpop
                else None
            )

            for mode in ("active_only", "all_including_expired"):
                mode_boost = 2.0 if mode == "all_including_expired" else 0.0
                ward_rows.append(
                    (
                        mode,
                        f"GCC_WARD_{w:03d}",
                        w,
                        f"Z{((w - 1) % 15) + 1}",
                        f"Zone {((w - 1) % 15) + 1}",
                        "weekday_am",
                        800,
                        round(1.5 + w * 0.1, 2),
                        round(min(100.0, any_area_am + mode_boost), 2),
                        round(min(100.0, freq_area_am + mode_boost), 2),
                        pop_mod,
                        any_pop_am,
                        freq_pop_am,
                    )
                )
                ward_rows.append(
                    (
                        mode,
                        f"GCC_WARD_{w:03d}",
                        w,
                        f"Z{((w - 1) % 15) + 1}",
                        f"Zone {((w - 1) % 15) + 1}",
                        "late_evening",
                        800,
                        round(1.5 + w * 0.1, 2),
                        round(min(100.0, any_area_am * 0.85), 2),
                        freq_area_late,
                        pop_mod,
                        any_pop_am,
                        freq_pop_late,
                    )
                )

        con.executemany(
            "INSERT INTO screening_ward_metrics VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ward_rows,
        )

        if include_optional_tables:
            con.execute(
                """
                CREATE TABLE screening_outer_cma_summary (
                    calendar_mode VARCHAR,
                    jurisdiction_id VARCHAR,
                    unit_id VARCHAR,
                    city_id VARCHAR,
                    metric_epsg VARCHAR,
                    window_id VARCHAR,
                    window_label VARCHAR,
                    radius_m INTEGER,
                    area_km2 DOUBLE,
                    population_modelled DOUBLE,
                    active_stops_count INTEGER,
                    frequent_stops_count INTEGER,
                    admin_area_any_pct DOUBLE,
                    admin_area_frequent_pct DOUBLE,
                    population_any_pct DOUBLE,
                    population_frequent_pct DOUBLE
                )
                """
            )
            con.execute(
                """
                INSERT INTO screening_outer_cma_summary VALUES (
                    'active_only', 'in-tn-cma-other', 'CMA_OUTER_RING', 'in-tn-chennai',
                    'EPSG:32644', 'weekday_am', 'Weekday AM (07–09)', 800,
                    762.4, 3450000.0, 680, 195, 42.3, 18.7, 54.1, 26.4
                )
                """
            )

            con.execute(
                """
                CREATE TABLE proposed_feeder_loops (
                    scenario VARCHAR,
                    hub_stop_id VARCHAR,
                    hub_stop_name VARCHAR,
                    hub_operator_id VARCHAR,
                    feeder_grade_before VARCHAR,
                    stops_visited INTEGER,
                    estimated_road_length_km DOUBLE,
                    estimated_cycle_minutes DOUBLE,
                    demand_served_modelled DOUBLE,
                    demand_source VARCHAR,
                    geometry_json VARCHAR
                )
                """
            )
            con.executemany(
                "INSERT INTO proposed_feeder_loops VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        "proposed_ortools_feeder",
                        "SRR-PERUNGALATHUR",
                        "Perungalathur Suburban",
                        "SRR",
                        "isolated",
                        6,
                        5.4,
                        18.5,
                        14200.0,
                        "worldpop_2025_100m",
                        json.dumps({"type": "LineString", "coordinates": [[80.09, 12.90], [80.10, 12.91]]}),
                    ),
                    (
                        "proposed_ortools_feeder",
                        "CMRL-AIRPORT",
                        "Chennai Airport Metro",
                        "CMRL_P1",
                        "weak",
                        5,
                        4.8,
                        16.0,
                        9800.0,
                        "worldpop_2025_100m",
                        json.dumps({"type": "LineString", "coordinates": [[80.16, 12.98], [80.17, 12.99]]}),
                    ),
                ],
            )

            con.execute(
                """
                CREATE TABLE phase2_impact_summary (
                    scenario VARCHAR,
                    city_id VARCHAR,
                    metric_epsg VARCHAR,
                    radius_m INTEGER,
                    baseline_stations_count INTEGER,
                    phase2_stations_count INTEGER,
                    combined_stations_count INTEGER,
                    total_area_km2 DOUBLE,
                    baseline_area_km2 DOUBLE,
                    combined_area_km2 DOUBLE,
                    incremental_area_km2 DOUBLE,
                    baseline_area_pct DOUBLE,
                    combined_area_pct DOUBLE,
                    incremental_area_pct DOUBLE,
                    total_population_modelled DOUBLE,
                    baseline_population DOUBLE,
                    combined_population DOUBLE,
                    incremental_population DOUBLE,
                    baseline_pop_pct DOUBLE,
                    combined_pop_pct DOUBLE,
                    incremental_pop_pct DOUBLE,
                    wards_gaining_access_count INTEGER
                )
                """
            )
            con.execute(
                """
                INSERT INTO phase2_impact_summary VALUES (
                    'planned_under_construction_simulation', 'in-tn-chennai', 'EPSG:32644',
                    800, 42, 34, 76, 426.0, 58.4, 119.8, 61.4,
                    13.71, 28.12, 14.41, 6800000.0, 1120000.0, 2310000.0, 1190000.0,
                    16.47, 33.97, 17.50, 74
                )
                """
            )

            con.execute(
                """
                CREATE TABLE osm_walkshed_audit (
                    preset_id VARCHAR,
                    label VARCHAR,
                    radius_m INTEGER,
                    snapped_stops_count INTEGER,
                    euclidean_area_m2 DOUBLE,
                    network_area_m2 DOUBLE,
                    network_to_euclidean_ratio DOUBLE,
                    barrier_penalty_pct DOUBLE,
                    attribution VARCHAR
                )
                """
            )
            con.execute(
                """
                INSERT INTO osm_walkshed_audit VALUES (
                    'omr_it_corridor', 'OMR / Buckingham Canal IT Corridor', 800,
                    14, 4200000.0, 2604000.0, 0.62, 38.0,
                    '© OpenStreetMap contributors (ODbL-1.0)'
                )
                """
            )
    finally:
        con.close()


class CityReportTests(unittest.TestCase):
    def test_build_city_report_data_with_all_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "aster_chennai_lab.duckdb"
            _create_synthetic_report_duckdb(
                db_path, include_optional_tables=True, include_worldpop=True, num_wards=20
            )

            data = build_city_report_data(db_path)

            # Meta, receipts, exclusions, expired calendars
            self.assertEqual(data["meta"]["city_id"], "in-tn-chennai")
            self.assertEqual(data["meta"]["metric_epsg"], "EPSG:32644")
            self.assertTrue(data["meta"]["worldpop_attached"])
            self.assertEqual(len(data["source_receipts"]), 2)
            self.assertEqual(len(data["exclusions_ledger"]), 2)
            self.assertEqual(len(data["expired_calendars"]), 1)
            self.assertEqual(data["expired_calendars"][0]["service_id"], "CMRL-WD")

            # City summary modes
            self.assertEqual(len(data["city_summary"]["active_only"]), 2)
            self.assertEqual(len(data["city_summary"]["all_including_expired"]), 1)

            # Outer CMA summary
            self.assertEqual(len(data["outer_cma_summary"]), 1)
            self.assertEqual(
                data["outer_cma_summary"][0]["jurisdiction_id"], "in-tn-cma-other"
            )

            # Top 15 underserved wards (lowest frequent_service_pop_pct at 800m weekday_am active_only)
            underserved = data["top_underserved_wards"]
            self.assertEqual(len(underserved), 15)
            self.assertEqual([w["ward_no"] for w in underserved], list(range(1, 16)))
            self.assertLess(
                underserved[0]["frequent_service_pop_pct"],
                underserved[-1]["frequent_service_pop_pct"],
            )

            # Top 15 wait-gap wards (highest any_service_area_pct - frequent_service_area_pct)
            wait_gap = data["top_wait_gap_wards"]
            self.assertEqual(len(wait_gap), 15)
            self.assertEqual(wait_gap[0]["ward_no"], 20)
            self.assertGreater(
                wait_gap[0]["wait_gap_area_pct"],
                wait_gap[-1]["wait_gap_area_pct"],
            )

            # Top 15 late-evening drop-off wards
            late_drop = data["top_late_evening_dropoff_wards"]
            self.assertEqual(len(late_drop), 15)
            self.assertEqual(late_drop[0]["ward_no"], 20)
            self.assertGreater(
                late_drop[0]["frequent_area_dropoff_pct"],
                late_drop[-1]["frequent_area_dropoff_pct"],
            )

            # Proposed feeder loops
            self.assertEqual(len(data["proposed_feeder_loops"]), 2)
            self.assertEqual(
                data["proposed_feeder_loops"][0]["hub_stop_id"], "SRR-PERUNGALATHUR"
            )

            # Phase 2 impact summary strictly tagged planned_under_construction_simulation
            self.assertEqual(len(data["phase2_impact_summary"]), 1)
            for row in data["phase2_impact_summary"]:
                self.assertEqual(row["scenario"], PHASE2_SIMULATION_TAG)

            # OSM walkshed audit carries ODbL-1.0 attribution
            self.assertEqual(len(data["osm_walkshed_audit"]), 1)
            for row in data["osm_walkshed_audit"]:
                self.assertIn("ODbL-1.0", row["attribution"])

    def test_build_city_report_data_handles_missing_optional_tables_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "minimal_lab.duckdb"
            _create_synthetic_report_duckdb(
                db_path,
                include_optional_tables=False,
                include_worldpop=False,
                num_wards=6,
            )

            data = build_city_report_data(db_path)

            self.assertFalse(data["meta"]["worldpop_attached"])
            self.assertEqual(data["outer_cma_summary"], [])
            self.assertEqual(data["proposed_feeder_loops"], [])
            self.assertEqual(data["phase2_impact_summary"], [])
            self.assertEqual(data["osm_walkshed_audit"], [])
            # Falls back to frequent_service_area_pct when frequent_service_pop_pct is NULL
            self.assertEqual(len(data["top_underserved_wards"]), 6)
            self.assertEqual(
                [w["ward_no"] for w in data["top_underserved_wards"]],
                [1, 2, 3, 4, 5, 6],
            )

            md_text = render_city_report_markdown(data)
            html_text = render_city_report_html(data)
            self.assertIn("Scheduled != Observed", md_text)
            self.assertIn("Scheduled != Observed", html_text)

    def test_render_markdown_and_html_contain_all_disclosures_and_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "aster_chennai_lab.duckdb"
            _create_synthetic_report_duckdb(
                db_path, include_optional_tables=True, include_worldpop=True, num_wards=18
            )
            data = build_city_report_data(db_path)

            md_text = render_city_report_markdown(data)
            html_text = render_city_report_html(data)

            required_phrases = [
                "Scheduled != Observed",
                "Modelled 2025 WorldPop estimates",
                "Planned Phase 2 & OR-Tools loops separate from operating service",
                PHASE2_SIMULATION_TAG,
                "ODbL-1.0",
                "CMRL-WD",
                "Perungalathur Suburban",
                "OMR / Buckingham Canal IT Corridor",
                "in-tn-cma-other",
                "OUT_OF_BOUNDS_COORDINATES",
            ]
            for phrase in required_phrases:
                self.assertIn(phrase, md_text, f"Markdown missing {phrase!r}")

            for html_phrase in [
                "Scheduled != Observed",
                "Modelled 2025 WorldPop estimates",
                "Planned Phase 2 &amp; OR-Tools loops separate from operating service",
                PHASE2_SIMULATION_TAG,
                "ODbL-1.0",
                "CMRL-WD",
                "Perungalathur Suburban",
                "OMR / Buckingham Canal IT Corridor",
                "in-tn-cma-other",
                "OUT_OF_BOUNDS_COORDINATES",
                "<!doctype html>",
            ]:
                self.assertIn(html_phrase, html_text, f"HTML missing {html_phrase!r}")

    def test_cli_defaults_and_end_to_end_execution(self) -> None:
        parser = build_parser()
        default_args = parser.parse_args([])
        self.assertEqual(default_args.out_md, DEFAULT_OUT_MD)
        self.assertEqual(default_args.out_html, DEFAULT_OUT_HTML)
        self.assertTrue(
            str(default_args.out_md).endswith("docs/chennai-transit-equity-report.md")
        )
        self.assertTrue(
            str(default_args.out_html).endswith(
                "data/lab/chennai-transit-equity-report.html"
            )
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "aster_chennai_lab.duckdb"
            out_md = tmp_path / "docs" / "chennai-transit-equity-report.md"
            out_html = tmp_path / "data" / "lab" / "chennai-transit-equity-report.html"

            _create_synthetic_report_duckdb(
                db_path, include_optional_tables=True, include_worldpop=True, num_wards=20
            )

            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "lab.export_city_report",
                    "--db-path",
                    str(db_path),
                    "--out-md",
                    str(out_md),
                    "--out-html",
                    str(out_html),
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["top_underserved_count"], 15)
            self.assertEqual(payload["top_wait_gap_count"], 15)
            self.assertEqual(payload["top_late_evening_dropoff_count"], 15)
            self.assertTrue(out_md.is_file())
            self.assertTrue(out_html.is_file())
            self.assertIn(OSM_ODBL_ATTRIBUTION, out_md.read_text(encoding="utf-8"))
            self.assertIn(PHASE2_SIMULATION_TAG, out_html.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
