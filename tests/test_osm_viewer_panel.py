"""Unit tests for surfacing osm_walkshed_audit in lab/viewer.py (/api/osm-walkshed-audit & #tab-insights)."""

from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest

import duckdb

from lab.osm_corridor_audit import OSM_ODBL_ATTRIBUTION, run_corridor_walkshed_audit
from lab.viewer import make_handler
from tests.test_osm_corridor_audit import _build_fixture_stops_and_streets

ROOT = Path(__file__).resolve().parents[1]
CITY_CONFIG_PATH = ROOT / "cities" / "chennai" / "city.config.json"
PRESETS_PATH = ROOT / "cities" / "chennai" / "presets.json"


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


class OsmViewerPanelTests(unittest.TestCase):
    def test_osm_walkshed_audit_endpoint_when_table_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "empty.duckdb"
            duckdb.connect(str(db_path)).close()

            handler_cls = make_handler(db_path, PRESETS_PATH)
            status, headers, body = _call_handler(handler_cls, "/api/osm-walkshed-audit")
            self.assertEqual(status, 200)
            self.assertIn("application/json", headers.get("content-type", ""))
            self.assertEqual(json.loads(body), [])

    def test_osm_walkshed_audit_endpoint_when_populated_orders_by_preset_and_radius(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "populated.duckdb"
            con = duckdb.connect(str(db_path))
            try:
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
                # Insert out of order to verify ORDER BY preset_id, radius_m
                sample_rows = [
                    (
                        "south-it-corridor",
                        "South IT Corridor · OMR / Sholinganallur",
                        800,
                        18,
                        3200000.0,
                        1440000.0,
                        0.45,
                        55.0,
                        OSM_ODBL_ATTRIBUTION,
                    ),
                    (
                        "central-guindy-alandur",
                        "Central Interchange · Guindy / Alandur",
                        800,
                        24,
                        2800000.0,
                        1680000.0,
                        0.60,
                        40.0,
                        OSM_ODBL_ATTRIBUTION,
                    ),
                    (
                        "central-guindy-alandur",
                        "Central Interchange · Guindy / Alandur",
                        400,
                        12,
                        900000.0,
                        585000.0,
                        0.65,
                        35.0,
                        OSM_ODBL_ATTRIBUTION,
                    ),
                    (
                        "south-it-corridor",
                        "South IT Corridor · OMR / Sholinganallur",
                        400,
                        9,
                        950000.0,
                        475000.0,
                        0.50,
                        50.0,
                        OSM_ODBL_ATTRIBUTION,
                    ),
                ]
                con.executemany(
                    "INSERT INTO osm_walkshed_audit VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    sample_rows,
                )
            finally:
                con.close()

            handler_cls = make_handler(db_path, PRESETS_PATH)
            status, headers, body = _call_handler(handler_cls, "/api/osm-walkshed-audit")
            self.assertEqual(status, 200)
            self.assertIn("application/json", headers.get("content-type", ""))
            rows = json.loads(body)
            self.assertEqual(len(rows), 4)
            ordered_keys = [(r["preset_id"], r["radius_m"]) for r in rows]
            self.assertEqual(
                ordered_keys,
                [
                    ("central-guindy-alandur", 400),
                    ("central-guindy-alandur", 800),
                    ("south-it-corridor", 400),
                    ("south-it-corridor", 800),
                ],
            )
            self.assertEqual(rows[0]["snapped_stops_count"], 12)
            self.assertAlmostEqual(rows[0]["barrier_penalty_pct"], 35.0)
            self.assertEqual(rows[0]["attribution"], OSM_ODBL_ATTRIBUTION)

    def test_osm_walkshed_audit_end_to_end_from_corridor_audit_pipeline(self) -> None:
        stops, streets_fc = _build_fixture_stops_and_streets()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            qualified_dir = tmp_path / "qualified"
            qualified_dir.mkdir(parents=True, exist_ok=True)
            (qualified_dir / "gtfs_stops.json").write_text(
                json.dumps(stops), encoding="utf-8"
            )
            streets_path = tmp_path / "streets.geojson"
            streets_path.write_text(json.dumps(streets_fc), encoding="utf-8")
            db_path = tmp_path / "aster_chennai_lab.duckdb"
            duckdb.connect(str(db_path)).close()

            run_corridor_walkshed_audit(
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                qualified_dir=qualified_dir,
                streets_geojson_path=streets_path,
                db_path=db_path,
                radii=(400, 800),
            )

            handler_cls = make_handler(db_path, PRESETS_PATH)
            status, _, body = _call_handler(handler_cls, "/api/osm-walkshed-audit")
            self.assertEqual(status, 200)
            rows = json.loads(body)
            expected_count = len(json.loads(PRESETS_PATH.read_text(encoding="utf-8"))["presets"]) * 2
            self.assertEqual(len(rows), expected_count)
            expected_order = sorted(
                (r["preset_id"], r["radius_m"]) for r in rows
            )
            self.assertEqual(
                [(r["preset_id"], r["radius_m"]) for r in rows],
                expected_order,
            )

    def test_index_html_wires_osm_audit_section_and_table_in_insights_tab(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "empty.duckdb"
            duckdb.connect(str(db_path)).close()

            handler_cls = make_handler(db_path, PRESETS_PATH)
            status, headers, body = _call_handler(handler_cls, "/")
            self.assertEqual(status, 200)
            self.assertIn("text/html", headers.get("content-type", ""))

            # Verify section heading, summary container, and table headers inside #tab-insights
            self.assertIn('id="tab-insights"', body)
            insights_start = body.index('id="tab-insights"')
            receipts_start = body.index('id="tab-receipts"')
            insights_html = body[insights_start:receipts_start]

            self.assertIn(
                "OSM Street-Network vs. Straight-Line Barrier Audit (ODbL-1.0)",
                insights_html,
            )
            self.assertIn('id="osmAuditSummary"', insights_html)
            self.assertIn(
                "<thead><tr><th>Corridor Preset</th><th>Walk Ring</th><th>Stops</th>"
                "<th>Straight-Line km²</th><th>Street-Network km²</th><th>Barrier Penalty</th></tr></thead>",
                insights_html,
            )
            self.assertIn('<tbody id="osmAuditBody"></tbody>', insights_html)

            # Verify JS fetches /api/osm-walkshed-audit and renders into the panel
            self.assertIn('fetch("/api/osm-walkshed-audit")', body)
            self.assertIn("renderOsmAudit(", body)


if __name__ == "__main__":
    unittest.main()
