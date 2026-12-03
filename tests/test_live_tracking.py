"""Tests for Departing Now (IST clock) board and GTFS-RT continuous watch loop."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import tempfile
import unittest

from lab.gtfs_rt_poller import parse_gtfs_rt_payload, run_watch_loop
from lab.timetable_search import (
    attach_timetable_tables,
    get_departing_now_board,
    plan_journey,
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

    def test_ordered_stop_sequences_ir_codes_journey_planner_and_suburban_extensions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            qual_dir = tmp_path / "qualified"
            qual_dir.mkdir()

            (qual_dir / "gtfs_stops.json").write_text(
                json.dumps(
                    [
                        {"stop_id": "SRR-MSB", "stop_name": "CHENNAI BEACH JN.", "stop_lat": 13.092, "stop_lon": 80.292, "operator_id": "SRR"},
                        {"stop_id": "SRR-GDY", "stop_name": "GUINDY", "stop_lat": 13.008, "stop_lon": 80.213, "operator_id": "SRR"},
                        {"stop_id": "SRR-TBM", "stop_name": "TAMBARAM", "stop_lat": 12.925, "stop_lon": 80.118, "operator_id": "SRR"},
                        {"stop_id": "SRR-VLCY", "stop_name": "VELACHERY", "stop_lat": 12.969, "stop_lon": 80.219, "operator_id": "SRR"},
                    ]
                ),
                encoding="utf-8",
            )
            (qual_dir / "gtfs_routes.json").write_text(
                json.dumps(
                    [
                        {"route_id": "SRR-40629", "route_short_name": "40629", "route_long_name": "MSB-TBM", "operator_id": "SRR", "mode": "rail"},
                        {"route_id": "SRR-41003", "route_short_name": "41003", "route_long_name": "MSB-VLCY", "operator_id": "SRR", "mode": "rail"},
                    ]
                ),
                encoding="utf-8",
            )
            (qual_dir / "gtfs_calendar.json").write_text(
                json.dumps([{"service_id": "SRR-WD", "monday": 1, "tuesday": 1, "wednesday": 1, "thursday": 1, "friday": 1, "saturday": 1, "sunday": 1}]),
                encoding="utf-8",
            )
            with (qual_dir / "gtfs_stop_departures.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["stop_id", "trip_id", "route_id", "service_id", "operator_id", "mode", "lifecycle", "departure_seconds"])
                # South Line trip: MSB (08:00) -> GDY (08:25) -> TBM (08:50)
                w.writerow(["SRR-MSB", "T_S1", "SRR-40629", "SRR-WD", "SRR", "rail", "operating", 28800])
                w.writerow(["SRR-GDY", "T_S1", "SRR-40629", "SRR-WD", "SRR", "rail", "operating", 30300])
                w.writerow(["SRR-TBM", "T_S1", "SRR-40629", "SRR-WD", "SRR", "rail", "operating", 31800])
                # MRTS trip: MSB (09:05) -> VLCY (09:45)
                w.writerow(["SRR-MSB", "T_M1", "SRR-41003", "SRR-WD", "SRR", "rail", "operating", 32700])
                w.writerow(["SRR-VLCY", "T_M1", "SRR-41003", "SRR-WD", "SRR", "rail", "operating", 35100])

            db_path = tmp_path / "lab.duckdb"
            attach_timetable_tables(db_path, qual_dir)

            # 1. Verify South Line ordered stops, IR station codes, and adjacent stops
            south = search_timetables(db_path, "South Line", day_type="weekday", now_sec=28000)
            self.assertGreaterEqual(len(south["routes"]), 1)
            seq = south["routes"][0]["ordered_stops"]
            self.assertEqual([s["ir_station_code"] for s in seq], ["MSB", "GDY", "TBM"])
            self.assertEqual(seq[1]["prev_stop_name"], "CHENNAI BEACH JN.")
            self.assertEqual(seq[1]["next_stop_name"], "TAMBARAM")

            # 2. Verify searching by IR code "TBM" returns IR code and Long-Distance Rail badge
            tbm = search_timetables(db_path, "TBM", day_type="weekday", now_sec=28000)
            self.assertEqual(tbm["stops"][0]["ir_station_code"], "TBM")
            self.assertTrue(any(b["type"] == "rail_hub" for b in tbm["stops"][0]["interchange_badges"]))

            # 3. Verify direct journey planner (MSB -> TBM) and 1-transfer journey planner (TBM -> VLCY via MSB)
            j_direct = plan_journey(db_path, "MSB", "TBM", day_type="weekday", now_sec=28000)
            self.assertGreaterEqual(len(j_direct["journeys"]), 1)
            self.assertEqual(j_direct["journeys"][0]["transfers"], 0)
            self.assertEqual(j_direct["journeys"][0]["next_departure_ist"], "08:00")

            j_xfer = plan_journey(db_path, "TBM", "VLCY", day_type="weekday", now_sec=28000)
            self.assertTrue(any(j["transfers"] == 1 for j in j_xfer["journeys"]))

            # 4. Verify /api/journey-plan and /api/suburban-extensions viewer endpoints
            handler_cls = make_handler(db_path, PRESETS_PATH)
            for req_path in ("/api/journey-plan?from=MSB&to=TBM&day_type=weekday", "/api/suburban-extensions"):
                out_buf = io.BytesIO()
                h = handler_cls.__new__(handler_cls)
                h.path = req_path
                h.request_version = "HTTP/1.1"
                h.requestline = f"GET {req_path} HTTP/1.1"
                h.client_address = ("127.0.0.1", 0)
                h.command = "GET"
                h.headers = {}
                h.rfile = io.BytesIO()
                h.wfile = out_buf
                h.close_connection = True
                h.do_GET()
                _, body = out_buf.getvalue().decode("utf-8").split("\r\n\r\n", 1)
                doc = json.loads(body)
                if "suburban-extensions" in req_path:
                    self.assertEqual(doc["lifecycle"], "planned_under_construction")
                    self.assertGreaterEqual(len(doc["stations"]), 5)
                else:
                    self.assertGreaterEqual(len(doc["journeys"]), 1)

    def test_gtfs_rt_protobuf_json_camelcase_parsing(self) -> None:
        vp_payload = {
            "header": {"gtfsRealtimeVersion": "2.0", "timestamp": "1796255048"},
            "entity": [
                {
                    "id": "L0243",
                    "vehicle": {
                        "trip": {"tripId": "1861-S-DOWN-93731", "routeId": "V51"},
                        "position": {"latitude": 12.92315, "longitude": 80.1609, "bearing": 108.0},
                        "timestamp": "1796255003",
                        "vehicle": {"id": "L0243", "label": "L0243"},
                    },
                }
            ],
        }
        vp_rows = parse_gtfs_rt_payload(vp_payload)
        self.assertEqual(len(vp_rows), 1)
        self.assertEqual(vp_rows[0]["record_type"], "vehicle_position")
        self.assertEqual(vp_rows[0]["route_id"], "V51")
        self.assertEqual(vp_rows[0]["trip_id"], "1861-S-DOWN-93731")
        self.assertEqual(vp_rows[0]["vehicle_id"], "L0243")
        self.assertAlmostEqual(vp_rows[0]["bearing"], 108.0)

        tu_payload = {
            "header": {"gtfsRealtimeVersion": "2.0", "timestamp": "1796255089"},
            "entity": [
                {
                    "id": "tu-L0243",
                    "tripUpdate": {
                        "trip": {"tripId": "1861-S-DOWN-93731", "routeId": "V51"},
                        "stopTimeUpdate": [
                            {"stopSequence": 15, "arrival": {"delay": 176, "time": "1796255096"}, "stopId": "S00717"},
                        ],
                        "vehicle": {"id": "L0243", "label": "L0243"},
                        "timestamp": "1796255073",
                    },
                }
            ],
        }
        tu_rows = parse_gtfs_rt_payload(tu_payload)
        self.assertEqual(len(tu_rows), 1)
        self.assertEqual(tu_rows[0]["record_type"], "trip_update")
        self.assertEqual(tu_rows[0]["route_id"], "V51")
        self.assertEqual(tu_rows[0]["stop_id"], "S00717")
        self.assertEqual(tu_rows[0]["delay_seconds"], 176.0)


if __name__ == "__main__":
    unittest.main()
