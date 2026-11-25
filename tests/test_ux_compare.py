"""Unit tests for Lab viewer UX upgrades, ward comparison, CSV export, and Insights endpoints."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import tempfile
import unittest

import duckdb

from cities.chennai.adapters.acquire_gtfs import qualify_gtfs
from cities.chennai.adapters.acquire_wards import qualify_wards
from lab.build_snapshot import build_lab_snapshot
from lab.viewer import COMPARE_WINDOWS, make_handler
from tests.test_operator_brief import _write_multi_operator_gtfs
from tests.test_phase1_pipeline import (
    CITY_CONFIG_PATH,
    PRESETS_PATH,
    SOURCES_PATH,
    _write_synthetic_wards,
)


def _call_handler(handler_cls: type, path: str) -> tuple[int, dict[str, str], str]:
    """Invoke LabHandler.do_GET in memory without binding a TCP socket."""
    out_buf = io.BytesIO()
    h = handler_cls.__new__(handler_cls)
    h.path = path
    h.request_version = "HTTP/1.1"
    h.requestline = f"GET {path} HTTP/1.1"
    h.client_address = ("127.0.0.1", 0)
    h.command = "GET"
    h.headers = {}
    h.rfile = io.BytesIO()
    h.wfile = out_buf
    h.close_connection = True
    h.do_GET()

    raw = out_buf.getvalue().decode("utf-8")
    head, body = raw.split("\r\n\r\n", 1)
    lines = head.split("\r\n")
    status_code = int(lines[0].split(" ", 2)[1])
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return status_code, headers, body


class ViewerUxCompareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.tmp_path = Path(cls._tmpdir.name)

        raw_gtfs = cls.tmp_path / "gtfs.zip"
        _write_multi_operator_gtfs(raw_gtfs)
        raw_bounds = cls.tmp_path / "bounds"
        _write_synthetic_wards(raw_bounds)

        cls.qual_dir = cls.tmp_path / "qualified"
        qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, cls.qual_dir)
        qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, cls.qual_dir)

        cls.db_path = cls.tmp_path / "lab.duckdb"
        build_lab_snapshot(cls.qual_dir, cls.db_path, CITY_CONFIG_PATH)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmpdir.cleanup()

    def test_index_html_contains_ux_compare_csv_and_insights_controls(self) -> None:
        handler_cls = make_handler(self.db_path, PRESETS_PATH)
        status, headers, body = _call_handler(handler_cls, "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("content-type", ""))

        # Wards search, zone filter I..XV, sortable headers including Gap, CSV button, row zoom
        self.assertIn('id="wardSearch"', body)
        self.assertIn('id="zoneFilter"', body)
        for roman in ("I", "II", "V", "X", "XV"):
            self.assertIn(f'<option value="{roman}">Zone {roman}', body)
        for sort_key in (
            "ward_no",
            "area_km2",
            "any_service_area_pct",
            "frequent_service_area_pct",
            "gap_pct",
            "frequent_service_pop_pct",
        ):
            self.assertIn(f'data-sort="{sort_key}"', body)
        self.assertIn('id="exportCsvBtn"', body)
        self.assertIn("/api/export-wards.csv", body)
        self.assertIn("function zoomToWard", body)
        self.assertIn("showWardInspector()", body)
        self.assertIn('id="wardInspector"', body)

        # Compare tab & Insights tab
        self.assertIn('data-workspace="wards"', body)
        self.assertIn('id="compareWardA"', body)
        self.assertIn('id="compareWardB"', body)
        self.assertIn("/api/compare", body)
        self.assertIn('data-workspace="planning"', body)
        self.assertIn("/api/feeder-audit", body)
        self.assertIn("/api/phase2-impact", body)
        self.assertIn("/api/notes", body)

    def test_compare_endpoint_returns_four_windows_and_deltas(self) -> None:
        handler_cls = make_handler(self.db_path, PRESETS_PATH)
        status, headers, body = _call_handler(
            handler_cls,
            "/api/compare?ward_a=1&ward_b=2&radius_m=800&calendar_mode=all_including_expired",
        )
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers.get("content-type", ""))
        data = json.loads(body)

        self.assertEqual(data["radius_m"], 800)
        self.assertEqual(data["calendar_mode"], "all_including_expired")
        self.assertEqual(data["windows"], list(COMPARE_WINDOWS))
        self.assertEqual(data["ward_a"]["ward_no"], 1)
        self.assertEqual(data["ward_b"]["ward_no"], 2)
        self.assertEqual(set(data["ward_a"]["metrics"].keys()), set(COMPARE_WINDOWS))
        self.assertEqual(set(data["ward_b"]["metrics"].keys()), set(COMPARE_WINDOWS))
        self.assertEqual(len(data["comparison"]), 4)

        for row in data["comparison"]:
            self.assertIn(row["window_id"], COMPARE_WINDOWS)
            ma = row["ward_a"]
            mb = row["ward_b"]
            self.assertIsNotNone(ma)
            self.assertIsNotNone(mb)
            self.assertAlmostEqual(
                ma["gap_pct"],
                round(ma["any_service_area_pct"] - ma["frequent_service_area_pct"], 2),
                places=2,
            )
            self.assertAlmostEqual(
                row["delta_frequent_area_pct"],
                round(ma["frequent_service_area_pct"] - mb["frequent_service_area_pct"], 2),
                places=2,
            )

    def test_compare_endpoint_validation(self) -> None:
        handler_cls = make_handler(self.db_path, PRESETS_PATH)
        for bad_path in (
            "/api/compare",
            "/api/compare?ward_a=1",
            "/api/compare?ward_a=0&ward_b=2",
            "/api/compare?ward_a=1&ward_b=201",
            "/api/compare?ward_a=abc&ward_b=2",
            "/api/compare?ward_a=1&ward_b=2&radius_m=bad",
        ):
            status, _, body = _call_handler(handler_cls, bad_path)
            self.assertEqual(status, 400, msg=f"Expected 400 for {bad_path}")
            self.assertIn("error", json.loads(body))

    def test_export_wards_csv_endpoint(self) -> None:
        handler_cls = make_handler(self.db_path, PRESETS_PATH)
        status, headers, body = _call_handler(
            handler_cls,
            "/api/export-wards.csv?window_id=weekday_am&radius_m=800&calendar_mode=all_including_expired",
        )
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers.get("content-type", ""))
        self.assertIn("attachment; filename=", headers.get("content-disposition", ""))

        rows = list(csv.DictReader(io.StringIO(body)))
        self.assertEqual(len(rows), 200)
        self.assertEqual(rows[0]["ward_no"], "1")
        self.assertEqual(rows[-1]["ward_no"], "200")
        for col in (
            "ward_no",
            "zone_no",
            "zone_name",
            "area_km2",
            "any_service_area_pct",
            "frequent_service_area_pct",
            "gap_pct",
            "frequent_service_pop_pct",
        ):
            self.assertIn(col, rows[0])

        any_v = float(rows[0]["any_service_area_pct"])
        freq_v = float(rows[0]["frequent_service_area_pct"])
        self.assertAlmostEqual(float(rows[0]["gap_pct"]), round(any_v - freq_v, 2), places=2)

        bad_status, _, _ = _call_handler(handler_cls, "/api/export-wards.csv?radius_m=xyz")
        self.assertEqual(bad_status, 400)

    def test_optional_intel_and_notes_endpoints_missing_and_present(self) -> None:
        # 1. Missing tables -> graceful empty defaults
        handler_missing = make_handler(self.db_path, PRESETS_PATH)

        st_f, _, body_f = _call_handler(handler_missing, "/api/feeder-audit")
        self.assertEqual(st_f, 200)
        self.assertEqual(json.loads(body_f), [])

        st_p, _, body_p = _call_handler(handler_missing, "/api/phase2-impact")
        self.assertEqual(st_p, 200)
        self.assertEqual(json.loads(body_p), {})

        st_n, _, body_n = _call_handler(handler_missing, "/api/notes")
        self.assertEqual(st_n, 200)
        self.assertEqual(json.loads(body_n), [])

        # 2. Populated tables -> returns structured rows
        enriched_db = self.tmp_path / "enriched.duckdb"
        enriched_db.write_bytes(self.db_path.read_bytes())
        con = duckdb.connect(str(enriched_db))
        try:
            con.execute(
                """
                CREATE TABLE feeder_audit (
                    stop_id VARCHAR,
                    stop_name VARCHAR,
                    operator_id VARCHAR,
                    bus_stops_count INTEGER,
                    frequent_bus_stops_count INTEGER,
                    feeder_grade VARCHAR
                )
                """
            )
            con.execute(
                "INSERT INTO feeder_audit VALUES ('CMRL-1', 'Central Metro', 'CMRL_P1', 5, 4, 'strong')"
            )
            con.execute(
                """
                CREATE TABLE phase2_impact_summary (
                    radius_m INTEGER,
                    baseline_area_pct DOUBLE,
                    with_phase2_area_pct DOUBLE,
                    delta_area_pct DOUBLE,
                    scenario VARCHAR
                )
                """
            )
            con.execute(
                "INSERT INTO phase2_impact_summary VALUES (800, 12.5, 29.0, 16.5, 'planned_under_construction_simulation')"
            )
            con.execute(
                """
                CREATE TABLE phase2_impact_wards (
                    ward_no INTEGER,
                    zone_no VARCHAR,
                    radius_m INTEGER,
                    delta_area_pct DOUBLE,
                    scenario VARCHAR
                )
                """
            )
            con.execute(
                "INSERT INTO phase2_impact_wards VALUES (42, 'IV', 800, 35.0, 'planned_under_construction_simulation')"
            )
            con.execute(
                """
                CREATE TABLE rwa_field_notes (
                    note_id VARCHAR,
                    ward_no INTEGER,
                    stop_id VARCHAR,
                    category VARCHAR,
                    note_text VARCHAR,
                    reporter VARCHAR,
                    created_at_utc VARCHAR
                )
                """
            )
            con.execute(
                "INSERT INTO rwa_field_notes VALUES ('n1', 1, 'MTC-100', 'missing_shelter', 'No shade at bus bay', 'RWA-1', '2026-11-21T00:00:00Z')"
            )
            con.execute(
                "INSERT INTO rwa_field_notes VALUES ('n2', 2, '', 'waterlogging', 'Flooding after rain', 'RWA-2', '2026-11-21T00:05:00Z')"
            )
        finally:
            con.close()

        handler_present = make_handler(enriched_db, PRESETS_PATH)

        st_f2, _, body_f2 = _call_handler(handler_present, "/api/feeder-audit")
        self.assertEqual(st_f2, 200)
        feeder_rows = json.loads(body_f2)
        self.assertEqual(len(feeder_rows), 1)
        self.assertEqual(feeder_rows[0]["feeder_grade"], "strong")

        st_p2, _, body_p2 = _call_handler(handler_present, "/api/phase2-impact")
        self.assertEqual(st_p2, 200)
        impact = json.loads(body_p2)
        self.assertEqual(len(impact["summary"]), 1)
        self.assertEqual(impact["summary"][0]["delta_area_pct"], 16.5)
        self.assertEqual(len(impact["wards"]), 1)
        self.assertEqual(impact["wards"][0]["ward_no"], 42)

        st_n2, _, body_n2 = _call_handler(handler_present, "/api/notes")
        self.assertEqual(st_n2, 200)
        self.assertEqual(len(json.loads(body_n2)), 2)

        st_n_w1, _, body_n_w1 = _call_handler(handler_present, "/api/notes?ward=1")
        self.assertEqual(st_n_w1, 200)
        notes_w1 = json.loads(body_n_w1)
        self.assertEqual(len(notes_w1), 1)
        self.assertEqual(notes_w1[0]["category"], "missing_shelter")

        st_n_bad, _, _ = _call_handler(handler_present, "/api/notes?ward=abc")
        self.assertEqual(st_n_bad, 400)


if __name__ == "__main__":
    unittest.main()
