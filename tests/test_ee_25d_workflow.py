"""Unit tests for Google Open Buildings 2.5D GEE export helper & calibrated-demand feeder VRP."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import duckdb
import numpy as np
from pyproj import Transformer
import rasterio
from rasterio.transform import from_origin

from cities.chennai.adapters.export_ee_open_buildings_25d import (
    GEE_COLLECTION_ID,
    HEIGHT_TIF_FILENAME,
    PRESENCE_TIF_FILENAME,
    generate_gee_export_script,
    main as ee_25d_main,
    run_calibration_workflow,
)
from core.contracts import load_city_config
from lab.optimize_feeders import attach_optimized_feeders

ROOT = Path(__file__).resolve().parents[1]
CITY_CONFIG_PATH = ROOT / "cities" / "chennai" / "city.config.json"


class EEOpenBuildings25DWorkflowTests(unittest.TestCase):
    def test_generate_gee_export_script_contains_cma_bbox_and_exports(self) -> None:
        script = generate_gee_export_script(CITY_CONFIG_PATH, year=2023)
        self.assertIn(GEE_COLLECTION_ID, script)
        self.assertIn("ee.Geometry.Rectangle([79.95, 12.75, 80.35, 13.3])", script)
        self.assertIn("2023-01-01", script)
        self.assertIn("building_height", script)
        self.assertIn("building_presence", script)
        self.assertIn(HEIGHT_TIF_FILENAME, script)
        self.assertIn(PRESENCE_TIF_FILENAME, script)
        self.assertIn("chennai_open_buildings_25d_height", script)
        self.assertIn("chennai_open_buildings_25d_presence", script)
        self.assertIn("scale: 100", script)
        self.assertIn("crs: 'EPSG:4326'", script)

        script_2022 = generate_gee_export_script(CITY_CONFIG_PATH, year=2022)
        self.assertIn("2022-01-01", script_2022)
        self.assertIn("2023-01-01", script_2022)

    def test_cli_print_gee_script_and_fail_closed_calibration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_js = tmp_path / "gee_export.js"
            stdout_buf = io.StringIO()
            with contextlib.redirect_stdout(stdout_buf):
                rc = ee_25d_main(
                    [
                        "--print-gee-script",
                        "--year",
                        "2023",
                        "--city-config",
                        str(CITY_CONFIG_PATH),
                        "--out-script",
                        str(out_js),
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertTrue(out_js.is_file())
            self.assertIn(GEE_COLLECTION_ID, stdout_buf.getvalue())
            self.assertEqual(out_js.read_text(encoding="utf-8"), stdout_buf.getvalue())

            # Fail-closed when --run-calibration is invoked without GeoTIFF paths
            stderr_buf = io.StringIO()
            with contextlib.redirect_stderr(stderr_buf):
                with self.assertRaises(SystemExit) as ctx_missing:
                    ee_25d_main(["--run-calibration"])
            self.assertNotEqual(ctx_missing.exception.code, 0)
            self.assertIn("Fail-closed", stderr_buf.getvalue())

            # Fail-closed when --run-calibration points to non-existent GeoTIFF files
            missing_h = tmp_path / "nonexistent_height.tif"
            missing_p = tmp_path / "nonexistent_presence.tif"
            stderr_buf2 = io.StringIO()
            with contextlib.redirect_stderr(stderr_buf2):
                with self.assertRaises(SystemExit) as ctx_nofile:
                    ee_25d_main(
                        [
                            "--run-calibration",
                            "--height-tif",
                            str(missing_h),
                            "--presence-tif",
                            str(missing_p),
                        ]
                    )
            self.assertNotEqual(ctx_nofile.exception.code, 0)
            self.assertFalse(missing_h.exists())
            self.assertFalse(missing_p.exists())

            with self.assertRaises(ValueError):
                run_calibration_workflow(
                    height_tif=None,
                    presence_tif=None,
                    wards_geojson_path=tmp_path / "wards.geojson",
                    city_config_path=CITY_CONFIG_PATH,
                    out_dir=tmp_path / "qualified",
                )

    def test_cli_run_calibration_and_feeder_optimizer_switches_demand_source(self) -> None:
        cfg = load_city_config(CITY_CONFIG_PATH)
        to_metric = Transformer.from_crs(
            cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            wards_fc = {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {
                            "source_record_id": "GCC-WARD-001",
                            "ward_no": 1,
                            "zone_no": "I",
                            "zone_name": "ResidentialLowRise",
                        },
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [
                                [
                                    [80.20, 13.00],
                                    [80.21, 13.00],
                                    [80.21, 13.01],
                                    [80.20, 13.01],
                                    [80.20, 13.00],
                                ]
                            ],
                        },
                    },
                    {
                        "type": "Feature",
                        "properties": {
                            "source_record_id": "GCC-WARD-002",
                            "ward_no": 2,
                            "zone_no": "XV",
                            "zone_name": "HighRiseCommercial",
                        },
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [
                                [
                                    [80.21, 13.00],
                                    [80.22, 13.00],
                                    [80.22, 13.01],
                                    [80.21, 13.01],
                                    [80.21, 13.00],
                                ]
                            ],
                        },
                    },
                ],
            }
            wards_path = tmp_path / "gcc_wards.geojson"
            wards_path.write_text(json.dumps(wards_fc), encoding="utf-8")

            # Build DuckDB with stops, feeder_audit, and population_cells (with ward_no)
            db_path = tmp_path / "lab.duckdb"
            con = duckdb.connect(str(db_path))
            try:
                con.execute(
                    """
                    CREATE TABLE stops (
                        stop_id VARCHAR,
                        stop_name VARCHAR,
                        operator_id VARCHAR,
                        stop_lat DOUBLE,
                        stop_lon DOUBLE,
                        x_metric DOUBLE,
                        y_metric DOUBLE
                    )
                    """
                )
                con.execute(
                    """
                    CREATE TABLE feeder_audit (
                        stop_id VARCHAR,
                        stop_name VARCHAR,
                        operator_id VARCHAR,
                        feeder_grade VARCHAR
                    )
                    """
                )
                con.execute(
                    """
                    CREATE TABLE population_cells (
                        cell_id VARCHAR,
                        lon DOUBLE,
                        lat DOUBLE,
                        x_metric DOUBLE,
                        y_metric DOUBLE,
                        population_modelled DOUBLE,
                        ward_no VARCHAR
                    )
                    """
                )

                hub_lon, hub_lat = 80.205, 13.005
                hub_x, hub_y = to_metric.transform(hub_lon, hub_lat)
                con.execute(
                    "INSERT INTO stops VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ["SRR-HUB-1", "Guindy West Halt", "SRR", hub_lat, hub_lon, hub_x, hub_y],
                )
                con.execute(
                    "INSERT INTO feeder_audit VALUES (?, ?, ?, ?)",
                    ["SRR-HUB-1", "Guindy West Halt", "SRR", "isolated"],
                )

                # Ward 1 cell (worldpop = 1,000) and Ward 2 cell (worldpop = 1,000)
                c1_lon, c1_lat = 80.202, 13.002
                c1_x, c1_y = to_metric.transform(c1_lon, c1_lat)
                c2_lon, c2_lat = 80.215, 13.008
                c2_x, c2_y = to_metric.transform(c2_lon, c2_lat)
                con.executemany(
                    "INSERT INTO population_cells VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        ("CELL-W1", c1_lon, c1_lat, c1_x, c1_y, 1000.0, "1"),
                        ("CELL-W2", c2_lon, c2_lat, c2_x, c2_y, 1000.0, "2"),
                    ],
                )
            finally:
                con.close()

            # Step 1: Without calibrated_ward_density, demand_source must be worldpop_2025_100m
            res_wp = attach_optimized_feeders(
                db_path=db_path,
                city_config_path=CITY_CONFIG_PATH,
                max_hubs=1,
                catchment_radius_m=2500.0,
                max_loop_length_m=7000,
            )
            self.assertEqual(res_wp["demand_source"], "worldpop_2025_100m")
            self.assertEqual(len(res_wp["loops"]), 1)
            self.assertAlmostEqual(
                res_wp["loops"][0]["demand_served_modelled"], 2000.0, delta=1.0
            )

            con = duckdb.connect(str(db_path), read_only=True)
            try:
                row_wp = con.execute(
                    "SELECT demand_source, demand_served_modelled FROM proposed_feeder_loops"
                ).fetchone()
            finally:
                con.close()
            self.assertIsNotNone(row_wp)
            self.assertEqual(row_wp[0], "worldpop_2025_100m")
            self.assertAlmostEqual(row_wp[1], 2000.0, delta=1.0)

            # Step 2: Run 2.5D calibration via CLI to populate calibrated_ward_density
            # Ward 1: 6m (2 floors, low-rise residential -> factor 1.0)
            # Ward 2: 18m (6 floors, high-rise commercial flag=True -> factor 0.5)
            h_arr = np.array(
                [[6.0, 6.0, 18.0, 18.0], [6.0, 6.0, 18.0, 18.0]], dtype=np.float32
            )
            p_arr = np.full((2, 4), 0.5, dtype=np.float32)
            transform = from_origin(80.20, 13.01, 0.005, 0.005)
            h_tif = tmp_path / HEIGHT_TIF_FILENAME
            p_tif = tmp_path / PRESENCE_TIF_FILENAME
            for path, arr in ((h_tif, h_arr), (p_tif, p_arr)):
                with rasterio.open(
                    path,
                    "w",
                    driver="GTiff",
                    height=2,
                    width=4,
                    count=1,
                    dtype="float32",
                    crs="EPSG:4326",
                    transform=transform,
                    nodata=-9999.0,
                ) as dst:
                    dst.write(arr, 1)

            qual_dir = tmp_path / "qualified"
            stdout_cal = io.StringIO()
            with contextlib.redirect_stdout(stdout_cal):
                rc_cal = ee_25d_main(
                    [
                        "--run-calibration",
                        "--height-tif",
                        str(h_tif),
                        "--presence-tif",
                        str(p_tif),
                        "--wards-geojson",
                        str(wards_path),
                        "--city-config",
                        str(CITY_CONFIG_PATH),
                        "--out-dir",
                        str(qual_dir),
                        "--db-path",
                        str(db_path),
                    ]
                )
            self.assertEqual(rc_cal, 0)
            self.assertTrue((qual_dir / "open_buildings_25d_receipt.json").is_file())

            # Override target calibrated_population_25d to exact round test values:
            # Ward 1: calibrated_population_25d = 4000.0, high_rise_commercial_flag = False -> residential demand = 4000.0
            # Ward 2: calibrated_population_25d = 6000.0, high_rise_commercial_flag = True  -> residential demand = 6000.0 * 0.5 = 3000.0
            # Total expected calibrated residential demand = 7000.0
            con = duckdb.connect(str(db_path))
            try:
                con.execute(
                    "UPDATE calibrated_ward_density SET calibrated_population_25d = 4000.0, high_rise_commercial_flag = FALSE WHERE ward_no = 1"
                )
                con.execute(
                    "UPDATE calibrated_ward_density SET calibrated_population_25d = 6000.0, high_rise_commercial_flag = TRUE WHERE ward_no = 2"
                )
            finally:
                con.close()

            res_25d = attach_optimized_feeders(
                db_path=db_path,
                city_config_path=CITY_CONFIG_PATH,
                max_hubs=1,
                catchment_radius_m=2500.0,
                max_loop_length_m=7000,
            )
            self.assertEqual(res_25d["demand_source"], "open_buildings_25d_calibrated")
            self.assertEqual(len(res_25d["loops"]), 1)
            self.assertEqual(
                res_25d["loops"][0]["demand_source"], "open_buildings_25d_calibrated"
            )
            self.assertAlmostEqual(
                res_25d["loops"][0]["demand_served_modelled"], 7000.0, delta=1.0
            )

            con = duckdb.connect(str(db_path), read_only=True)
            try:
                row_25d = con.execute(
                    "SELECT demand_source, demand_served_modelled FROM proposed_feeder_loops"
                ).fetchone()
            finally:
                con.close()
            self.assertIsNotNone(row_25d)
            self.assertEqual(row_25d[0], "open_buildings_25d_calibrated")
            self.assertAlmostEqual(row_25d[1], 7000.0, delta=1.0)


if __name__ == "__main__":
    unittest.main()
