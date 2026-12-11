"""Unit & integration tests for Arugil V2.0 Milestone 1 (ES modules, Commute Mode, Near Me, Route Strip)."""

from __future__ import annotations

import json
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


class CommuteMilestone1Tests(unittest.TestCase):
    def test_public_build_emits_v2_es_modules_and_commute_shell(self) -> None:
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

            expected_modules = [
                "assets/modules/core/store.js",
                "assets/modules/core/i18n.js",
                "assets/modules/commute/departures.js",
                "assets/modules/commute/route_strip.js",
                "assets/modules/commute/commute_view.js",
            ]
            for rel in expected_modules:
                self.assertTrue((dist_dir / rel).is_file(), f"Missing ES module {rel}")

            index_html = (dist_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn('data-app-mode="commute"', index_html)
            self.assertIn('data-app-mode="equity"', index_html)
            self.assertIn('id="commuteDrawer"', index_html)
            self.assertIn(".commute-drawer", index_html)

            app_js = (dist_dir / "assets" / "app.js").read_text(encoding="utf-8")
            self.assertIn('import { initCommuteMode } from "./modules/commute/commute_view.js?v=', app_js)
            self.assertIn("window._arugilCommute = initCommuteMode", app_js)

            sw_js = (dist_dir / "sw.js").read_text(encoding="utf-8")
            self.assertIn("./assets/modules/commute/commute_view.js", sw_js)
            self.assertIn("./assets/modules/core/store.js", sw_js)

    def test_commute_es_modules_logic_in_node(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed in PATH")

        script = f"""
import assert from "node:assert/strict";
import {{ createStore, haversineMeters, walkMinutesFromMeters }} from "file://{ROOT}/ui/core/store.js";
import {{ COMMUTE_I18N, tCommute }} from "file://{ROOT}/ui/core/i18n.js";
import {{ computeNearbyDepartures, buildCatalogIndex, getCmrlScheduledHeadwayMin }} from "file://{ROOT}/ui/commute/departures.js";
import {{ buildRouteStripModel, renderRouteStripHtml }} from "file://{ROOT}/ui/commute/route_strip.js";

// 1. Store reactivity & geo helpers
const store = createStore({{ appMode: "commute", count: 0 }});
let seen = 0;
const unsub = store.subscribe((next) => {{ seen = next.count; }});
store.setState({{ count: 2 }});
assert.equal(seen, 2);
unsub();
store.setState({{ count: 5 }});
assert.equal(seen, 2);
assert.ok(haversineMeters(13.0827, 80.2707, 13.0827, 80.2707) < 1);
assert.equal(walkMinutesFromMeters(750), 10);

// 2. Bilingual i18n parity (EN & TA)
const enKeys = Object.keys(COMMUTE_I18N.en).sort();
const taKeys = Object.keys(COMMUTE_I18N.ta).sort();
assert.deepEqual(enKeys, taKeys);
assert.equal(tCommute("ta", "modeCommute"), "பயணம்");
assert.equal(tCommute("en", "walkEst", {{ min: 6 }}), "~6 min walk");

// 3. Near Me departures: LIVE_GPS vs SCHEDULED separation
const nowMs = Date.UTC(2026, 5, 10, 3, 30, 0); // 09:00 IST (weekday peak)
assert.equal(getCmrlScheduledHeadwayMin(nowMs), 6);

const catalog = {{
  stops: [
    {{ id: "MTC-1", name: "Central Bus Stand", lat: 13.0827, lon: 80.2707, operator: "MTC" }},
    {{ id: "MTC-2", name: "Park Town", lat: 13.0835, lon: 80.2730, operator: "MTC" }},
    {{ id: "CMRL-1", name: "Central Metro", lat: 13.0820, lon: 80.2750, operator: "CMRL_P1" }},
    {{ id: "MTC-FAR", name: "Tambaram", lat: 12.9249, lon: 80.1000, operator: "MTC" }},
  ],
  routes: [
    {{
      id: "MTC-29A",
      short_name: "29A",
      name: "Anna Square - Perambur",
      operator: "MTC",
      corridor: null,
      ordered_stops: ["MTC-1", "MTC-2"],
      scheduled_trips: 60,
      services: {{ "S1": ["MTC-1", "MTC-2"] }},
    }},
    {{
      id: "CMRL-BLUE",
      short_name: "Blue",
      name: "Airport - Wimco Nagar",
      operator: "CMRL_P1",
      corridor: "Blue Line (C1)",
      ordered_stops: ["CMRL-1"],
      scheduled_trips: 180,
      services: {{ "S2": ["CMRL-1"] }},
    }},
  ],
}};

const liveBuses = [
  {{
    routeId: "29A",
    hasRoute: true,
    vehId: "TN01N1234",
    lat: 13.0829,
    lon: 80.2710,
    delayMin: 3,
    stopEtas: {{ "MTC-1": {{ etaTs: Math.floor(nowMs / 1000) + 240, delayMin: 3 }} }},
  }},
  {{
    routeId: "29A",
    hasRoute: true,
    vehId: "TN01N5678",
    lat: 13.0831,
    lon: 80.2712,
    delayMin: 1,
    stopEtas: null,
  }},
];

const near = computeNearbyDepartures({{
  lat: 13.0827,
  lon: 80.2707,
  radiusM: 800,
  catalog,
  liveBuses,
  nowMs,
}});
assert.equal(near.stops.length, 3);
assert.equal(near.stops[0].stop.id, "MTC-1");
assert.equal(near.stops[0].departures[0].provenance, "LIVE_GPS");
assert.equal(near.stops[0].departures[0].etaMin, 4);
assert.equal(near.stops[0].departures[0].etaSource, "trip_update");

const metroStop = near.stops.find((s) => s.stop.id === "CMRL-1");
assert.ok(metroStop);
assert.equal(metroStop.departures[0].provenance, "SCHEDULED");
assert.equal(metroStop.departures[0].headwayMin, 6);

// 4. Live Route Strip & bunching detection
const idx = buildCatalogIndex(catalog);
const strip = buildRouteStripModel({{
  route: catalog.routes[0],
  stopsById: idx.stopsById,
  liveBuses,
  nowMs,
}});
assert.equal(strip.matchedBuses.length, 2);
assert.equal(strip.bunchingPairs.length, 1);
assert.ok(strip.matchedBuses[0].isBunched);
const htmlEn = renderRouteStripHtml(strip, "en");
assert.ok(htmlEn.includes("Bunching detected"));
assert.ok(htmlEn.includes("TN01N1234"));
const htmlTa = renderRouteStripHtml(strip, "ta");
assert.ok(htmlTa.includes("பேருந்து கூட்ட நெரிசல்"));
console.log("NODE_M1_OK");
"""
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Node M1 test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("NODE_M1_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
