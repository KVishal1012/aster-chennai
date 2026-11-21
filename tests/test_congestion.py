"""Tests for Lab-only GTFS-RT congestion (speed, delay, headway) layer."""

from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest

import duckdb

from lab.congestion import classify_congestion_level, summarize_congestion
from lab.gtfs_rt_poller import ingest_gtfs_rt_snapshot
from lab.viewer import make_handler

ROOT = Path(__file__).resolve().parents[1]
PRESETS_PATH = ROOT / "cities" / "chennai" / "presets.json"


class CongestionLayerTests(unittest.TestCase):
    def test_empty_db_returns_awaiting_feed_with_no_invented_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "empty.duckdb"
            duckdb.connect(str(db_path)).close()
            res = summarize_congestion(db_path)
            self.assertEqual(res["status"], "awaiting_authorized_feed")
            self.assertEqual(res["observed_count"], 0)
            self.assertEqual(res["congestion_level"], "no_data")
            self.assertEqual(res["by_route"], [])
            self.assertEqual(res["vehicle_points"], [])

    def test_congestion_speed_delay_headway_and_viewer_endpoint(self) -> None:
        self.assertEqual(classify_congestion_level(10.5, 200.0), "severe")
        self.assertEqual(classify_congestion_level(16.0, 200.0), "moderate")
        self.assertEqual(classify_congestion_level(26.0, 120.0), "free_flow")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "lab.duckdb"
            fixture = tmp_path / "rt_fixture.json"
            fixture.write_text(
                json.dumps(
                    {
                        "trip_updates": [
                            {
                                "route_id": "MTC-29A",
                                "trip_id": "T1",
                                "stop_id": "MTC-100",
                                "delay_seconds": 420,
                                "observed_at_utc": "2026-11-21T03:00:00Z",
                            },
                            {
                                "route_id": "MTC-29A",
                                "trip_id": "T2",
                                "stop_id": "MTC-100",
                                "delay_seconds": 720,
                                "observed_at_utc": "2026-11-21T03:18:00Z",
                            },
                        ],
                        "vehicle_positions": [
                            {
                                "route_id": "MTC-29A",
                                "vehicle_id": "V1",
                                "latitude": 13.0827,
                                "longitude": 80.2707,
                                "speed_mps": 3.0,  # 10.8 km/h -> severe
                                "bearing": 90.0,
                                "delay_seconds": 660,
                                "observed_at_utc": "2026-11-21T03:05:00Z",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            ingest_gtfs_rt_snapshot(db_path=db_path, input_json=fixture)
            summary = summarize_congestion(db_path)
            self.assertEqual(summary["status"], "active_lab_observations")
            self.assertEqual(summary["observed_count"], 3)
            self.assertEqual(summary["speed_sample_count"], 1)
            self.assertAlmostEqual(summary["median_speed_kmh"], 10.8, places=1)
            self.assertEqual(summary["congestion_level"], "severe")
            self.assertEqual(len(summary["vehicle_points"]), 1)
            self.assertEqual(len(summary["by_route"]), 1)
            self.assertEqual(summary["by_route"][0]["route_id"], "MTC-29A")
            self.assertAlmostEqual(summary["by_route"][0]["observed_headway_min"], 18.0, places=1)

            # Verify /api/congestion endpoint in-memory
            handler_cls = make_handler(db_path, PRESETS_PATH)
            out_buf = io.BytesIO()
            h = handler_cls.__new__(handler_cls)
            h.path = "/api/congestion"
            h.request_version = "HTTP/1.1"
            h.requestline = "GET /api/congestion HTTP/1.1"
            h.client_address = ("127.0.0.1", 0)
            h.command = "GET"
            h.headers = {}
            h.rfile = io.BytesIO()
            h.wfile = out_buf
            h.close_connection = True
            h.do_GET()
            _, body = out_buf.getvalue().decode("utf-8").split("\r\n\r\n", 1)
            payload = json.loads(body)
            self.assertEqual(payload["status"], "active_lab_observations")
            self.assertEqual(payload["congestion_level"], "severe")


if __name__ == "__main__":
    unittest.main()
