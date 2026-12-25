"""Unit & integration tests for Arugil V2.4 Chennai Daily Commuter Pack."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import unittest

from public.transit_catalog import (
    build_transit_catalog,
    compact_transit_catalog,
    expand_transit_catalog,
)

ROOT = Path(__file__).resolve().parents[1]


class V24DailyCommuterTests(unittest.TestCase):
    def test_transit_catalog_exports_and_roundtrips_service_hours(self) -> None:
        qualified_dir = ROOT / "data" / "qualified"
        if not (qualified_dir / "gtfs_stop_departures.csv").is_file():
            self.skipTest("Qualified GTFS departures not present")
        v1 = build_transit_catalog(qualified_dir)
        routes_with_hours = [r for r in v1["routes"] if r.get("service_hours")]
        self.assertGreater(len(routes_with_hours), 3000)

        cmrl = [r for r in v1["routes"] if r["operator"] == "CMRL_P1"]
        self.assertTrue(cmrl)
        for r in cmrl:
            sh = r.get("service_hours")
            self.assertIsInstance(sh, list)
            self.assertEqual(len(sh), 2)
            self.assertLessEqual(sh[0], 300)
            self.assertGreaterEqual(sh[1], 1380)

        packed = compact_transit_catalog(v1)
        self.assertTrue(any("h" in r for r in packed["routes"]))
        expanded = expand_transit_catalog(packed)
        r0 = next(r for r in expanded["routes"] if r.get("service_hours"))
        self.assertEqual(len(r0["service_hours"]), 2)
        self.assertLessEqual(r0["service_hours"][0], r0["service_hours"][1])

    def test_v24_js_helpers_departures_trip_and_i18n(self) -> None:
        script = r"""
import assert from "node:assert/strict";
import {
  computeBearingDeg,
  compassFromBearing,
  classifyMtcBusRoute,
  computeStopDirectionInfo,
  formatStopDirectionLabel,
  evaluateServiceHoursStatus,
  isNightClockIst,
} from "./ui/commute/commuter_helpers.js";
import { buildCatalogIndex, computeNearbyDepartures } from "./ui/commute/departures.js";
import { estimateLegFareInr, planMultiModalTrip } from "./ui/commute/trip_planner.js";
import { buildRouteStripModel, renderRouteStripHtml } from "./ui/commute/route_strip.js";
import { COMMUTE_I18N, tCommute } from "./ui/core/i18n.js";

// 1. Strict EN/TA i18n parity
assert.deepEqual(
  Object.keys(COMMUTE_I18N.en).sort(),
  Object.keys(COMMUTE_I18N.ta).sort(),
  "EN and TA COMMUTE_I18N keys must stay strictly identical"
);

// 2. Compass bearing & paired stop direction split
assert.equal(compassFromBearing(computeBearingDeg(13.0, 80.2, 13.01, 80.2)).code, "N");
assert.equal(compassFromBearing(computeBearingDeg(13.0, 80.2, 12.99, 80.2)).code, "S");
assert.equal(compassFromBearing(computeBearingDeg(13.0, 80.2, 13.0, 80.21)).code, "E");

const synthCatalog = {
  stops: [
    { id: "S_A1", name: "Periyamedu", lat: 13.081, lon: 80.268, operator: "MTC" },
    { id: "S_A2", name: "Periyamedu", lat: 13.0815, lon: 80.2685, operator: "MTC" },
    { id: "S_S", name: "Island Ground", lat: 13.073, lon: 80.278, operator: "MTC" },
    { id: "S_N", name: "Redhills", lat: 13.19, lon: 80.18, operator: "MTC" },
  ],
  routes: [
    {
      id: "R_DAY",
      short_name: "242",
      name: "Redhills TO Island Ground",
      operator: "MTC",
      scheduled_trips: 40,
      ordered_stops: ["S_A1", "S_S"],
      service_hours: [360, 1260], // 06:00 - 21:00
    },
    {
      id: "R_NIGHT",
      short_name: "S25",
      name: "Island Ground TO Redhills",
      operator: "MTC",
      scheduled_trips: 30,
      ordered_stops: ["S_A2", "S_N"],
      service_hours: [300, 1490], // 05:00 - 00:50 next day
    },
    {
      id: "R_AC",
      short_name: "21G AC",
      name: "Periyamedu TO Island Ground",
      operator: "MTC",
      scheduled_trips: 20,
      ordered_stops: ["S_A1", "S_S"],
      service_hours: [360, 1320],
    },
    {
      id: "R_EXP",
      short_name: "570Et",
      name: "Periyamedu TO Island Ground",
      operator: "MTC",
      scheduled_trips: 18,
      ordered_stops: ["S_A1", "S_S"],
      service_hours: [360, 1380],
    },
  ],
};
const idx = buildCatalogIndex(synthCatalog);
assert.ok(idx.pairedStopNames.has("MTC::periyamedu"));

const dir1 = computeStopDirectionInfo({
  stop: synthCatalog.stops[0],
  routes: idx.routesByStopId.get("S_A1"),
  stopsById: idx.stopsById,
  pairedStopNames: idx.pairedStopNames,
});
assert.equal(dir1.isPaired, true);
assert.equal(dir1.compass.code, "SE");
assert.match(formatStopDirectionLabel(dir1, "en", tCommute), /Island Ground/);
assert.match(formatStopDirectionLabel(dir1, "ta", tCommute), /நோக்கி/);

// 3. Bus class classification & Vetri Payanam (Oct 2026) fare logic
assert.equal(classifyMtcBusRoute({ operator: "MTC", short_name: "S25" }).code, "small");
assert.equal(classifyMtcBusRoute({ operator: "MTC", short_name: "S25" }).vetriEligible, true);
assert.equal(classifyMtcBusRoute({ operator: "MTC", short_name: "570Et" }).code, "express");
assert.equal(classifyMtcBusRoute({ operator: "MTC", short_name: "570Et" }).vetriEligible, true);
assert.equal(classifyMtcBusRoute({ operator: "MTC", short_name: "21G AC" }).code, "ac");
assert.equal(classifyMtcBusRoute({ operator: "MTC", short_name: "21G AC" }).vetriEligible, false);

const stdFareOn = estimateLegFareInr({ operator: "MTC", distanceM: 5000, short_name: "242" }, { vetriPayanam: true });
assert.equal(stdFareOn.label, "₹0");
assert.equal(stdFareOn.vetriPayanam, true);

const acFareOn = estimateLegFareInr({ operator: "MTC", distanceM: 5000, short_name: "21G AC" }, { vetriPayanam: true });
assert.notEqual(acFareOn.label, "₹0");

const metroFareOn = estimateLegFareInr({ operator: "CMRL_P1", distanceM: 5000 }, { vetriPayanam: true });
assert.notEqual(metroFareOn.label, "₹0");

// 4. Service hours & Night window guardrails
// 20:30 IST on 2026-12-25 -> 15:00 UTC
const ms2030Ist = Date.UTC(2026, 11, 25, 15, 0, 0);
assert.equal(isNightClockIst(ms2030Ist), false);
const sEndSoon = evaluateServiceHoursStatus(synthCatalog.routes[0], ms2030Ist, "now");
assert.equal(sEndSoon.status, "ending_soon");
assert.equal(sEndSoon.minsUntilLast, 30);

// 23:00 IST on 2026-12-25 -> 17:30 UTC
const ms2300Ist = Date.UTC(2026, 11, 25, 17, 30, 0);
assert.equal(isNightClockIst(ms2300Ist), true);
assert.equal(evaluateServiceHoursStatus(synthCatalog.routes[0], ms2300Ist, "now").status, "closed");
assert.equal(evaluateServiceHoursStatus(synthCatalog.routes[1], ms2300Ist, "now").status, "operating");

// Post-midnight wrap: 00:30 IST -> 19:00 UTC prev day
const ms0030Ist = Date.UTC(2026, 11, 25, 19, 0, 0);
assert.equal(evaluateServiceHoursStatus(synthCatalog.routes[1], ms0030Ist, "now").status, "ending_soon");
assert.equal(evaluateServiceHoursStatus(synthCatalog.routes[1], ms0030Ist, "now").minsUntilLast, 20);

// 5. Near Me nightOnly filter
const nearNight = computeNearbyDepartures({
  lat: 13.0812,
  lon: 80.2682,
  radiusM: 400,
  nightOnly: true,
  catalog: synthCatalog,
  catalogIndex: idx,
  nowMs: ms2300Ist,
});
const nearRouteIds = nearNight.stops.flatMap((st) => st.departures.map((d) => d.routeId));
assert.ok(!nearRouteIds.includes("R_DAY"), "Day-only route should be filtered out in nightOnly mode");
assert.ok(nearRouteIds.includes("R_NIGHT"), "Night route should remain in nightOnly mode");

// 6. Trip planner Vetri Payanam + Night window integration
const tripVetri = planMultiModalTrip({
  fromLat: 13.081,
  fromLon: 80.268,
  toLat: 13.073,
  toLon: 80.278,
  catalog: synthCatalog,
  catalogIndex: idx,
  vetriPayanam: true,
  nowMs: ms2030Ist,
});
const r242 = tripVetri.itineraries.find((it) => it.legs[0].routeId === "R_DAY");
assert.ok(r242);
assert.equal(r242.estFareInr.label, "₹0");
assert.ok(r242.legs[0].warnings.some((w) => w.type === "ending_soon"));

const rAc = tripVetri.itineraries.find((it) => it.legs[0].routeId === "R_AC");
assert.ok(rAc);
assert.notEqual(rAc.estFareInr.label, "₹0");

const tripNight = planMultiModalTrip({
  fromLat: 13.0815,
  fromLon: 80.2685,
  toLat: 13.19,
  toLon: 80.18,
  catalog: synthCatalog,
  catalogIndex: idx,
  departureWindow: "night",
  nowMs: ms2300Ist,
});
assert.ok(tripNight.itineraries.length >= 1);
assert.equal(tripNight.itineraries[0].legs[0].routeId, "R_NIGHT");

// 7. Route strip renders operating-hours & bus-class pills
const stripModel = buildRouteStripModel({ route: synthCatalog.routes[1], stopsById: idx.stopsById, nowMs: ms2300Ist });
const stripHtml = renderRouteStripHtml(stripModel, "en");
assert.match(stripHtml, /service-hours-pill/);
assert.match(stripHtml, /05:00 – 00:50/);
assert.match(stripHtml, /bus-class-tag small/);
assert.match(stripHtml, /🌙 Night/);
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, f"Node test failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}")


if __name__ == "__main__":
    unittest.main()
