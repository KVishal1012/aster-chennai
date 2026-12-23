"""Comprehensive tests for Arugil V2.2 Tracks 1, 2, and 3."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from cities.chennai.adapters.acquire_gtfs import qualify_gtfs
from cities.chennai.adapters.acquire_wards import qualify_wards
from core.boundary_check import check_public_build
from public.build_public import build_public_dist
from tests.test_public_build import (
    CITY_CONFIG_PATH,
    LOCALITIES_PATH,
    PRESETS_PATH,
    SOURCES_PATH,
    _write_synthetic_gtfs,
    _write_synthetic_wards,
)

ROOT = Path(__file__).resolve().parents[1]
PHASE2_IMPACT_PATH = ROOT / "data" / "public_archive" / "chennai_phase2_impact.json"
PHASE2_PLANNED_PATH = ROOT / "cities" / "chennai" / "cmrl_phase2_planned.json"


class TracksV22Tests(unittest.TestCase):
    def test_track1_fares_window_saved_trips_and_track2_signals_via_node(self) -> None:
        js_test = r"""
import assert from "node:assert/strict";
import { estimateLegFareInr, planMultiModalTrip } from "./ui/commute/trip_planner.js";
import { buildTripId, isTripSaved, loadSavedCommutes, removeSavedTrip, toggleSavedTrip } from "./ui/commute/saved_commutes.js";
import { createMemorySignalStore, processSignalSubmission } from "./api/signals.js";
import { buildAreaRiderSummary } from "./ui/signals/civic_rollup.js";

// 1. Official fare slab tests
const metroShort = estimateLegFareInr({ operator: "CMRL_P1", distanceM: 1800 });
assert.equal(metroShort.max, 10);
assert.equal(metroShort.min, 8);
const metroMid = estimateLegFareInr({ operator: "CMRL_P1", distanceM: 11000 });
assert.equal(metroMid.max, 30);
assert.equal(metroMid.min, 24);
const metroLong = estimateLegFareInr({ operator: "CMRL_P1", distanceM: 25000 });
assert.equal(metroLong.max, 50);

const railFare = estimateLegFareInr({ operator: "SRR", distanceM: 15000 });
assert.equal(railFare.min, 5);
assert.equal(railFare.max, 5);

const mtcFare = estimateLegFareInr({ operator: "MTC", distanceM: 9000 });
assert.equal(mtcFare.min, 7);
assert.equal(mtcFare.max, 25);

// 2. Time-of-day planner disables LIVE_GPS outside "now" and attaches estFareInr
const catalog = {
  stops: [
    { id: "S1", name: "Central", lat: 13.0827, lon: 80.2707, operator: "MTC" },
    { id: "S2", name: "Guindy", lat: 13.0067, lon: 80.2206, operator: "MTC" },
  ],
  routes: [
    {
      id: "R1",
      short_name: "21G",
      name: "Central - Tambaram",
      operator: "MTC",
      scheduled_trips: 80,
      ordered_stops: ["S1", "S2"],
    },
  ],
};
const liveBuses = [
  { routeId: "21G", hasRoute: true, vehId: "BUS-1", lat: 13.0820, lon: 80.2700, stopEtas: { S1: { etaTs: Math.floor((Date.now() + 240000) / 1000) } } },
];
const nowPlan = planMultiModalTrip({
  fromLat: 13.0827, fromLon: 80.2707, toLat: 13.0067, toLon: 80.2206,
  catalog, liveBuses, departureWindow: "now",
});
assert.equal(nowPlan.itineraries.length, 1);
assert.equal(nowPlan.itineraries[0].legs[0].provenance, "LIVE_GPS");
assert.ok(nowPlan.itineraries[0].estFareInr.min >= 5);

const pmPlan = planMultiModalTrip({
  fromLat: 13.0827, fromLon: 80.2707, toLat: 13.0067, toLon: 80.2206,
  catalog, liveBuses, departureWindow: "weekday_pm",
});
assert.equal(pmPlan.departureWindow, "weekday_pm");
assert.equal(pmPlan.itineraries[0].legs[0].provenance, "SCHEDULED");

// 3. Saved trips backward compatibility & toggle/remove
const backing = new Map([["arugil_saved_commutes_v2", JSON.stringify({ stops: [{ stopId: "S1" }], routes: [] })]]);
const memStorage = {
  getItem: (k) => backing.get(k) ?? null,
  setItem: (k, v) => backing.set(k, v),
};
const legacyLoaded = loadSavedCommutes(memStorage);
assert.deepEqual(legacyLoaded.trips, []);
const tid = buildTripId({ lat: 13.0827, lon: 80.2707 }, { lat: 12.9822, lon: 80.1636 });
const afterSave = toggleSavedTrip({
  from: { label: "Central", lat: 13.0827, lon: 80.2707 },
  to: { label: "Airport", lat: 12.9822, lon: 80.1636 },
}, memStorage);
assert.equal(isTripSaved(afterSave, tid), true);
const afterRemove = removeSavedTrip(tid, memStorage);
assert.equal(isTripSaved(afterRemove, tid), false);

// 4. Outer local body Rider Signals (areaId + by_area + buildAreaRiderSummary)
const store = createMemorySignalStore();
const subRes = await processSignalSubmission({
  signalType: "stop_blocked",
  targetId: "TBM_STOP_1",
  stopId: "TBM_STOP_1",
  areaId: "Tambaram",
  deviceToken: "dev-test-1",
}, store, 1700000000000);
assert.equal(subRes.status, 201);
const rollup = await store.getCivicRollup(30, 1700000001000);
assert.equal(rollup.by_area.tambaram.total, 1);
assert.equal(rollup.by_area.tambaram.by_type.stop_blocked, 1);
const areaSum = buildAreaRiderSummary(rollup, "tambaram");
assert.equal(areaSum.hasData, true);
assert.equal(areaSum.totalReports, 1);
console.log("NODE_V22_OK");
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", js_test],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"Node V2.2 suite failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        self.assertIn("NODE_V22_OK", proc.stdout)

    def test_track3_phase2_impact_archive_invariants(self) -> None:
        self.assertTrue(PHASE2_IMPACT_PATH.is_file(), f"Missing {PHASE2_IMPACT_PATH}")
        doc = json.loads(PHASE2_IMPACT_PATH.read_text(encoding="utf-8"))
        self.assertEqual(doc["schema_version"], "arugil-phase2-impact-sim/v1")
        self.assertEqual(doc["lifecycle"], "projected_simulation")
        self.assertIs(doc["exclude_from_operating_metrics"], True)
        self.assertEqual(doc["stations_simulated"], 34)
        self.assertEqual(len(doc["wards"]), 200)
        self.assertEqual(len(doc["outer_bodies"]), 12)

        # Validate monotonic non-negative deltas across all units and substantial Metro uplift
        for coll_name in ("wards", "outer_bodies"):
            for uid, cal_map in doc[coll_name].items():
                for cal_mode, win_map in cal_map.items():
                    for wid, rad_map in win_map.items():
                        for rad, cell in rad_map.items():
                            self.assertGreaterEqual(cell["a_freq"], cell["b_freq"], f"{coll_name}:{uid}:{wid}:{rad}")
                            self.assertGreaterEqual(cell["d_freq"], 0.0)
                            self.assertGreaterEqual(cell["m_a"], cell["m_b"], f"metro {coll_name}:{uid}:{wid}:{rad}")
                            self.assertGreaterEqual(cell["m_d"], 0.0)
                            if cell["res_gain"] is not None:
                                self.assertGreaterEqual(cell["res_gain"], 0)
                            if cell["m_res"] is not None:
                                self.assertGreaterEqual(cell["m_res"], 0)

        metro_pm_800 = doc["summary"]["metro"]["all_including_expired"]["weekday_pm"]["800"]
        self.assertGreater(metro_pm_800["m_d"], 0.5)
        self.assertGreater(metro_pm_800["m_res"], 50_000)

    def test_track3_public_build_isolation_without_optional_impact_archive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_gtfs = tmp_path / "gtfs.zip"
            _write_synthetic_gtfs(raw_gtfs)
            raw_bounds = tmp_path / "bounds"
            _write_synthetic_wards(raw_bounds)

            qual_dir = tmp_path / "qualified"
            qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)

            dist_dir = tmp_path / "dist"
            build_public_dist(
                qualified_dir=qual_dir,
                dist_dir=dist_dir,
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                sources_path=SOURCES_PATH,
                localities_path=LOCALITIES_PATH,
            )
            check_public_build(dist_dir)
            self.assertFalse((dist_dir / "data-public" / "phase2_impact.json").exists())
            index_html = (dist_dir / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("200 Greater Chennai Corporation wards", index_html)
            self.assertIn("200 GCC wards + 12 outer municipalities", index_html)
            self.assertNotIn("cmrl_phase2_planned", index_html)


if __name__ == "__main__":
    unittest.main()
