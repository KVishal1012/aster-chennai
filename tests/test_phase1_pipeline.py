"""Tests for Phase 1 adapters, city-agnostic GTFS screening, and Lab snapshot/viewer."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.request
import zipfile

import duckdb
import numpy as np
import rasterio
from rasterio.transform import from_origin

from cities.chennai.adapters.acquire_gtfs import (
    classify_operator,
    is_malformed_service_id,
    qualify_gtfs,
)
from cities.chennai.adapters.acquire_wards import qualify_wards
from cities.chennai.adapters.acquire_worldpop import _clip_raster_to_bbox, qualify_worldpop
from core.contracts import load_city_config
from core.gtfs_screening import compute_stop_window_departures, run_spatial_screening
from lab.build_snapshot import build_lab_snapshot
from lab.viewer import make_handler

ROOT = Path(__file__).resolve().parents[1]
CITY_CONFIG_PATH = ROOT / "cities" / "chennai" / "city.config.json"
SOURCES_PATH = ROOT / "cities" / "chennai" / "sources.json"
PRESETS_PATH = ROOT / "cities" / "chennai" / "presets.json"


def _write_synthetic_gtfs(zip_path: Path) -> None:
    files = {
        "agency.txt": (
            "agency_id,agency_name,agency_url,agency_timezone\n"
            "69,MTC,https://mtcbus.tn.gov.in,Asia/Kolkata\n"
            "SR,Southern Railway,https://sr.indianrailways.gov.in,Asia/Kolkata\n"
        ),
        "calendar.txt": (
            "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
            "MTC-Regular,1,1,1,1,1,1,1,20240501,20300501\n"
            "MTC-test ,1,1,1,0,0,0,0,20240501,20300501\n"
            "MTC-'/><script>alert(1)</script>,1,0,0,0,0,0,0,20240501,20300501\n"
            "CMRL-WD,1,1,1,1,1,1,0,20210420,20211231\n"
        ),
        "calendar_dates.txt": "date,service_id,exception_type\n",
        "routes.txt": (
            "route_id,route_short_name,route_long_name,route_type,agency_id\n"
            "MTC-1,29A,Anna Square TO Perambur,3,69\n"
            "CMRL-1,Blue,Airport - Wimco Nagar,1,\n"
            "MRTS-1,MRTS,Chennai Beach - Velachery,2,SR\n"
            "CMRL2-1,C3,Planned Corridor 3,1,\n"
        ),
        "stops.txt": (
            "stop_id,stop_name,stop_lat,stop_lon\n"
            "MTC-100,Central Bus,13.0827,80.2707\n"
            "CMRL-100,Central Metro,13.0820,80.2750\n"
            "BAD-1,Null Island,0.0,0.0\n"
        ),
        "trips.txt": (
            "route_id,service_id,trip_id\n"
            "MTC-1,MTC-Regular,T1\n"
            "MTC-1,MTC-Regular,T2\n"
            "MTC-1,MTC-Regular,T3\n"
            "MTC-1,MTC-Regular,T4\n"
            "MTC-1,MTC-Regular,T5\n"
            "MTC-1,MTC-Regular,T6\n"
            "MTC-1,MTC-Regular,T7\n"
            "MTC-1,MTC-Regular,T8\n"
            "MTC-1,MTC-test ,T_BAD\n"
            "CMRL2-1,MTC-Regular,T_PLANNED\n"
        ),
        "stop_times.txt": (
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
            + "\n".join(
                f"T{i},07:{10 + i}:00,07:{10 + i}:00,MTC-100,1" for i in range(1, 9)
            )
            + "\nT1,17:30:00,17:30:00,MTC-100,2\n"
            + "T1,12:30:00,12:30:00,MTC-100,3\n"
            + "T1,21:30:00,21:30:00,MTC-100,4\n"
            + "T_PLANNED,07:15:00,07:15:00,CMRL-100,1\n"
        ),
    }
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)


def _write_synthetic_wards(raw_dir: Path) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    features = []
    # Create 200 small non-overlapping ward squares + 1 enclave Ward_No=0
    for w in range(1, 201):
        row = (w - 1) // 20
        col = (w - 1) % 20
        x0 = 80.15 + col * 0.008
        y0 = 12.90 + row * 0.008
        poly = [[
            [x0, y0],
            [x0 + 0.007, y0],
            [x0 + 0.007, y0 + 0.007],
            [x0, y0 + 0.007],
            [x0, y0],
        ]]
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "Ward_No": w,
                    "Zone_No": f"Z{(w - 1) // 14 + 1}",
                    "Zone_Name": f"Zone {(w - 1) // 14 + 1}",
                },
                "geometry": {"type": "Polygon", "coordinates": poly},
            }
        )
    # 201st polygon: Ward_No=0 enclave
    features.append(
        {
            "type": "Feature",
            "properties": {"Ward_No": 0, "Zone_No": "-", "Zone_Name": "St. Thomas Mount"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[80.19, 13.00], [80.195, 13.00], [80.195, 13.005], [80.19, 13.005], [80.19, 13.00]]],
            },
        }
    )
    (raw_dir / "Wards.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8"
    )


class Phase1PipelineTests(unittest.TestCase):
    def test_service_id_quarantine_and_operator_classification(self) -> None:
        self.assertTrue(is_malformed_service_id("MTC-test ")[0])
        self.assertTrue(is_malformed_service_id("MTC-'/><script>alert(1)</script>")[0])
        self.assertFalse(is_malformed_service_id("MTC-Regular")[0])
        self.assertEqual(
            classify_operator({"route_id": "MRTS-1", "agency_id": "SR", "route_long_name": "MRTS"}),
            ("MRTS", "elevated_rail", "operating"),
        )
        self.assertEqual(
            classify_operator({"route_id": "CMRL2-1", "agency_id": ""}),
            ("CMRL_P2", "metro", "planned_under_construction"),
        )

    def test_end_to_end_synthetic_pipeline_and_viewer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_gtfs = tmp_path / "gtfs.zip"
            _write_synthetic_gtfs(raw_gtfs)
            raw_bounds = tmp_path / "bounds"
            _write_synthetic_wards(raw_bounds)

            qual_dir = tmp_path / "qualified"
            gtfs_report = qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            self.assertEqual(len(gtfs_report["quarantined_service_ids"]), 2)
            self.assertEqual(gtfs_report["stops_invalid"], 1)
            self.assertEqual(gtfs_report["trips_quarantined"], 1)
            self.assertEqual(len(gtfs_report["expired_calendars"]), 1)

            wards_report = qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            self.assertEqual(wards_report["accepted_wards"], 200)
            self.assertEqual(wards_report["observed_zones"], 15)
            self.assertEqual(wards_report["exclusions"][0]["reason_code"], "non_gcc_enclave")

            # Synthetic WorldPop GeoTIFF covering Chennai
            nat_tif = tmp_path / "nat_pop.tif"
            clipped_tif = tmp_path / "clipped_pop.tif"
            arr = np.full((20, 20), 100.0, dtype=np.float32)
            transform = from_origin(80.10, 13.15, 0.01, 0.01)
            with rasterio.open(
                nat_tif,
                "w",
                driver="GTiff",
                height=20,
                width=20,
                count=1,
                dtype="float32",
                crs="EPSG:4326",
                transform=transform,
                nodata=-9999.0,
            ) as dst:
                dst.write(arr, 1)

            cfg = load_city_config(CITY_CONFIG_PATH)
            bbox = tuple(float(v) for v in cfg.raw["extent"]["cma_bbox_wgs84"])
            _clip_raster_to_bbox(str(nat_tif), bbox, clipped_tif)
            wp_report = qualify_worldpop(
                clipped_tif,
                CITY_CONFIG_PATH,
                SOURCES_PATH,
                qual_dir,
                wards_geojson_path=qual_dir / "gcc_wards.geojson",
            )
            self.assertGreater(wp_report["cma_modelled_population_2025"], 0)

            # Verify screening excludes CMRL2 planned stop from operating metrics
            stops = json.loads((qual_dir / "gtfs_stops.json").read_text(encoding="utf-8"))
            cals = json.loads((qual_dir / "gtfs_calendar.json").read_text(encoding="utf-8"))
            swm = compute_stop_window_departures(cfg, cals, qual_dir / "gtfs_stop_departures.csv")
            self.assertIn("MTC-100", swm)
            self.assertTrue(swm["MTC-100"]["weekday_am"]["is_frequent"])
            self.assertNotIn("CMRL-100", swm)  # Only had CMRL2 planned trip

            with (qual_dir / "worldpop_chennai_100m.csv").open("r", encoding="utf-8") as f:
                pop_cells = list(csv.DictReader(f))
            wards_fc = json.loads((qual_dir / "gcc_wards.geojson").read_text(encoding="utf-8"))
            screening = run_spatial_screening(cfg, stops, swm, wards_fc, pop_cells)
            self.assertEqual(len(screening["city_summary"]), 12)  # 4 windows * 3 radii

            # Build DuckDB snapshot and test viewer HTTP endpoints
            db_path = tmp_path / "lab.duckdb"
            snap = build_lab_snapshot(qual_dir, db_path, CITY_CONFIG_PATH)
            self.assertTrue(snap["worldpop_attached"])
            self.assertEqual(snap["wards_count"], 200)

            handler_cls = make_handler(db_path, PRESETS_PATH)

            def call_handler(path: str) -> dict:
                out_buf = io.BytesIO()
                req_obj = type("MockReq", (), {"makefile": lambda self, mode, *a: io.BytesIO() if "r" in mode else out_buf})()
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
                _, body = raw.split("\r\n\r\n", 1)
                return json.loads(body)

            ov = call_handler("/api/overview")
            self.assertEqual(len(ov["city_summary"]), 24)
            self.assertEqual(len(ov["source_receipts"]), 3)
            w_fc = call_handler("/api/wards?window_id=weekday_am&radius_m=800")
            self.assertEqual(len(w_fc["features"]), 200)


if __name__ == "__main__":
    unittest.main()
