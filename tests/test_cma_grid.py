"""Tests for Outer-CMA 1 km^2 metric grid adapter, screening, and viewer endpoint."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import tempfile
import unittest

import duckdb

from cities.chennai.adapters.acquire_cma_grid import build_outer_cma_grid
from lab.cma_grid_screening import attach_cma_grid_tables
from lab.viewer import make_handler

ROOT = Path(__file__).resolve().parents[1]
CITY_CONFIG_PATH = ROOT / "cities" / "chennai" / "city.config.json"
PRESETS_PATH = ROOT / "cities" / "chennai" / "presets.json"


class OuterCmaGridTests(unittest.TestCase):
    def test_build_grid_screen_and_viewer_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            qual_dir = tmp_path / "qualified"
            qual_dir.mkdir()

            # Synthetic Outer CMA polygon (~3 km x 3 km near Tambaram)
            cma_outer = {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"source_record_id": "CMA-OUTER"},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[80.10, 12.92], [80.13, 12.92], [80.13, 12.95], [80.10, 12.95], [80.10, 12.92]]],
                        },
                    }
                ],
            }
            cma_outer_path = qual_dir / "cma_outer.geojson"
            cma_outer_path.write_text(json.dumps(cma_outer), encoding="utf-8")

            grid_out = qual_dir / "cma_outer_grid_1km.geojson"
            res = build_outer_cma_grid(cma_outer_path, CITY_CONFIG_PATH, grid_out, cell_size_m=1000)
            self.assertGreaterEqual(res["grid_cells_count"], 9)

            # Minimal GTFS stops, calendar, departures
            (qual_dir / "gtfs_stops.json").write_text(
                json.dumps([{"stop_id": "MTC-1", "stop_name": "Tambaram", "stop_lat": 12.935, "stop_lon": 80.115, "operator_id": "MTC"}]),
                encoding="utf-8",
            )
            (qual_dir / "gtfs_calendar.json").write_text(
                json.dumps([{"service_id": "MTC-Reg", "monday": 1, "tuesday": 1, "wednesday": 1, "thursday": 1, "friday": 1, "saturday": 1, "sunday": 1}]),
                encoding="utf-8",
            )
            with (qual_dir / "gtfs_stop_departures.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["stop_id", "trip_id", "route_id", "service_id", "operator_id", "mode", "lifecycle", "departure_seconds"])
                for i in range(10):
                    w.writerow(["MTC-1", f"T{i}", "MTC-R1", "MTC-Reg", "MTC", "bus", "operating", 25200 + i * 600])

            db_path = tmp_path / "lab.duckdb"
            duckdb.connect(str(db_path)).close()
            attached = attach_cma_grid_tables(db_path, CITY_CONFIG_PATH, qual_dir)
            self.assertEqual(attached["grid_cells_count"], res["grid_cells_count"])
            self.assertEqual(attached["metrics_rows"], res["grid_cells_count"] * 12)

            # Verify /api/outer-cma-grid endpoint in-memory
            handler_cls = make_handler(db_path, PRESETS_PATH)
            out_buf = io.BytesIO()
            h = handler_cls.__new__(handler_cls)
            h.path = "/api/outer-cma-grid?window_id=weekday_am&radius_m=800"
            h.request_version = "HTTP/1.1"
            h.requestline = "GET /api/outer-cma-grid?window_id=weekday_am&radius_m=800 HTTP/1.1"
            h.client_address = ("127.0.0.1", 0)
            h.command = "GET"
            h.headers = {}
            h.rfile = io.BytesIO()
            h.wfile = out_buf
            h.close_connection = True
            h.do_GET()
            _, body = out_buf.getvalue().decode("utf-8").split("\r\n\r\n", 1)
            fc = json.loads(body)
            self.assertEqual(fc["type"], "FeatureCollection")
            self.assertEqual(len(fc["features"]), res["grid_cells_count"])
            self.assertIn("Tambaram", fc["features"][0]["properties"]["subregion"])


if __name__ == "__main__":
    unittest.main()
