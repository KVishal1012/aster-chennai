"""Tests for Outer-CMA boundary derivation and DuckDB screening separation."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
import zipfile

import duckdb
import numpy as np
from pyproj import Transformer
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import shape
from shapely.ops import transform as shapely_transform, unary_union

from cities.chennai.adapters.acquire_cma_outer import qualify_cma_outer
from cities.chennai.adapters.acquire_gtfs import qualify_gtfs
from cities.chennai.adapters.acquire_wards import qualify_wards
from cities.chennai.adapters.acquire_worldpop import _clip_raster_to_bbox, qualify_worldpop
from core.contracts import load_city_config, validate_source_scoped_record
from lab.build_snapshot import build_lab_snapshot
from tests.test_phase1_pipeline import (
    CITY_CONFIG_PATH,
    SOURCES_PATH,
    _write_synthetic_wards,
)


def _write_synthetic_cma(raw_dir: Path) -> Path:
    """Create a synthetic CMA boundary strictly enclosing the 200 synthetic GCC wards."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    cma_path = raw_dir / "CMA.geojson"
    # Synthetic GCC wards span roughly lon [80.15, 80.31], lat [12.90, 12.98]
    cma_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"Name": "Chennai Metropolitan Area"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [80.05, 12.82],
                            [80.34, 12.82],
                            [80.34, 13.10],
                            [80.05, 13.10],
                            [80.05, 12.82],
                        ]
                    ],
                },
            }
        ],
    }
    cma_path.write_text(json.dumps(cma_fc), encoding="utf-8")
    return cma_path


def _write_outer_cma_gtfs(zip_path: Path) -> None:
    """Create a synthetic GTFS with one active MTC stop and one expired CMRL stop in outer-CMA."""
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
        ),
        "calendar_dates.txt": "date,service_id,exception_type\n",
        "routes.txt": (
            "route_id,route_short_name,route_long_name,route_type,agency_id\n"
            "MTC-1,29A,Outer CMA Bus,3,69\n"
            "CMRL-1,Blue,Outer CMA Metro,1,\n"
        ),
        "stops.txt": (
            "stop_id,stop_name,stop_lat,stop_lon\n"
            "MTC-OUTER,Tambaram Outer Bus,12.86,80.10\n"
            "CMRL-OUTER,Avadi Outer Metro,13.05,80.10\n"
        ),
        "trips.txt": (
            "route_id,service_id,trip_id\n"
            + "\n".join(f"MTC-1,MTC-Regular,T_MTC_{i}" for i in range(1, 9))
            + "\n"
            + "\n".join(f"CMRL-1,CMRL-WD,T_CMRL_{i}" for i in range(1, 9))
            + "\n"
        ),
        "stop_times.txt": (
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
            + "\n".join(
                f"T_MTC_{i},07:{10 + i}:00,07:{10 + i}:00,MTC-OUTER,1"
                for i in range(1, 9)
            )
            + "\nT_MTC_1,17:30:00,17:30:00,MTC-OUTER,2\n"
            + "T_MTC_1,12:30:00,12:30:00,MTC-OUTER,3\n"
            + "T_MTC_1,21:30:00,21:30:00,MTC-OUTER,4\n"
            + "\n".join(
                f"T_CMRL_{i},07:{20 + i}:00,07:{20 + i}:00,CMRL-OUTER,1"
                for i in range(1, 9)
            )
            + "\n"
        ),
    }
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)


class OuterCmaScreeningTests(unittest.TestCase):
    def test_outer_cma_difference_geometry_and_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_bounds = tmp_path / "bounds"
            _write_synthetic_wards(raw_bounds)
            cma_path = _write_synthetic_cma(raw_bounds)

            qual_dir = tmp_path / "qualified"
            qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            gcc_wards_path = qual_dir / "gcc_wards.geojson"

            report = qualify_cma_outer(
                cma_geojson_path=cma_path,
                gcc_wards_geojson_path=gcc_wards_path,
                city_config_path=CITY_CONFIG_PATH,
                sources_path=SOURCES_PATH,
                out_dir=qual_dir,
            )

            outer_geojson_path = qual_dir / "cma_outer.geojson"
            self.assertTrue(outer_geojson_path.exists())
            self.assertTrue((qual_dir / "cma_outer_receipt.json").exists())

            outer_fc = json.loads(outer_geojson_path.read_text(encoding="utf-8"))
            self.assertEqual(outer_fc["type"], "FeatureCollection")
            self.assertEqual(outer_fc["crs_metric"], "EPSG:32644")
            self.assertEqual(len(outer_fc["features"]), 1)

            feat = outer_fc["features"][0]
            props = feat["properties"]
            # Must pass core.contracts.validate_source_scoped_record
            validate_source_scoped_record(props)
            self.assertEqual(props["jurisdiction_id"], "in-tn-cma-other")
            self.assertEqual(props["source_key"], "gcc_wards_200")
            self.assertEqual(props["source_record_id"], "CMA-OUTER")
            self.assertEqual(props["record_kind"], "admin_outer_cma")
            self.assertGreater(props["area_km2"], 0.0)
            self.assertLess(props["area_km2"], report["cma_total_area_km2"])
            self.assertAlmostEqual(
                props["area_km2"] + report["gcc_union_area_km2"],
                report["cma_total_area_km2"],
                places=2,
            )

            # Verify outer-CMA geometry is strictly disjoint from GCC wards in EPSG:32644
            cfg = load_city_config(CITY_CONFIG_PATH)
            transformer = Transformer.from_crs(
                cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
            )
            outer_geom_m = shapely_transform(transformer.transform, shape(feat["geometry"]))
            wards_fc = json.loads(gcc_wards_path.read_text(encoding="utf-8"))
            gcc_union_m = unary_union(
                [
                    shapely_transform(transformer.transform, shape(wf["geometry"]))
                    for wf in wards_fc["features"]
                ]
            )
            self.assertTrue(outer_geom_m.is_valid)
            self.assertLess(outer_geom_m.intersection(gcc_union_m).area, 1.0)

    def test_snapshot_persists_screening_outer_cma_summary_separately(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_gtfs = tmp_path / "gtfs.zip"
            _write_outer_cma_gtfs(raw_gtfs)
            raw_bounds = tmp_path / "bounds"
            _write_synthetic_wards(raw_bounds)
            cma_path = _write_synthetic_cma(raw_bounds)

            qual_dir = tmp_path / "qualified"
            qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            qualify_cma_outer(
                cma_geojson_path=cma_path,
                gcc_wards_geojson_path=qual_dir / "gcc_wards.geojson",
                city_config_path=CITY_CONFIG_PATH,
                sources_path=SOURCES_PATH,
                out_dir=qual_dir,
            )

            # Synthetic WorldPop GeoTIFF covering both outer-CMA and GCC wards
            nat_tif = tmp_path / "nat_pop.tif"
            clipped_tif = tmp_path / "clipped_pop.tif"
            arr = np.full((30, 30), 50.0, dtype=np.float32)
            transform = from_origin(80.05, 13.10, 0.01, 0.01)
            with rasterio.open(
                nat_tif,
                "w",
                driver="GTiff",
                height=30,
                width=30,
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
            qualify_worldpop(
                clipped_tif,
                CITY_CONFIG_PATH,
                SOURCES_PATH,
                qual_dir,
                wards_geojson_path=qual_dir / "gcc_wards.geojson",
            )

            db_path = tmp_path / "lab.duckdb"
            snap = build_lab_snapshot(qual_dir, db_path, CITY_CONFIG_PATH)
            self.assertTrue(snap["outer_cma_attached"])
            self.assertTrue(snap["worldpop_attached"])
            self.assertEqual(snap["wards_count"], 200)
            self.assertEqual(len(snap["outer_cma_summary"]), 12)  # 4 windows * 3 radii

            con = duckdb.connect(str(db_path), read_only=True)
            try:
                outer_rows = con.execute(
                    """
                    SELECT calendar_mode, jurisdiction_id, unit_id, window_id, radius_m,
                           area_km2, population_modelled, active_stops_count, frequent_stops_count,
                           admin_area_any_pct, admin_area_frequent_pct,
                           population_any_pct, population_frequent_pct
                    FROM screening_outer_cma_summary
                    ORDER BY calendar_mode, window_id, radius_m
                    """
                ).fetchall()
                # 2 calendar modes * 4 windows * 3 radii = 24
                self.assertEqual(len(outer_rows), 24)
                modes = {r[0] for r in outer_rows}
                self.assertEqual(modes, {"all_including_expired", "active_only"})
                self.assertEqual({r[1] for r in outer_rows}, {"in-tn-cma-other"})
                self.assertEqual({r[2] for r in outer_rows}, {"CMA-OUTER"})

                # Compare weekday_am 1600m across calendar modes (CMRL-OUTER is expired)
                by_mode_win_rad = {(r[0], r[3], r[4]): r for r in outer_rows}
                all_am = by_mode_win_rad[("all_including_expired", "weekday_am", 1600)]
                act_am = by_mode_win_rad[("active_only", "weekday_am", 1600)]
                self.assertGreater(all_am[5], 0.0)  # area_km2
                self.assertGreater(all_am[6], 0.0)  # population_modelled
                self.assertEqual(all_am[7], 2)  # MTC-OUTER + CMRL-OUTER
                self.assertEqual(act_am[7], 1)  # MTC-OUTER only
                self.assertGreater(all_am[9], act_am[9])  # admin_area_any_pct larger with expired CMRL
                self.assertIsNotNone(all_am[11])  # population_any_pct
                self.assertGreater(all_am[11], 0.0)

                # Strict separation: CMA-OUTER must NEVER appear in wards or screening_ward_metrics
                wards_count = con.execute("SELECT COUNT(*) FROM wards").fetchone()[0]
                self.assertEqual(wards_count, 200)
                leaked_wards = con.execute(
                    "SELECT COUNT(*) FROM wards WHERE unit_id = 'CMA-OUTER'"
                ).fetchone()[0]
                self.assertEqual(leaked_wards, 0)
                leaked_metrics = con.execute(
                    "SELECT COUNT(*) FROM screening_ward_metrics WHERE unit_id = 'CMA-OUTER'"
                ).fetchone()[0]
                self.assertEqual(leaked_metrics, 0)
            finally:
                con.close()


if __name__ == "__main__":
    unittest.main()
