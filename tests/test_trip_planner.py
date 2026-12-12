"""Unit & integration tests for Arugil V2.1 A-to-B Multi-Modal Trip Planner and V2.0 polish helpers."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from cities.chennai.adapters.acquire_gtfs import qualify_gtfs
from cities.chennai.adapters.acquire_wards import qualify_wards
from core.boundary_check import check_public_build
from public.build_public import build_public_dist
from tests.test_public_build import (
    CITY_CONFIG_PATH,
    PRESETS_PATH,
    SOURCES_PATH,
    _write_synthetic_gtfs,
    _write_synthetic_wards,
)

ROOT = Path(__file__).resolve().parents[1]


class TripPlannerTests(unittest.TestCase):
    def test_public_build_emits_trip_planner_and_hash_busts_imports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_gtfs = tmp_path / "gtfs.zip"
            _write_synthetic_gtfs(raw_gtfs)
            raw_bounds = tmp_path / "bounds"
            _write_synthetic_wards(raw_bounds)

            qual_dir = tmp_path / "qualified"
            qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)

            dist_dir = tmp_path / "dist-public"
            summary = build_public_dist(
                qualified_dir=qual_dir,
                dist_dir=dist_dir,
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                sources_path=SOURCES_PATH,
            )
            self.assertTrue(summary["boundary_check_passed"])
            check_public_build(dist_dir)

            tp_path = dist_dir / "assets" / "modules" / "commute" / "trip_planner.js"
            self.assertTrue(tp_path.is_file(), "Missing emitted trip_planner.js")

            commute_view = (
                dist_dir / "assets" / "modules" / "commute" / "commute_view.js"
            ).read_text(encoding="utf-8")
            self.assertIn("./trip_planner.js?v=", commute_view)

            sw_js = (dist_dir / "sw.js").read_text(encoding="utf-8")
            self.assertIn("./assets/modules/commute/trip_planner.js?v=", sw_js)

    def test_trip_planner_and_polish_helpers_in_node(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed in PATH")

        script = f"""
import assert from "node:assert/strict";
import {{ formatDistanceM, formatRouteDisplayName }} from "file://{ROOT}/ui/core/store.js";
import {{ searchUnified, searchPlacesAndStops }} from "file://{ROOT}/ui/core/search_index.js";
import {{ planMultiModalTrip, POPULAR_CHENNAI_TRIPS }} from "file://{ROOT}/ui/commute/trip_planner.js";

// 1. Formatters (route names + EN/TA units)
assert.equal(formatRouteDisplayName("Island groundTO Redhills"), "Island Ground → Redhills");
assert.equal(formatRouteDisplayName("Redhills TO  Island ground"), "Redhills → Island Ground");
assert.equal(formatRouteDisplayName("MSB-TBM"), "MSB → TBM");
assert.equal(formatDistanceM(450, "en"), "450 m");
assert.equal(formatDistanceM(450, "ta"), "450 மீ");
assert.equal(formatDistanceM(2100, "ta"), "2.1 கி.மீ");

// 2. Smart search case-insensitive route deduplication & place/stop filter
const catalog = {{
  stops: [
    {{ id: "S1", name: "Central Metro", lat: 13.0827, lon: 80.2707, operator: "CMRL_P1" }},
    {{ id: "S2", name: "Guindy Metro", lat: 13.0067, lon: 80.2206, operator: "CMRL_P1" }},
    {{ id: "S3", name: "Guindy Bus Stand", lat: 13.0072, lon: 80.2215, operator: "MTC" }},
    {{ id: "S4", name: "Adyar Depot", lat: 13.0012, lon: 80.2565, operator: "MTC" }},
    {{ id: "S5", name: "Airport Metro", lat: 12.9822, lon: 80.1636, operator: "CMRL_P1" }},
  ],
  routes: [
    {{
      id: "MTC-21G-low",
      short_name: "21G ct1",
      name: "Broadway TO Tambaram",
      operator: "MTC",
      scheduled_trips: 8,
      ordered_stops: ["S3", "S4"],
    }},
    {{
      id: "MTC-21G-hi",
      short_name: "21G CT1",
      name: "Broadway TO Tambaram",
      operator: "MTC",
      scheduled_trips: 40,
      ordered_stops: ["S3", "S4"],
    }},
    {{
      id: "CMRL-C1",
      short_name: "SWN-SAP",
      name: "Wimco Nagar Metro - Airport",
      operator: "CMRL_P1",
      corridor: "Blue Line (C1)",
      scheduled_trips: 145,
      ordered_stops: ["S1", "S2", "S5"],
    }},
    {{
      id: "MTC-47A",
      short_name: "47A",
      name: "Guindy TO Adyar",
      operator: "MTC",
      scheduled_trips: 60,
      ordered_stops: ["S3", "S4"],
    }},
  ],
}};

const dupHits = searchUnified({{ query: "21G ct1", catalog, limit: 10 }}).filter((h) => h.type === "route");
assert.equal(dupHits.length, 1);
assert.equal(dupHits[0].title, "21G CT1");

const tpHits = searchPlacesAndStops({{ query: "21G", catalog, limit: 10 }});
assert.ok(tpHits.every((h) => h.type !== "route"));

// 3. Direct trip: Central -> Airport via Blue Line Metro (strictly SCHEDULED)
const fixedNow = Date.UTC(2026, 11, 9, 4, 0, 0); // 09:30 IST peak
const directRes = planMultiModalTrip({{
  fromLat: 13.0828,
  fromLon: 80.2708,
  toLat: 12.9823,
  toLon: 80.1637,
  catalog,
  nowMs: fixedNow,
}});
assert.ok(directRes.itineraries.length >= 1);
const metroItin = directRes.itineraries[0];
assert.equal(metroItin.transfers, 0);
assert.equal(metroItin.legs[0].operator, "CMRL_P1");
assert.equal(metroItin.legs[0].provenance, "SCHEDULED");
assert.ok(metroItin.legs[0].coords.length === 3);

// 4. Reverse direction check: Airport -> Central has NO direct hit on southbound-only S1->S2->S5
const revRes = planMultiModalTrip({{
  fromLat: 12.9823,
  fromLon: 80.1637,
  toLat: 13.0828,
  toLon: 80.2708,
  catalog,
  nowMs: fixedNow,
}});
assert.equal(revRes.itineraries.length, 0);

// 5. 1-Transfer Multi-Modal: Central -> Adyar (Metro S1->S2, transfer walk ~112m S2->S3, Bus 47A S3->S4)
const txRes = planMultiModalTrip({{
  fromLat: 13.0828,
  fromLon: 80.2708,
  toLat: 13.0012,
  toLon: 80.2565,
  catalog,
  liveBuses: [{{ vehId: "TN01-47A", routeId: "47A", hasRoute: true, lat: 13.0072, lon: 80.2215, delayMin: 1 }}],
  nowMs: fixedNow,
}});
assert.ok(txRes.itineraries.length >= 1);
const mm = txRes.itineraries[0];
assert.equal(mm.transfers, 1);
assert.deepEqual(mm.modes, ["CMRL_P1", "MTC"]);
assert.equal(mm.legs[0].provenance, "SCHEDULED");
assert.ok(mm.transferWalk && mm.transferWalk.distanceM < 250);
assert.ok(Array.isArray(POPULAR_CHENNAI_TRIPS) && POPULAR_CHENNAI_TRIPS.length >= 4);

console.log("NODE_V21_TRIP_OK");
"""
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"Node Trip Planner test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        self.assertIn("NODE_V21_TRIP_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
