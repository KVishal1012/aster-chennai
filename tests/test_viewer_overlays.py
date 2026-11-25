"""Unit tests for Lab viewer overlays, per-operator breakdown, and Ward Brief endpoints."""

from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest

import duckdb

from cities.chennai.adapters.acquire_cmrl_phase2 import qualify_cmrl_phase2
from cities.chennai.adapters.acquire_gtfs import qualify_gtfs
from cities.chennai.adapters.acquire_wards import qualify_wards
from lab.build_snapshot import build_lab_snapshot
from lab.viewer import make_handler
from tests.test_operator_brief import _write_multi_operator_gtfs
from tests.test_phase1_pipeline import (
    CITY_CONFIG_PATH,
    PRESETS_PATH,
    SOURCES_PATH,
    _write_synthetic_wards,
)

ROOT = Path(__file__).resolve().parents[1]
PHASE2_INPUT_PATH = ROOT / "cities" / "chennai" / "cmrl_phase2_planned.json"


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


class ViewerOverlaysTests(unittest.TestCase):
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
        qualify_cmrl_phase2(PHASE2_INPUT_PATH, CITY_CONFIG_PATH, SOURCES_PATH, cls.qual_dir)

        cls.db_path = cls.tmp_path / "lab.duckdb"
        build_lab_snapshot(cls.qual_dir, cls.db_path, CITY_CONFIG_PATH)

        cls.cma_path = cls.tmp_path / "CMA.geojson"
        cls.cma_path.write_text(
            json.dumps(
                {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "properties": {"name": "Chennai Metropolitan Area"},
                            "geometry": {
                                "type": "Polygon",
                                "coordinates": [
                                    [
                                        [80.0, 12.8],
                                        [80.35, 12.8],
                                        [80.35, 13.25],
                                        [80.0, 13.25],
                                        [80.0, 12.8],
                                    ]
                                ],
                            },
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        cls.phase2_path = cls.qual_dir / "cmrl_phase2_planned.json"

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmpdir.cleanup()

    def test_index_html_wires_overlays_operators_and_brief_links(self) -> None:
        handler_cls = make_handler(self.db_path, PRESETS_PATH)
        status, headers, body = _call_handler(handler_cls, "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("content-type", ""))
        self.assertIn('id="cmaToggle"', body)
        self.assertIn("CMA Boundary", body)
        self.assertIn("dashArray", body)
        self.assertIn('id="phase2Toggle"', body)
        self.assertIn("CMRL Phase 2 (Planned)", body)
        self.assertIn("PLANNED / UNDER CONSTRUCTION", body)
        self.assertIn('data-workspace="data"', body)
        self.assertIn("/api/operators", body)
        self.assertIn("/api/cma", body)
        self.assertIn("/api/cmrl-phase2", body)
        self.assertIn('/api/brief?ward=${p.ward_no}', body)
        self.assertIn('target="_blank"', body)

    def test_cma_endpoint_present_and_missing(self) -> None:
        handler_present = make_handler(
            self.db_path, PRESETS_PATH, cma_path=self.cma_path
        )
        status, headers, body = _call_handler(handler_present, "/api/cma")
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers.get("content-type", ""))
        data = json.loads(body)
        self.assertEqual(data["type"], "FeatureCollection")
        self.assertEqual(len(data["features"]), 1)

        handler_missing = make_handler(
            self.db_path, PRESETS_PATH, cma_path=self.tmp_path / "does_not_exist.geojson"
        )
        status_m, _, body_m = _call_handler(handler_missing, "/api/cma")
        self.assertEqual(status_m, 200)
        self.assertEqual(json.loads(body_m), {"type": "FeatureCollection", "features": []})

    def test_cmrl_phase2_endpoint_present_and_missing(self) -> None:
        handler_present = make_handler(
            self.db_path, PRESETS_PATH, cmrl_phase2_path=self.phase2_path
        )
        status, headers, body = _call_handler(handler_present, "/api/cmrl-phase2")
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers.get("content-type", ""))
        data = json.loads(body)
        self.assertGreaterEqual(len(data["stations"]), 30)
        self.assertIn("PLANNED", data["disclosure"])

        handler_missing = make_handler(
            self.db_path,
            PRESETS_PATH,
            cmrl_phase2_path=self.tmp_path / "missing_phase2.json",
        )
        status_m, _, body_m = _call_handler(handler_missing, "/api/cmrl-phase2")
        self.assertEqual(status_m, 200)
        self.assertEqual(json.loads(body_m), {"stations": [], "disclosure": ""})

    def test_operators_endpoint_and_missing_table_fallback(self) -> None:
        handler_cls = make_handler(self.db_path, PRESETS_PATH)

        status, _, body = _call_handler(
            handler_cls,
            "/api/operators?window_id=weekday_am&radius_m=800&calendar_mode=all_including_expired",
        )
        self.assertEqual(status, 200)
        rows = json.loads(body)
        by_op = {r["operator_id"]: r for r in rows}
        self.assertEqual(set(by_op.keys()), {"MTC", "CMRL_P1", "SRR", "MRTS"})
        self.assertEqual(by_op["CMRL_P1"]["active_stops_count"], 1)
        self.assertEqual(by_op["CMRL_P1"]["frequent_stops_count"], 1)
        self.assertIn("admin_area_frequent_pct", by_op["MTC"])
        self.assertIn("population_frequent_pct", by_op["MTC"])

        status_act, _, body_act = _call_handler(
            handler_cls,
            "/api/operators?window_id=weekday_am&radius_m=800&calendar_mode=active_only",
        )
        self.assertEqual(status_act, 200)
        by_op_act = {r["operator_id"]: r for r in json.loads(body_act)}
        self.assertEqual(by_op_act["CMRL_P1"]["active_stops_count"], 0)
        self.assertEqual(by_op_act["MTC"]["active_stops_count"], 1)

        status_bad, _, _ = _call_handler(handler_cls, "/api/operators?radius_m=abc")
        self.assertEqual(status_bad, 400)

        # Verify graceful empty list if screening_operator_summary table is missing
        no_ops_db = self.tmp_path / "no_ops.duckdb"
        no_ops_db.write_bytes(self.db_path.read_bytes())
        con = duckdb.connect(str(no_ops_db))
        try:
            con.execute("DROP TABLE screening_operator_summary")
        finally:
            con.close()

        handler_no_ops = make_handler(no_ops_db, PRESETS_PATH)
        status_empty, _, body_empty = _call_handler(
            handler_no_ops,
            "/api/operators?window_id=weekday_am&radius_m=800&calendar_mode=all_including_expired",
        )
        self.assertEqual(status_empty, 200)
        self.assertEqual(json.loads(body_empty), [])

    def test_brief_endpoint_html_and_validation(self) -> None:
        handler_cls = make_handler(self.db_path, PRESETS_PATH)

        status, headers, body = _call_handler(handler_cls, "/api/brief?ward=1")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("content-type", ""))
        self.assertIn("Ward 1 Transit Screening Brief", body)
        self.assertIn("Active vs Expired Calendar Disclosure", body)
        self.assertIn("@media print", body)

        for bad_path in (
            "/api/brief",
            "/api/brief?ward=0",
            "/api/brief?ward=201",
            "/api/brief?ward=abc",
        ):
            bad_status, _, bad_body = _call_handler(handler_cls, bad_path)
            self.assertEqual(bad_status, 400, msg=f"Expected 400 for {bad_path}")
            self.assertIn("error", json.loads(bad_body))


if __name__ == "__main__":
    unittest.main()
