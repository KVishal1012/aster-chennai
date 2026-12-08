"""Tests for rolling 30-day live MTC reliability archive collector."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import unittest

from public.collect_reliability_archive import build_snapshot, empty_archive, update_archive


class ReliabilityArchiveTests(unittest.TestCase):
    def test_snapshot_dedup_pruning_and_chronic_ranking(self) -> None:
        base_dt = datetime(2026, 12, 1, 3, 30, 0, tzinfo=timezone.utc)  # 09:00 IST (AM peak)
        old_dt = base_dt - timedelta(days=35)
        pm_dt = datetime(2026, 12, 2, 12, 30, 0, tzinfo=timezone.utc)  # 18:00 IST (PM peak)

        summary_am = {"datasets": {"speeds": {"city_median_kmph_now": 18.4}}}
        speeds_am = {
            "features": [
                {
                    "properties": {
                        "id": "cor-a",
                        "from_stop": "Broadway",
                        "to_stop": "Central",
                        "speed_kmph_now": 9.2,
                        "speed_kmph_typical": 18.0,
                        "congestion": 0.49,
                        "buses_last_hour": 12,
                    },
                    "geometry": {"type": "LineString", "coordinates": [[80.28, 13.09], [80.275, 13.082]]},
                },
                {
                    "properties": {
                        "id": "cor-b",
                        "from_stop": "Saidapet",
                        "to_stop": "Guindy",
                        "speed_kmph_now": 11.0,
                        "speed_kmph_typical": 22.0,
                        "congestion": 0.50,
                        "buses_last_hour": 8,
                    },
                    "geometry": {"type": "LineString", "coordinates": [[80.22, 13.02], [80.21, 13.01]]},
                },
            ]
        }
        vp = {
            "entity": [
                {"id": "B1", "vehicle": {"trip": {"routeId": "21G"}}},
                {"id": "B2", "vehicle": {"trip": {}}},
            ]
        }
        alerts = {"features": [{"id": "A1"}]}

        arch = empty_archive()
        # Old snapshot (>30 days) should be pruned once newer snapshot arrives
        old_snap = build_snapshot({"datasets": {"speeds": {"city_median_kmph_now": 30.0}}}, speeds_am, None, vp, old_dt)
        arch = update_archive(arch, old_snap, max_days=30)
        self.assertEqual(arch["summary"]["snapshot_count"], 1)

        snap1 = build_snapshot(summary_am, speeds_am, alerts, vp, base_dt)
        # Same 15m bucket replaces previous bucket rather than duplicating
        snap1_dup = build_snapshot({"datasets": {"speeds": {"city_median_kmph_now": 19.0}}}, speeds_am, alerts, vp, base_dt + timedelta(minutes=5))
        arch = update_archive(arch, snap1, max_days=30)
        arch = update_archive(arch, snap1_dup, max_days=30)
        self.assertEqual(arch["summary"]["snapshot_count"], 1)

        speeds_pm = {
            "features": [
                {
                    "properties": {
                        "id": "cor-a",
                        "from_stop": "Broadway",
                        "to_stop": "Central",
                        "speed_kmph_now": 8.0,
                        "speed_kmph_typical": 18.0,
                        "congestion": 0.56,
                        "buses_last_hour": 15,
                    },
                    "geometry": {"type": "LineString", "coordinates": [[80.28, 13.09], [80.275, 13.082]]},
                }
            ]
        }
        snap2 = build_snapshot({"datasets": {"speeds": {"city_median_kmph_now": 16.0}}}, speeds_pm, alerts, vp, pm_dt)
        arch = update_archive(arch, snap2, max_days=30)

        s = arch["summary"]
        self.assertEqual(s["snapshot_count"], 2)
        self.assertEqual(s["days_covered"], 2)
        self.assertEqual(s["am_peak_median_kmph"], 19.0)
        self.assertEqual(s["pm_peak_median_kmph"], 16.0)
        self.assertEqual(s["avg_city_median_kmph"], 17.5)
        self.assertEqual(s["chronic_bottlenecks"][0]["from_stop"], "Broadway")
        self.assertEqual(s["chronic_bottlenecks"][0]["appearances"], 2)
        # Dec 1 & 2, 2026 are Tue & Wed (weekdays)
        self.assertEqual(s["weekday_median_kmph"], 17.5)
        self.assertIsNone(s["weekend_median_kmph"])
        self.assertEqual(s["recurring_bottlenecks_count"], 1)
        self.assertEqual(len(s["daily_trend"]), 2)
        self.assertEqual(s["daily_trend"][0]["date"], "2026-12-01")
        self.assertEqual(s["daily_trend"][0]["am_kmph"], 19.0)
        self.assertEqual(s["daily_trend"][1]["pm_kmph"], 16.0)

        # Weekend snapshot (Dec 5, 2026 is Saturday) populates weekend_median_kmph
        sat_dt = datetime(2026, 12, 5, 4, 0, 0, tzinfo=timezone.utc)
        snap_sat = build_snapshot({"datasets": {"speeds": {"city_median_kmph_now": 25.0}}}, speeds_pm, alerts, vp, sat_dt)
        arch_sat = update_archive(arch, snap_sat, max_days=30)
        self.assertEqual(arch_sat["summary"]["weekend_median_kmph"], 25.0)
        self.assertEqual(arch_sat["summary"]["weekday_median_kmph"], 17.5)
        self.assertTrue(arch_sat["summary"]["daily_trend"][-1]["is_weekend"])


if __name__ == "__main__":
    unittest.main()
