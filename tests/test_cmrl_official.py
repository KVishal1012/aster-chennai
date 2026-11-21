"""Tests for CMRL official published headway supplement adapter."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import tempfile
import unittest

from cities.chennai.adapters.acquire_cmrl_official import (
    DEFAULT_HEADWAYS_PATH,
    qualify_cmrl_official,
)
from core.contracts import load_city_config
from core.gtfs_screening import compute_stop_window_departures

ROOT = Path(__file__).resolve().parents[1]
CITY_CONFIG_PATH = ROOT / "cities" / "chennai" / "city.config.json"


class CmrlOfficialHeadwayTests(unittest.TestCase):
    def test_qualify_cmrl_official_repairs_agency_and_activates_metro(self) -> None:
        cfg = load_city_config(CITY_CONFIG_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            qual_dir = Path(tmp)
            # Minimal routes & departures with expired 2021 CMRL-WD and blank agency_id
            (qual_dir / "gtfs_routes.json").write_text(
                json.dumps(
                    [
                        {
                            "route_id": "CMRL-1",
                            "route_short_name": "SWN-SAP",
                            "route_long_name": "Wimco Nagar Metro - Airport",
                            "agency_id": "",
                            "operator_id": "CMRL_P1",
                        },
                        {
                            "route_id": "CMRL-2",
                            "route_short_name": "SMM-SCC",
                            "route_long_name": "St.Thomas Mount - Central Metro",
                            "agency_id": "",
                            "operator_id": "CMRL_P1",
                        },
                    ]
                ),
                encoding="utf-8",
            )
            dep_csv = qual_dir / "gtfs_stop_departures.csv"
            with dep_csv.open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(
                    ["stop_id", "trip_id", "route_id", "service_id", "operator_id", "mode", "lifecycle", "departure_seconds"]
                )
                w.writerow(["CMRL-101", "T1", "CMRL-1", "CMRL-WD", "CMRL_P1", "metro", "operating", 28800])
                w.writerow(["CMRL-201", "T2", "CMRL-2", "CMRL-WD", "CMRL_P1", "metro", "operating", 28800])

            report = qualify_cmrl_official(DEFAULT_HEADWAYS_PATH, qual_dir)
            self.assertEqual(report["repaired_blank_agency_routes"], 2)
            self.assertEqual(report["stops_covered"], 2)
            self.assertGreater(report["departures_generated"], 100)

            base_cals = [
                {
                    "service_id": "CMRL-WD",
                    "monday": 1,
                    "tuesday": 1,
                    "wednesday": 1,
                    "thursday": 1,
                    "friday": 1,
                    "saturday": 1,
                    "sunday": 0,
                    "start_date": "20210420",
                    "end_date": "20211231",
                    "is_expired_against_utc_today": True,
                }
            ]
            # Without supplement, active_only excludes expired CMRL-WD completely
            without_sup = compute_stop_window_departures(
                cfg, base_cals, dep_csv, include_expired_calendars=False
            )
            self.assertEqual(without_sup, {})

            # With official CMRL supplement, active_only has frequent Metro departures!
            sup_cals = base_cals + json.loads(
                (qual_dir / "cmrl_official_calendar.json").read_text(encoding="utf-8")
            )
            with_sup = compute_stop_window_departures(
                cfg,
                sup_cals,
                dep_csv,
                include_expired_calendars=False,
                supplement_departures_paths=[qual_dir / "cmrl_official_departures.csv"],
            )
            self.assertIn("CMRL-101", with_sup)
            self.assertIn("CMRL-201", with_sup)
            self.assertTrue(with_sup["CMRL-101"]["weekday_am"]["is_frequent"])
            self.assertFalse(with_sup["CMRL-101"]["weekday_am"]["uses_expired_calendar"])
            self.assertGreater(with_sup["CMRL-101"]["saturday_midday"]["departures"], 0)


if __name__ == "__main__":
    unittest.main()
