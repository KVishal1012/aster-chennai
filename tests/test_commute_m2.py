"""Unit & integration tests for Arugil V2.0 Milestone 2 (/api/live, Smart Search, Saved Commutes, Watch Alerts)."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from cities.chennai.adapters.acquire_gtfs import qualify_gtfs
from cities.chennai.adapters.acquire_wards import qualify_wards
from core.boundary_check import check_api_routes, check_public_build
from public.build_public import build_public_dist
from tests.test_public_build import (
    CITY_CONFIG_PATH,
    PRESETS_PATH,
    SOURCES_PATH,
    _write_synthetic_gtfs,
    _write_synthetic_wards,
)

ROOT = Path(__file__).resolve().parents[1]


class CommuteMilestone2Tests(unittest.TestCase):
    def test_api_boundary_check_passes_and_fails_closed_on_lab_leak(self) -> None:
        check_api_routes(ROOT / "api")
        with tempfile.TemporaryDirectory() as tmp:
            bad_api = Path(tmp) / "api"
            bad_api.mkdir()
            (bad_api / "leaky.js").write_text('const x = "ASTER_LAB_PRIVATE";\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                check_api_routes(bad_api)

    def test_public_build_emits_m2_modules_and_api_live_fallback(self) -> None:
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

            for rel in (
                "assets/modules/core/search_index.js",
                "assets/modules/commute/saved_commutes.js",
                "assets/modules/commute/watch_alerts.js",
            ):
                self.assertTrue((dist_dir / rel).is_file(), f"Missing M2 module {rel}")

            app_js = (dist_dir / "assets" / "app.js").read_text(encoding="utf-8")
            self.assertIn("/api/live?min_buses=", app_js)
            self.assertIn("arugil-live-proxy/v1", app_js)

            sw_js = (dist_dir / "sw.js").read_text(encoding="utf-8")
            self.assertIn("./assets/modules/core/search_index.js", sw_js)
            self.assertIn("./assets/modules/commute/saved_commutes.js", sw_js)
            self.assertIn("./assets/modules/commute/watch_alerts.js", sw_js)

    def test_m2_es_modules_and_api_live_normalizer_in_node(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed in PATH")

        script = f"""
import assert from "node:assert/strict";
import {{ normalizeLivePayload }} from "file://{ROOT}/api/live.js";
import {{ searchUnified }} from "file://{ROOT}/ui/core/search_index.js";
import {{
  loadSavedCommutes,
  toggleSavedStop,
  setSavedStopTag,
  toggleSavedRoute,
  findCorridorAlertsNear,
}} from "file://{ROOT}/ui/commute/saved_commutes.js";
import {{ createWatchAlert, evaluateWatchAlert }} from "file://{ROOT}/ui/commute/watch_alerts.js";

// 1. /api/live normalizer
const nowMs = Date.UTC(2026, 5, 10, 4, 0, 0);
const liveNorm = normalizeLivePayload({{
  sum: {{ datasets: {{ speeds: {{ freshness: {{ source_updated: Math.floor(nowMs / 1000) }} }} }} }},
  sp: {{
    features: [{{
      properties: {{ from_stop: "Guindy", to_stop: "Saidapet", speed_kmph_now: 9.5, speed_kmph_typical: 22, congestion: 0.57, buses_last_hour: 12 }},
      geometry: {{ type: "LineString", coordinates: [[80.2206, 13.0067], [80.2230, 13.0210]] }},
    }}],
  }},
  al: {{
    features: [{{
      properties: {{ type: "traffic_jam", place: "Kathipara", text: "Heavy slow moving" }},
      geometry: {{ type: "Point", coordinates: [80.205, 13.007] }},
    }}],
  }},
  alHist: {{ features: [] }},
  vp: {{
    entity: [{{
      id: "v1",
      vehicle: {{
        trip: {{ routeId: "21G", tripId: "T1" }},
        vehicle: {{ id: "TN01N9999", label: "K9999" }},
        position: {{ latitude: 13.0067, longitude: 80.2206, speed: 5.0 }},
      }},
    }}],
  }},
  tu: {{
    entity: [{{
      tripUpdate: {{
        trip: {{ tripId: "T1" }},
        stopTimeUpdate: [{{ stopId: "MTC-G1", arrival: {{ time: Math.floor(nowMs / 1000) + 180, delay: 120 }} }}],
      }},
    }}],
  }},
  nowMs,
}});
assert.equal(liveNorm.schema_version, "arugil-live-proxy/v1");
assert.equal(liveNorm.buses.length, 1);
assert.equal(liveNorm.buses[0].routeId, "21G");
assert.equal(liveNorm.buses[0].speedKmph, 18);
assert.equal(liveNorm.buses[0].stopEtas["MTC-G1"].delayMin, 2);
assert.equal(liveNorm.bottlenecks.length, 1);
assert.equal(liveNorm.alerts.length, 1);

// 2. Unified Smart Search (routes, CMBT/Tamil aliases, stops, wards)
const catalog = {{
  routes: [{{ id: "MTC-21G", short_name: "21G", name: "Broadway - Tambaram", operator: "MTC" }}],
  stops: [{{ id: "MTC-G1", name: "Guindy Estate", lat: 13.0067, lon: 80.2206, operator: "MTC" }}],
}};
const wards = [{{ ward_no: 119, zone_name: "Teynampet", localities: ["Mylapore"] }}];

const rBus = searchUnified({{ query: "21G", catalog, wards }});
assert.equal(rBus[0].type, "route");
assert.equal(rBus[0].id, "MTC-21G");

const rCmbt = searchUnified({{ query: "CMBT", catalog, wards }});
assert.equal(rCmbt[0].type, "place");
assert.ok(rCmbt[0].title.includes("Koyambedu"));

const rTamil = searchUnified({{ query: "கோயம்பேடு", catalog, wards }});
assert.equal(rTamil[0].type, "place");
assert.ok(rTamil[0].title.includes("Koyambedu"));

const rWard = searchUnified({{ query: "ward 119", catalog, wards }});
assert.ok(rWard.some((x) => x.type === "ward" && x.wardNo === 119));

// 3. Saved Commutes + unique Home tag + corridor alerts
const mem = new Map();
const mockStorage = {{
  getItem: (k) => mem.get(k) ?? null,
  setItem: (k, v) => mem.set(k, String(v)),
}};
toggleSavedStop({{ id: "S1", name: "Guindy", lat: 13.0067, lon: 80.2206, operator: "MTC" }}, "home", mockStorage);
toggleSavedStop({{ id: "S2", name: "Adyar", lat: 13.0012, lon: 80.2565, operator: "MTC" }}, "pinned", mockStorage);
const afterTag = setSavedStopTag("S2", "home", mockStorage);
assert.equal(afterTag.stops.find((s) => s.stopId === "S2").tag, "home");
assert.equal(afterTag.stops.find((s) => s.stopId === "S1").tag, "pinned");
const afterRoute = toggleSavedRoute(catalog.routes[0], mockStorage);
assert.equal(afterRoute.routes.length, 1);
assert.equal(loadSavedCommutes(mockStorage).routes[0].shortName, "21G");

const corr = findCorridorAlertsNear({{
  lat: 13.0067,
  lon: 80.2206,
  alerts: liveNorm.alerts,
  bottlenecks: liveNorm.bottlenecks,
  radiusM: 2500,
}});
assert.equal(corr.alerts.length, 1);
assert.equal(corr.bottlenecks.length, 1);

// 4. In-App Watch Alerts
const watch = createWatchAlert({{ routeId: "MTC-21G", routeShortName: "21G", thresholdMin: 5 }});
const evalHot = evaluateWatchAlert({{ watch, routeStripModel: {{ matchedBuses: [{{ vehId: "K9999", etaMin: 3 }}] }} }});
assert.equal(evalHot.triggered, true);
assert.equal(evalHot.etaMin, 3);
const evalCold = evaluateWatchAlert({{ watch, routeStripModel: {{ matchedBuses: [{{ vehId: "K9999", etaMin: 9 }}] }} }});
assert.equal(evalCold.triggered, false);

console.log("NODE_M2_OK");
"""
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Node M2 test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("NODE_M2_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
