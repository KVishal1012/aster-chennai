"""Tests for per-operator screening breakdown and printable Ward Transit Briefs."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

import duckdb

from cities.chennai.adapters.acquire_gtfs import qualify_gtfs
from cities.chennai.adapters.acquire_wards import qualify_wards
from core.contracts import load_city_config
from core.gtfs_screening import compute_stop_window_departures, run_spatial_screening
from lab.brief import build_ward_brief_data, write_ward_brief
from lab.build_snapshot import build_lab_snapshot
from tests.test_phase1_pipeline import (
    CITY_CONFIG_PATH,
    SOURCES_PATH,
    _write_synthetic_wards,
)

ROOT = Path(__file__).resolve().parents[1]


def _write_multi_operator_gtfs(zip_path: Path) -> None:
    """Create a synthetic GTFS feed with MTC, CMRL_P1 (expired), SRR, and MRTS."""
    files = {
        "agency.txt": (
            "agency_id,agency_name,agency_url,agency_timezone\n"
            "69,MTC,https://mtcbus.tn.gov.in,Asia/Kolkata\n"
            "SR,Southern Railway,https://sr.indianrailways.gov.in,Asia/Kolkata\n"
        ),
        "calendar.txt": (
            "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
            "MTC-Regular,1,1,1,1,1,1,1,20240501,20300501\n"
            "CMRL-WD,1,1,1,1,1,1,0,20210420,20211231\n"
            "SR-DAILY,1,1,1,1,1,1,1,20240501,20300501\n"
        ),
        "calendar_dates.txt": "date,service_id,exception_type\n",
        "routes.txt": (
            "route_id,route_short_name,route_long_name,route_type,agency_id\n"
            "MTC-1,29A,Anna Square TO Perambur,3,69\n"
            "CMRL-1,Blue,Airport - Wimco Nagar,1,\n"
            "MRTS-1,MRTS,Chennai Beach - Velachery,2,SR\n"
            "SRR-1,SUB,Chennai Central - Arakkonam,2,SR\n"
        ),
        "stops.txt": (
            "stop_id,stop_name,stop_lat,stop_lon\n"
            "MTC-100,Central Bus,12.904,80.154\n"
            "CMRL-100,Central Metro,12.912,80.162\n"
            "MRTS-100,Park Town MRTS,12.920,80.170\n"
            "SRR-100,Central Suburban,12.928,80.178\n"
        ),
        "trips.txt": (
            "route_id,service_id,trip_id\n"
            + "\n".join(f"MTC-1,MTC-Regular,T_MTC_{i}" for i in range(1, 9))
            + "\n"
            + "\n".join(f"CMRL-1,CMRL-WD,T_CMRL_{i}" for i in range(1, 9))
            + "\nT_MRTS_1\n".replace("T_MRTS_1", "MRTS-1,SR-DAILY,T_MRTS_1")
            + "\nSRR-1,SR-DAILY,T_SRR_1\n"
        ),
        "stop_times.txt": (
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
            + "\n".join(f"T_MTC_{i},07:{10 + i}:00,07:{10 + i}:00,MTC-100,1" for i in range(1, 9))
            + "\nT_MTC_1,17:30:00,17:30:00,MTC-100,2\n"
            + "T_MTC_1,12:30:00,12:30:00,MTC-100,3\n"
            + "T_MTC_1,21:30:00,21:30:00,MTC-100,4\n"
            + "\n".join(f"T_CMRL_{i},07:{20 + i}:00,07:{20 + i}:00,CMRL-100,1" for i in range(1, 9))
            + "\nT_MRTS_1,07:45:00,07:45:00,MRTS-100,1\n"
            + "T_SRR_1,07:50:00,07:50:00,SRR-100,1\n"
        ),
    }
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)


class OperatorAndBriefTests(unittest.TestCase):
    def test_city_agnostic_dynamic_operator_summary(self) -> None:
        """run_spatial_screening discovers operator_ids dynamically without hardcoding."""
        cfg = load_city_config(CITY_CONFIG_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dep_csv = tmp_path / "departures.csv"
            with dep_csv.open("w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["stop_id", "service_id", "operator_id", "departure_seconds", "lifecycle"])
                for i in range(8):
                    w.writerow(["STOP-A", "SVC-1", "CUSTOM_BUS", 7 * 3600 + i * 300, "operating"])
                w.writerow(["STOP-B", "SVC-1", "CUSTOM_RAIL", 7 * 3600 + 600, "operating"])

            stops = [
                {"stop_id": "STOP-A", "stop_lat": 12.904, "stop_lon": 80.154, "operator_id": "CUSTOM_BUS"},
                {"stop_id": "STOP-B", "stop_lat": 12.912, "stop_lon": 80.162, "operator_id": "CUSTOM_RAIL"},
            ]
            cals = [{"service_id": "SVC-1", "wednesday": 1, "saturday": 1, "sunday": 1, "is_expired_against_utc_today": False}]
            wards_fc = {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"source_record_id": "W1", "ward_no": 1, "zone_no": "Z1", "zone_name": "Zone 1"},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[80.15, 12.90], [80.17, 12.90], [80.17, 12.92], [80.15, 12.92], [80.15, 12.90]]],
                        },
                    }
                ],
            }
            swm = compute_stop_window_departures(cfg, cals, dep_csv)
            scr = run_spatial_screening(cfg, stops, swm, wards_fc, population_cells=None)
            op_rows = scr["operator_summary"]
            # 4 windows * 3 radii * 2 dynamic operators = 24
            self.assertEqual(len(op_rows), 24)
            ops_seen = {r["operator_id"] for r in op_rows}
            self.assertEqual(ops_seen, {"CUSTOM_BUS", "CUSTOM_RAIL"})
            am_800_bus = next(
                r for r in op_rows
                if r["operator_id"] == "CUSTOM_BUS" and r["window_id"] == "weekday_am" and r["radius_m"] == 800
            )
            self.assertEqual(am_800_bus["active_stops_count"], 1)
            self.assertEqual(am_800_bus["frequent_stops_count"], 1)
            self.assertGreater(am_800_bus["admin_area_frequent_pct"], 0.0)

    def test_snapshot_operator_summary_and_ward_brief_generation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_gtfs = tmp_path / "gtfs.zip"
            _write_multi_operator_gtfs(raw_gtfs)
            raw_bounds = tmp_path / "bounds"
            _write_synthetic_wards(raw_bounds)

            qual_dir = tmp_path / "qualified"
            qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)

            db_path = tmp_path / "lab.duckdb"
            snap = build_lab_snapshot(qual_dir, db_path, CITY_CONFIG_PATH)
            self.assertIn("operator_summary", snap)

            con = duckdb.connect(str(db_path), read_only=True)
            try:
                rows = con.execute(
                    """
                    SELECT calendar_mode, operator_id, active_stops_count, frequent_stops_count
                    FROM screening_operator_summary
                    WHERE window_id = 'weekday_am' AND radius_m = 800
                    ORDER BY calendar_mode, operator_id
                    """
                ).fetchall()
            finally:
                con.close()

            by_mode_op = {(m, op): (act, freq) for m, op, act, freq in rows}
            self.assertEqual(
                {op for _, op in by_mode_op},
                {"CMRL_P1", "MRTS", "MTC", "SRR"},
            )
            # CMRL_P1 is active & frequent in all_including_expired, 0 in active_only
            self.assertEqual(by_mode_op[("all_including_expired", "CMRL_P1")], (1, 1))
            self.assertEqual(by_mode_op[("active_only", "CMRL_P1")], (0, 0))
            self.assertEqual(by_mode_op[("active_only", "MTC")], (1, 1))

            # Test Ward 1 brief data & HTML/JSON output
            brief_data = build_ward_brief_data(db_path, ward_no=1)
            self.assertEqual(brief_data["ward"]["ward_no"], 1)
            self.assertEqual(brief_data["ward"]["zone_no"], "Z1")
            self.assertGreater(brief_data["ward"]["area_km2"], 0.0)
            self.assertEqual(len(brief_data["coverage"]["all_including_expired"]), 4)
            for win_id in ("weekday_am", "weekday_pm", "saturday_midday", "late_evening"):
                self.assertEqual(
                    sorted(brief_data["coverage"]["all_including_expired"][win_id].keys()),
                    [400, 800, 1600],
                )
            self.assertEqual(len(brief_data["calendar_disclosure"]["expired_calendars"]), 1)
            self.assertGreaterEqual(len(brief_data["nearest_stops"]), 1)
            self.assertGreaterEqual(len(brief_data["top_stops"]), 1)

            out_dir = tmp_path / "briefs"
            res = write_ward_brief(db_path, ward_no=1, out_dir=out_dir)
            json_path = Path(res["json_path"])
            html_path = Path(res["html_path"])
            self.assertTrue(json_path.exists())
            self.assertTrue(html_path.exists())

            html_text = html_path.read_text(encoding="utf-8")
            self.assertIn("Ward 1 Transit Screening Brief", html_text)
            self.assertIn("Active vs Expired Calendar Disclosure", html_text)
            self.assertIn("CMRL-WD", html_text)
            self.assertIn("400 m Ring", html_text)
            self.assertIn("800 m Ring", html_text)
            self.assertIn("1,600 m Ring", html_text)
            self.assertIn("@media print", html_text)

            # Test CLI execution
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "lab.brief",
                    "--ward",
                    "22",
                    "--db-path",
                    str(db_path),
                    "--out-dir",
                    str(out_dir),
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=True,
            )
            cli_out = json.loads(proc.stdout)
            self.assertEqual(cli_out["ward_no"], 22)
            self.assertTrue(Path(cli_out["html_path"]).exists())


if __name__ == "__main__":
    unittest.main()
