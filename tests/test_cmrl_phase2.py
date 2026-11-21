"""Unit tests for CMRL Phase 2 planned corridors comparison layer."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from cities.chennai.adapters.acquire_cmrl_phase2 import (
    PLANNED_LIFECYCLE,
    SOURCE_KEY,
    qualify_cmrl_phase2,
)
from core.contracts import load_city_config, validate_source_scoped_record
from core.gtfs_screening import compute_stop_window_departures, run_spatial_screening

ROOT = Path(__file__).resolve().parents[1]
CITY_CONFIG_PATH = ROOT / "cities" / "chennai" / "city.config.json"
SOURCES_PATH = ROOT / "cities" / "chennai" / "sources.json"
PHASE2_INPUT_PATH = ROOT / "cities" / "chennai" / "cmrl_phase2_planned.json"


class CmrlPhase2Tests(unittest.TestCase):
    def test_qualify_cmrl_phase2_emits_source_scoped_planned_records(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "qualified"
            report = qualify_cmrl_phase2(
                input_path=PHASE2_INPUT_PATH,
                city_config_path=CITY_CONFIG_PATH,
                sources_path=SOURCES_PATH,
                out_dir=out_dir,
            )
            self.assertEqual(report["lifecycle"], PLANNED_LIFECYCLE)
            self.assertTrue(report["exclude_from_operating_metrics"])
            self.assertEqual(set(report["corridor_station_counts"].keys()), {"C3", "C4", "C5"})
            self.assertGreaterEqual(report["stations_accepted"], 30)
            self.assertEqual(report["stations_excluded"], 0)

            qualified_path = out_dir / "cmrl_phase2_planned.json"
            self.assertTrue(qualified_path.exists())
            payload = json.loads(qualified_path.read_text(encoding="utf-8"))

            self.assertEqual(payload["source_key"], SOURCE_KEY)
            self.assertEqual(payload["lifecycle"], PLANNED_LIFECYCLE)
            self.assertEqual(payload["original_status"], PLANNED_LIFECYCLE)
            self.assertTrue(payload["exclude_from_operating_metrics"])
            self.assertIn("never be merged", payload["disclosure"].lower())

            for station in payload["stations"]:
                validate_source_scoped_record(station)
                self.assertEqual(station["source_key"], SOURCE_KEY)
                self.assertEqual(station["lifecycle"], PLANNED_LIFECYCLE)
                self.assertEqual(station["original_status"], PLANNED_LIFECYCLE)
                self.assertEqual(station["operator_id"], "CMRL_P2")
                self.assertTrue(station["exclude_from_operating_metrics"])

    def test_rejects_non_planned_lifecycle_tag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bad_doc = json.loads(PHASE2_INPUT_PATH.read_text(encoding="utf-8"))
            bad_doc["stations"][0]["lifecycle"] = "operating"
            bad_input = tmp_path / "bad_phase2.json"
            bad_input.write_text(json.dumps(bad_doc), encoding="utf-8")

            with self.assertRaises(ValueError):
                qualify_cmrl_phase2(
                    input_path=bad_input,
                    city_config_path=CITY_CONFIG_PATH,
                    sources_path=SOURCES_PATH,
                    out_dir=tmp_path / "qualified",
                )

    def test_gtfs_screening_excludes_phase2_from_operating_counts(self) -> None:
        cfg = load_city_config(CITY_CONFIG_PATH)
        calendar_rows = [
            {
                "service_id": "MTC-Regular",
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
            tmp_path = Path(tmp)
            dep_csv = tmp_path / "departures.csv"
            dep_csv.write_text(
                "stop_id,trip_id,route_id,service_id,operator_id,mode,lifecycle,departure_seconds\n"
                "MTC-100,T1,MTC-1,MTC-Regular,MTC,bus,operating,27000\n"
                "MTC-100,T2,MTC-1,MTC-Regular,MTC,bus,operating,27600\n"
                "CMRL2-C3-08,TP1,CMRL2-C3,MTC-Regular,CMRL_P2,metro,planned_under_construction,27000\n"
                "CMRL2-C3-08,TP2,CMRL2-C3,MTC-Regular,CMRL_P2,metro,planned_under_construction,27600\n"
                "CMRL2-C3-08,TP3,CMRL2-C3,MTC-Regular,CMRL_P2,metro,planned_under_construction,28200\n"
                "CMRL2-C3-08,TP4,CMRL2-C3,MTC-Regular,CMRL_P2,metro,planned_under_construction,28800\n",
                encoding="utf-8",
            )

            stop_metrics = compute_stop_window_departures(
                cfg=cfg,
                calendar_rows=calendar_rows,
                departures_csv_path=dep_csv,
            )
            self.assertIn("MTC-100", stop_metrics)
            self.assertEqual(stop_metrics["MTC-100"]["weekday_am"]["departures"], 2)
            self.assertNotIn("CMRL2-C3-08", stop_metrics)

            wards_fc = {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {
                            "source_record_id": "Ward_1",
                            "ward_no": 1,
                            "zone_no": "Z1",
                            "zone_name": "Zone 1",
                        },
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [
                                [
                                    [80.260, 13.025],
                                    [80.275, 13.025],
                                    [80.275, 13.040],
                                    [80.260, 13.040],
                                    [80.260, 13.025],
                                ]
                            ],
                        },
                    }
                ],
            }
            stops = [
                {"stop_id": "CMRL2-C3-08", "stop_lat": 13.0337, "stop_lon": 80.2683},
            ]
            screening = run_spatial_screening(
                cfg=cfg,
                stops=stops,
                stop_window_metrics=stop_metrics,
                admin_units_geojson=wards_fc,
            )
            for row in screening["city_summary"]:
                if row["window_id"] == "weekday_am":
                    self.assertEqual(row["active_stops_count"], 0)
                    self.assertEqual(row["frequent_stops_count"], 0)
                    self.assertEqual(row["admin_area_any_pct"], 0.0)
                    self.assertEqual(row["admin_area_frequent_pct"], 0.0)


if __name__ == "__main__":
    unittest.main()
