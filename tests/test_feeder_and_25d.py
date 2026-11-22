"""Tests for OR-Tools feeder optimizer and Google Open Buildings 2.5D calibration."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import duckdb
import numpy as np
import rasterio
from rasterio.transform import from_origin

from cities.chennai.adapters.acquire_open_buildings_25d import calibrate_density_from_25d
from core.contracts import load_city_config
from core.feeder_optimizer import SCENARIO_TAG, optimize_feeder_network

ROOT = Path(__file__).resolve().parents[1]
CITY_CONFIG_PATH = ROOT / "cities" / "chennai" / "city.config.json"


class FeederOptimizerAnd25DTests(unittest.TestCase):
    def test_ortools_feeder_optimizer_selects_hub_and_routes_loop(self) -> None:
        cfg = load_city_config(CITY_CONFIG_PATH)
        stations = [
            {"stop_id": "SRR-1", "stop_name": "Guindy Suburban", "operator_id": "SRR", "feeder_grade": "isolated", "lat": 13.008, "lon": 80.212},
            {"stop_id": "SRR-2", "stop_name": "Remote Halt", "operator_id": "SRR", "feeder_grade": "isolated", "lat": 13.250, "lon": 80.020},
        ]
        demands = [
            {"id": "D1", "lat": 13.012, "lon": 80.216, "demand": 2500},
            {"id": "D2", "lat": 13.004, "lon": 80.218, "demand": 1800},
            {"id": "D3", "lat": 13.006, "lon": 80.205, "demand": 1400},
        ]
        res = optimize_feeder_network(cfg, stations, demands, max_hubs=1, catchment_radius_m=2000.0, max_loop_length_m=7000)
        self.assertEqual(res["scenario"], SCENARIO_TAG)
        self.assertEqual(res["loops_generated"], 1)
        loop = res["loops"][0]
        self.assertEqual(loop["hub_stop_id"], "SRR-1")
        self.assertEqual(loop["stops_visited"], 3)
        self.assertGreater(loop["demand_served_modelled"], 5000)
        self.assertEqual(loop["geometry"]["type"], "LineString")
        # Circular loop returns to depot
        self.assertEqual(loop["geometry"]["coordinates"][0], loop["geometry"]["coordinates"][-1])

    def test_open_buildings_25d_density_calibration_and_high_rise_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            wards_fc = {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"source_record_id": "GCC-WARD-001", "ward_no": 1, "zone_no": "I", "zone_name": "LowRise"},
                        "geometry": {"type": "Polygon", "coordinates": [[[80.20, 13.00], [80.21, 13.00], [80.21, 13.01], [80.20, 13.01], [80.20, 13.00]]]},
                    },
                    {
                        "type": "Feature",
                        "properties": {"source_record_id": "GCC-WARD-002", "ward_no": 2, "zone_no": "XV", "zone_name": "HighRiseIT"},
                        "geometry": {"type": "Polygon", "coordinates": [[[80.21, 13.00], [80.22, 13.00], [80.22, 13.01], [80.21, 13.01], [80.21, 13.00]]]},
                    },
                ],
            }
            wards_path = tmp_path / "wards.geojson"
            wards_path.write_text(json.dumps(wards_fc), encoding="utf-8")

            # 2x4 raster covering [80.20..80.22, 13.00..13.01]
            # Left half (Ward 1): 6m height (2 floors); Right half (Ward 2): 18m height (6 floors -> high-rise flag)
            h_arr = np.array([[6.0, 6.0, 18.0, 18.0], [6.0, 6.0, 18.0, 18.0]], dtype=np.float32)
            p_arr = np.full((2, 4), 0.5, dtype=np.float32)
            transform = from_origin(80.20, 13.01, 0.005, 0.005)
            h_tif = tmp_path / "height.tif"
            p_tif = tmp_path / "presence.tif"
            for path, arr in ((h_tif, h_arr), (p_tif, p_arr)):
                with rasterio.open(
                    path, "w", driver="GTiff", height=2, width=4, count=1,
                    dtype="float32", crs="EPSG:4326", transform=transform, nodata=-9999.0,
                ) as dst:
                    dst.write(arr, 1)

            db_path = tmp_path / "lab.duckdb"
            duckdb.connect(str(db_path)).close()
            out_dir = tmp_path / "qualified"
            res = calibrate_density_from_25d(
                h_tif, p_tif, wards_path, CITY_CONFIG_PATH, out_dir, db_path=db_path, target_gcc_population=100_000.0
            )
            self.assertAlmostEqual(res["calibrated_gcc_total"], 100_000.0, delta=1.0)
            self.assertEqual(res["high_rise_wards_flagged"], 1)
            by_ward = {w["ward_no"]: w for w in res["wards"]}
            # Ward 2 has 3x the floors of Ward 1 -> 75% vs 25% of target population
            self.assertAlmostEqual(by_ward[1]["calibrated_population_25d"], 25_000.0, delta=1.0)
            self.assertAlmostEqual(by_ward[2]["calibrated_population_25d"], 75_000.0, delta=1.0)
            self.assertFalse(by_ward[1]["high_rise_commercial_flag"])
            self.assertTrue(by_ward[2]["high_rise_commercial_flag"])

            con = duckdb.connect(str(db_path), read_only=True)
            cnt = con.execute("SELECT COUNT(*) FROM calibrated_ward_density").fetchone()[0]
            con.close()
            self.assertEqual(cnt, 2)


if __name__ == "__main__":
    unittest.main()
