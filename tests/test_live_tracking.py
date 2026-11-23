"""Tests for Departing Now (IST clock) board and GTFS-RT continuous watch loop."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import tempfile
import unittest

from lab.gtfs_rt_poller import run_watch_loop
from lab.timetable_search import (
    attach_timetable_tables,
    get_departing_now_board,
    search_timetables,
)
from lab.viewer import make_handler

ROOT = Path(__file__).resolve().parents[1]
PRESETS_PATH = ROOT / "cities" / "chennai" / "presets.json"


class LiveTrackingTests(unittest.TestCase):
    def test_departing_now_ist_board_and_gtfs_rt_watch_loop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            qual_dir = tmp_path / "qualified"
            qual_dir.mkdir()

            (qual_dir / "gtfs_stops.json").write_text(
                json.dumps([{"stop_id": "MTC-1", "stop_name": "Guindy Hub", "stop_lat": 13.006, "stop_lon": 80.220, "operator_id": "MTC"}]),
                encoding="utf-8",
            )
            (qual_dir / "gtfs_routes.json").write_text(
                json.dumps([{"route_id": "MTC-21G", "route_short_name": "21G", "route_long_name": "Tambaram TO Broadway", "operator_id": "MTC", "mode": "bus"}]),
                encoding="utf-8",
            )
            (qual_dir / "gtfs_calendar.json").write_text(
                json.dumps([{"service_id": "MTC-Reg", "monday": 1, "tuesday": 1, "wednesday": 1, "thursday": 1, "friday": 1, "saturday": 1, "sunday": 1}]),
                encoding="utf-8",
            )
            with (qual_dir / "gtfs_stop_departures.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["stop_id", "trip_id", "route_id", "service_id", "operator_id", "mode", "lifecycle", "departure_seconds"])
                # 08:00 (28800), 08:10 (29400), 08:25 (30300)
                w.writerow(["MTC-1", "T1", "MTC-21G", "MTC-Reg", "MTC", "bus", "operating", 28800])
                w.writerow(["MTC-1", "T2", "MTC-21G", "MTC-Reg", "MTC", "bus", "operating", 29400])
                w.writerow(["MTC-1", "T3", "MTC-21G", "MTC-Reg", "MTC", "bus", "operating", 30300])

            db_path = tmp_path / "lab.duckdb"
            attach_timetable_tables(db_path, qual_dir)

            # Query at 08:05 IST (29100s) -> next departure is 08:10 (in 5m)
            tt = search_timetables(db_path, "21G", day_type="weekday", now_sec=29100)
            self.assertEqual(tt["routes"][0]["sample_stops"][0]["next_departures"][0], "08:10 (in 5m)")

            board = get_departing_now_board(db_path, query="21G", horizon_minutes=30, now_sec=29100, day_type="weekday")
            self.assertEqual(board["mode"], "scheduled_ist_clock")
            self.assertEqual(len(board["departures"]), 1)
            self.assertEqual(board["departures"][0]["next_departure_time"], "08:10")
            self.assertEqual(board["departures"][0]["wait_minutes"], 5)

            # Test GTFS-RT watch loop (2 polls on fixture)
            fixture = tmp_path / "rt.json"
            fixture.write_text(
                json.dumps({"vehicle_positions": [{"route_id": "MTC-21G", "vehicle_id": "V1", "latitude": 13.006, "longitude": 80.220, "speed_mps": 5.0}]}),
                encoding="utf-8",
            )
            history = run_watch_loop(db_path=db_path, input_json=fixture, interval_seconds=0.01, max_polls=2)
            self.assertEqual(len(history), 2)

            # Test /api/departing-now endpoint in-memory
            handler_cls = make_handler(db_path, PRESETS_PATH)
            out_buf = io.BytesIO()
            h = handler_cls.__new__(handler_cls)
            h.path = "/api/departing-now?q=21G&horizon_min=30"
            h.request_version = "HTTP/1.1"
            h.requestline = "GET /api/departing-now?q=21G&horizon_min=30 HTTP/1.1"
            h.client_address = ("127.0.0.1", 0)
            h.command = "GET"
            h.headers = {}
            h.rfile = io.BytesIO()
            h.wfile = out_buf
            h.close_connection = True
            h.do_GET()
            _, body = out_buf.getvalue().decode("utf-8").split("\r\n\r\n", 1)
            payload = json.loads(body)
            self.assertEqual(payload["mode"], "scheduled_ist_clock")


if __name__ == "__main__":
    unittest.main()
