"""Multi-city engine compatibility tests using the Bengaluru city pack (EPSG:32643).

Proves that core.contracts, core.gtfs_screening, core.feeder_audit,
core.feeder_optimizer, and core.network_walkshed execute cleanly on a second
city pack (`cities/bengaluru/city.config.json`, UTM zone 43N / EPSG:32643) with
zero edits to `core/`.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[1]
try:
    import ortools as _ortools  # noqa: F401
except ModuleNotFoundError:
    for _venv in (
        ROOT / ".venv",
        Path("/Users/koushikannamalai/Documents/ChatGPT/aster-chennai/.venv"),
    ):
        for _sp in _venv.glob("lib/python*/site-packages"):
            if _sp.is_dir() and str(_sp) not in sys.path:
                sys.path.append(str(_sp))

from core.contracts import load_city_config, validate_source_scoped_record
from core.feeder_audit import run_feeder_audit
from core.feeder_optimizer import SCENARIO_TAG, optimize_feeder_network
from core.gtfs_screening import (
    compute_stop_window_departures,
    parse_screening_windows,
    run_spatial_screening,
)
from core.network_walkshed import compute_network_walkshed

BENGALURU_DIR = ROOT / "cities" / "bengaluru"
CITY_CONFIG_PATH = BENGALURU_DIR / "city.config.json"
SOURCES_PATH = BENGALURU_DIR / "sources.json"
PRESETS_PATH = BENGALURU_DIR / "presets.json"


class BengaluruMultiCityPackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_city_config(CITY_CONFIG_PATH)

    def test_bengaluru_city_config_contract(self) -> None:
        self.assertEqual(self.cfg.raw["schema_version"], "aster-city-config/v1")
        self.assertEqual(self.cfg.city_id, "in-ka-bengaluru")
        self.assertEqual(self.cfg.display_name, "Bengaluru")
        self.assertEqual(self.cfg.raw["display_name_local"], "ಬೆಂಗಳೂರು")
        self.assertEqual(self.cfg.crs.display_epsg, "EPSG:4326")
        self.assertEqual(self.cfg.crs.metric_epsg, "EPSG:32643")
        self.assertEqual(self.cfg.crs.metric_description, "WGS 84 / UTM zone 43N")
        self.assertEqual(self.cfg.radii_metres, (400, 800, 1600))

        jurisdictions = {j["jurisdiction_id"]: j for j in self.cfg.jurisdictions}
        self.assertIn("in-ka-bbmp", jurisdictions)
        self.assertIn("in-ka-bma-other", jurisdictions)
        self.assertEqual(jurisdictions["in-ka-bbmp"]["expected_units"], 243)
        self.assertEqual(jurisdictions["in-ka-bbmp"]["expected_groups"], 8)

        operators = {op["operator_id"]: op for op in self.cfg.transit_operators}
        self.assertEqual(
            set(operators.keys()),
            {"BMTC", "BMRCL_P1", "KSR_SUB", "BMRCL_P2A"},
        )
        self.assertEqual(operators["BMTC"]["mode"], "bus")
        self.assertEqual(operators["BMTC"]["lifecycle"], "operating")
        self.assertEqual(operators["BMRCL_P1"]["mode"], "metro")
        self.assertEqual(operators["BMRCL_P1"]["lifecycle"], "operating")
        self.assertEqual(operators["KSR_SUB"]["mode"], "suburban_rail")
        self.assertEqual(operators["KSR_SUB"]["lifecycle"], "operating")
        self.assertEqual(operators["BMRCL_P2A"]["mode"], "metro")
        self.assertEqual(
            operators["BMRCL_P2A"]["lifecycle"], "planned_under_construction"
        )

        windows = parse_screening_windows(self.cfg)
        self.assertEqual(
            [w.window_id for w in windows],
            ["weekday_am", "weekday_pm", "saturday_midday", "late_evening"],
        )

    def test_bengaluru_sources_and_presets_contracts(self) -> None:
        sources_doc = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
        self.assertEqual(sources_doc["schema_version"], "aster-sources/v1")
        self.assertEqual(sources_doc["city_id"], "in-ka-bengaluru")
        self.assertGreaterEqual(len(sources_doc["sources"]), 3)
        for src in sources_doc["sources"]:
            if src["status"] != "qualified":
                self.assertTrue(
                    src.get("open_gates"),
                    f"Unqualified source {src['source_key']} must list explicit open_gates",
                )

        presets_doc = json.loads(PRESETS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(presets_doc["schema_version"], "aster-presets/v1")
        self.assertEqual(presets_doc["city_id"], "in-ka-bengaluru")
        self.assertEqual(len(presets_doc["presets"]), 4)
        for preset in presets_doc["presets"]:
            self.assertTrue(preset.get("label"))
            self.assertTrue(preset.get("label_local"))
            # Verify Kannada script Unicode range (U+0C80..U+0CFF) is present in label_local
            self.assertTrue(
                any("\u0c80" <= ch <= "\u0cff" for ch in preset["label_local"]),
                f"Preset {preset['preset_id']} label_local missing Kannada script",
            )
            lon, lat = preset["center_wgs84"]
            self.assertTrue(77.45 <= lon <= 77.78, f"Unexpected Bengaluru lon: {lon}")
            self.assertTrue(12.83 <= lat <= 13.14, f"Unexpected Bengaluru lat: {lat}")

    def test_gtfs_screening_and_feeder_audit_in_epsg_32643(self) -> None:
        stops = [
            {
                "stop_id": "BMRCL-MAJESTIC",
                "stop_name": "Nadaprabhu Kempegowda Station, Majestic",
                "stop_lon": 77.5713,
                "stop_lat": 12.9767,
                "operator_id": "BMRCL_P1",
                "lifecycle": "operating",
            },
            {
                "stop_id": "BMTC-KBS-1",
                "stop_name": "Kempegowda Bus Station Bay 1",
                "stop_lon": 77.5720,
                "stop_lat": 12.9772,
                "operator_id": "BMTC",
                "lifecycle": "operating",
            },
            {
                "stop_id": "BMTC-KBS-2",
                "stop_name": "Kempegowda Bus Station Bay 2",
                "stop_lon": 77.5724,
                "stop_lat": 12.9765,
                "operator_id": "BMTC",
                "lifecycle": "operating",
            },
            {
                "stop_id": "BMTC-KBS-3",
                "stop_name": "Kempegowda Bus Station Bay 3",
                "stop_lon": 77.5718,
                "stop_lat": 12.9760,
                "operator_id": "BMTC",
                "lifecycle": "operating",
            },
            {
                "stop_id": "KSR-CANT",
                "stop_name": "Bengaluru Cantt Suburban Station",
                "stop_lon": 77.5980,
                "stop_lat": 12.9937,
                "operator_id": "KSR_SUB",
                "lifecycle": "operating",
            },
            {
                "stop_id": "BMRCL2A-SILKBOARD",
                "stop_name": "Silk Board Phase 2A Blue Line (Planned)",
                "stop_lon": 77.6229,
                "stop_lat": 12.9177,
                "operator_id": "BMRCL_P2A",
                "lifecycle": "planned_under_construction",
            },
        ]

        calendar_rows = [
            {
                "service_id": "BLR-WD",
                "monday": 1,
                "tuesday": 1,
                "wednesday": 1,
                "thursday": 1,
                "friday": 1,
                "saturday": 1,
                "sunday": 1,
                "is_expired_against_utc_today": False,
            }
        ]

        with tempfile.TemporaryDirectory() as tmp:
            dep_csv = Path(tmp) / "departures.csv"
            with dep_csv.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(
                    f,
                    fieldnames=[
                        "stop_id",
                        "service_id",
                        "operator_id",
                        "departure_seconds",
                        "lifecycle",
                    ],
                )
                writer.writeheader()
                # 10 weekday_am departures (07:00-09:00 -> 5/hr >= 4/hr frequent) for Majestic & 3 BMTC stops
                for sid, op_id in [
                    ("BMRCL-MAJESTIC", "BMRCL_P1"),
                    ("BMTC-KBS-1", "BMTC"),
                    ("BMTC-KBS-2", "BMTC"),
                    ("BMTC-KBS-3", "BMTC"),
                ]:
                    for i in range(10):
                        writer.writerow(
                            {
                                "stop_id": sid,
                                "service_id": "BLR-WD",
                                "operator_id": op_id,
                                "departure_seconds": 7 * 3600 + i * 600,
                                "lifecycle": "operating",
                            }
                        )
                # 4 weekday_am departures (2/hr -> not frequent) for KSR-CANT suburban rail
                for i in range(4):
                    writer.writerow(
                        {
                            "stop_id": "KSR-CANT",
                            "service_id": "BLR-WD",
                            "operator_id": "KSR_SUB",
                            "departure_seconds": 7 * 3600 + i * 1200,
                            "lifecycle": "operating",
                        }
                    )
                # Planned Phase 2A rows must be ignored by compute_stop_window_departures
                for i in range(12):
                    writer.writerow(
                        {
                            "stop_id": "BMRCL2A-SILKBOARD",
                            "service_id": "BLR-WD",
                            "operator_id": "BMRCL_P2A",
                            "departure_seconds": 7 * 3600 + i * 300,
                            "lifecycle": "planned_under_construction",
                        }
                    )

            stop_metrics = compute_stop_window_departures(
                self.cfg, calendar_rows, dep_csv
            )

        self.assertNotIn("BMRCL2A-SILKBOARD", stop_metrics)
        self.assertTrue(stop_metrics["BMRCL-MAJESTIC"]["weekday_am"]["is_frequent"])
        self.assertTrue(stop_metrics["BMTC-KBS-1"]["weekday_am"]["is_frequent"])
        self.assertFalse(stop_metrics["KSR-CANT"]["weekday_am"]["is_frequent"])

        ward_record = {
            "jurisdiction_id": "in-ka-bbmp",
            "source_key": "bbmp_wards_243",
            "source_record_id": "BBMP-WARD-109",
            "record_kind": "admin_ward",
            "source_scope": "BBMP 243 Wards",
            "original_status": "official",
            "geometry_provenance": "EPSG:4326 -> EPSG:32643",
            "ward_no": 109,
            "zone_no": "W",
            "zone_name": "West",
        }
        validate_source_scoped_record(ward_record)

        admin_geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": ward_record,
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [77.565, 12.970],
                                [77.580, 12.970],
                                [77.580, 12.985],
                                [77.565, 12.985],
                                [77.565, 12.970],
                            ]
                        ],
                    },
                }
            ],
        }

        to_metric = Transformer.from_crs(
            self.cfg.crs.display_epsg, self.cfg.crs.metric_epsg, always_xy=True
        )
        px, py = to_metric.transform(77.5715, 12.9768)
        pop_cells = [
            {"x_metric": px, "y_metric": py, "population_modelled": 1250.0}
        ]

        screening = run_spatial_screening(
            self.cfg,
            stops=stops,
            stop_window_metrics=stop_metrics,
            admin_units_geojson=admin_geojson,
            population_cells=pop_cells,
        )
        self.assertEqual(screening["city_id"], "in-ka-bengaluru")
        self.assertEqual(screening["metric_epsg"], "EPSG:32643")
        self.assertEqual(screening["radii_metres"], [400, 800, 1600])

        am_800 = next(
            row
            for row in screening["city_summary"]
            if row["window_id"] == "weekday_am" and row["radius_m"] == 800
        )
        self.assertEqual(am_800["active_stops_count"], 5)
        self.assertEqual(am_800["frequent_stops_count"], 4)
        self.assertGreater(am_800["admin_area_frequent_pct"], 50.0)
        self.assertEqual(am_800["population_frequent_pct"], 100.0)

        op_ids = {row["operator_id"] for row in screening["operator_summary"]}
        self.assertIn("BMTC", op_ids)
        self.assertIn("BMRCL_P1", op_ids)
        self.assertIn("KSR_SUB", op_ids)
        for row in screening["operator_summary"]:
            if row["operator_id"] == "BMRCL_P2A":
                self.assertEqual(row["active_stops_count"], 0)
                self.assertEqual(row["frequent_stops_count"], 0)
                self.assertEqual(row["admin_area_any_pct"], 0.0)
                self.assertEqual(row["admin_area_frequent_pct"], 0.0)

        # Feeder audit in EPSG:32643
        audit = run_feeder_audit(
            self.cfg,
            stops=stops,
            stop_window_metrics=stop_metrics,
            window_id="weekday_am",
            feeder_radius_m=250,
        )
        self.assertEqual(audit["city_id"], "in-ka-bengaluru")
        self.assertEqual(audit["metric_epsg"], "EPSG:32643")
        self.assertEqual(audit["summary"]["total_stations"], 2)
        self.assertEqual(audit["summary"]["strong"], 1)  # BMRCL-MAJESTIC has 3 frequent BMTC stops within 250m
        self.assertEqual(audit["summary"]["isolated"], 1)  # KSR-CANT has 0 BMTC stops nearby
        self.assertNotIn("BMRCL_P2A", audit["summary"]["by_operator"])

    def test_feeder_optimizer_and_network_walkshed_in_epsg_32643(self) -> None:
        candidate_stations = [
            {
                "stop_id": "KSR-WHITEFIELD",
                "stop_name": "Whitefield Suburban Rail Station",
                "operator_id": "KSR_SUB",
                "feeder_grade": "isolated",
                "lon": 77.7500,
                "lat": 12.9900,
            }
        ]
        demand_nodes = [
            {"id": "D1", "lon": 77.7540, "lat": 12.9865, "demand": 950.0},
            {"id": "D2", "lon": 77.7575, "lat": 12.9895, "demand": 1120.0},
            {"id": "D3", "lon": 77.7535, "lat": 12.9945, "demand": 840.0},
            {"id": "D4", "lon": 77.7465, "lat": 12.9930, "demand": 780.0},
        ]

        opt = optimize_feeder_network(
            self.cfg,
            candidate_stations=candidate_stations,
            demand_nodes=demand_nodes,
            max_hubs=2,
            catchment_radius_m=2000.0,
            max_loop_length_m=7000,
        )
        self.assertEqual(opt["scenario"], SCENARIO_TAG)
        self.assertEqual(opt["city_id"], "in-ka-bengaluru")
        self.assertEqual(opt["metric_epsg"], "EPSG:32643")
        self.assertEqual(opt["loops_generated"], 1)
        self.assertGreater(opt["total_demand_served_modelled"], 2000.0)
        loop = opt["loops"][0]
        self.assertEqual(loop["hub_stop_id"], "KSR-WHITEFIELD")
        self.assertGreaterEqual(loop["stops_visited"], 3)

        # Network walkshed in EPSG:32643 around MG Road / Indiranagar
        stops = [
            {
                "stop_id": "BMRCL-MGROAD",
                "stop_lon": 77.6068,
                "stop_lat": 12.9756,
                "lifecycle": "operating",
            },
            {
                "stop_id": "BMRCL2A-PLANNED",
                "stop_lon": 77.6068,
                "stop_lat": 12.9756,
                "lifecycle": "planned_under_construction",
            },
        ]
        streets_geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"highway": "primary", "name": "MG Road"},
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [
                            [77.6020, 12.9756],
                            [77.6068, 12.9756],
                            [77.6120, 12.9756],
                        ],
                    },
                },
                {
                    "type": "Feature",
                    "properties": {"highway": "secondary", "name": "Brigade Road"},
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [
                            [77.6068, 12.9710],
                            [77.6068, 12.9756],
                            [77.6068, 12.9800],
                        ],
                    },
                },
            ],
        }

        walkshed = compute_network_walkshed(
            self.cfg,
            stops=stops,
            streets_geojson=streets_geojson,
            max_distance_m=500,
            corridor_buffer_m=30,
        )
        self.assertEqual(walkshed["city_id"], "in-ka-bengaluru")
        self.assertEqual(walkshed["display_epsg"], "EPSG:4326")
        self.assertEqual(walkshed["metric_epsg"], "EPSG:32643")
        self.assertEqual(walkshed["stops_input"], 1)  # Planned stop excluded
        self.assertEqual(walkshed["stops_snapped"], 1)
        self.assertGreater(walkshed["reachable_street_length_m"], 1500.0)
        self.assertGreater(walkshed["network_area_m2"], 0.0)
        self.assertLess(walkshed["network_area_m2"], walkshed["euclidean_area_m2"])
        self.assertGreater(walkshed["barrier_penalty_pct"], 0.0)
        self.assertIsNotNone(walkshed["walkshed_geojson"])


if __name__ == "__main__":
    unittest.main()
