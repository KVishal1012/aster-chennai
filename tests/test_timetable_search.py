"""Tests for transit timetable search by bus/train no., route name, or area."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import tempfile
import unittest

from lab.timetable_search import attach_timetable_tables, search_timetables
from lab.viewer import make_handler

ROOT = Path(__file__).resolve().parents[1]
PRESETS_PATH = ROOT / "cities" / "chennai" / "presets.json"


class TimetableSearchTests(unittest.TestCase):
    def test_timetable_search_by_number_name_area_and_viewer_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            qual_dir = tmp_path / "qualified"
            qual_dir.mkdir()

            (qual_dir / "gtfs_stops.json").write_text(
                json.dumps(
                    [
                        {"stop_id": "MTC-1", "stop_name": "Adyar Depot", "stop_lat": 13.001, "stop_lon": 80.256, "operator_id": "MTC"},
                        {"stop_id": "MTC-2", "stop_name": "Anna Square", "stop_lat": 13.065, "stop_lon": 80.285, "operator_id": "MTC"},
                    ]
                ),
                encoding="utf-8",
            )
            (qual_dir / "gtfs_routes.json").write_text(
                json.dumps(
                    [
                        {
                            "route_id": "MTC-29A",
                            "route_short_name": "29A",
                            "route_long_name": "Anna Square TO Perambur",
                            "operator_id": "MTC",
                            "mode": "bus",
                        },
                        {
                            "route_id": "MTC-21G",
                            "route_short_name": "21G",
                            "route_long_name": "Tambaram TO Broadway via Adyar",
                            "operator_id": "MTC",
                            "mode": "bus",
                        },
                    ]
                ),
                encoding="utf-8",
            )
            (qual_dir / "gtfs_calendar.json").write_text(
                json.dumps(
                    [
                        {
                            "service_id": "MTC-Reg",
                            "monday": 1,
                            "tuesday": 1,
                            "wednesday": 1,
                            "thursday": 1,
                            "friday": 1,
                            "saturday": 1,
                            "sunday": 1,
                        }
                    ]
                ),
                encoding="utf-8",
            )
            with (qual_dir / "gtfs_stop_departures.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["stop_id", "trip_id", "route_id", "service_id", "operator_id", "mode", "lifecycle", "departure_seconds"])
                for i in range(6):
                    w.writerow(["MTC-2", f"T29_{i}", "MTC-29A", "MTC-Reg", "MTC", "bus", "operating", 25200 + i * 900])
                    w.writerow(["MTC-1", f"T21_{i}", "MTC-21G", "MTC-Reg", "MTC", "bus", "operating", 28800 + i * 1200])

            db_path = tmp_path / "lab.duckdb"
            stats = attach_timetable_tables(db_path, qual_dir)
            self.assertEqual(stats["routes_catalog_rows"], 6)  # 2 routes * 3 day_types

            # 1. Search by bus number ("29A")
            by_no = search_timetables(db_path, "29A", day_type="weekday")
            self.assertEqual(len(by_no["routes"]), 1)
            self.assertEqual(by_no["routes"][0]["route_short_name"], "29A")
            self.assertEqual(by_no["routes"][0]["first_departure"], "07:00")
            self.assertEqual(by_no["routes"][0]["avg_headway_min"], 15.0)

            # 2. Search by route name ("Perambur")
            by_name = search_timetables(db_path, "Perambur", day_type="weekday")
            self.assertEqual(len(by_name["routes"]), 1)
            self.assertEqual(by_name["routes"][0]["route_short_name"], "29A")

            # 3. Search by area / stop name ("Adyar" or Tamil "அடையாறு")
            by_area = search_timetables(db_path, "அடையாறு", day_type="weekday")
            self.assertGreaterEqual(len(by_area["stops"]), 1)
            self.assertEqual(by_area["stops"][0]["stop_name"], "Adyar Depot")
            self.assertEqual(by_area["stops"][0]["routes"][0]["route_short_name"], "21G")

            # 4. Verify /api/timetable endpoint in-memory
            handler_cls = make_handler(db_path, PRESETS_PATH)
            out_buf = io.BytesIO()
            h = handler_cls.__new__(handler_cls)
            h.path = "/api/timetable?q=29A&day_type=weekday"
            h.request_version = "HTTP/1.1"
            h.requestline = "GET /api/timetable?q=29A&day_type=weekday HTTP/1.1"
            h.client_address = ("127.0.0.1", 0)
            h.command = "GET"
            h.headers = {}
            h.rfile = io.BytesIO()
            h.wfile = out_buf
            h.close_connection = True
            h.do_GET()
            _, body = out_buf.getvalue().decode("utf-8").split("\r\n\r\n", 1)
            payload = json.loads(body)
            self.assertEqual(len(payload["routes"]), 1)
            self.assertEqual(payload["routes"][0]["route_short_name"], "29A")


if __name__ == "__main__":
    unittest.main()
