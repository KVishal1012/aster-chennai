"""Unit & integration tests for Arugil V2.1 Transfer Graph, Live Reliability, and Disclosures."""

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
from public.transfer_graph import build_transfer_graph
from tests.test_public_build import (
    CITY_CONFIG_PATH,
    PRESETS_PATH,
    SOURCES_PATH,
    _write_synthetic_gtfs,
    _write_synthetic_wards,
)

ROOT = Path(__file__).resolve().parents[1]


class TripPlannerV21ReliabilityTests(unittest.TestCase):
    def test_build_transfer_graph_prioritizes_cross_modal_and_handles_empty(self) -> None:
        empty = build_transfer_graph([], city_id="in-tn-coimbatore")
        self.assertEqual(empty["schema_version"], "arugil-transfer-graph/v1")
        self.assertEqual(empty["city_id"], "in-tn-coimbatore")
        self.assertEqual(empty["stops_count"], 0)
        self.assertEqual(empty["edges_count"], 0)

        stops = [
            {"id": "MTC-1", "lat": 13.0827, "lon": 80.2707, "operator": "MTC"},
            {"id": "MTC-2", "lat": 13.0830, "lon": 80.2709, "operator": "MTC"},
            {"id": "CMRL-1", "lat": 13.0833, "lon": 80.2712, "operator": "CMRL_P1"},
            {"id": "FAR-1", "lat": 12.9000, "lon": 80.2200, "operator": "MTC"},
        ]
        graph = build_transfer_graph(stops, max_transfer_m=400, max_neighbors_per_stop=1, city_id="in-tn-chennai")
        self.assertEqual(graph["stops_count"], 4)
        self.assertNotIn("3", graph["adj"])
        # Even though MTC-2 is closer (~39 m) to MTC-1 than CMRL-1 (~86 m), cross-modal CMRL-1 is prioritized
        self.assertEqual(graph["adj"]["0"][0][0], 2)
        self.assertGreaterEqual(graph["cross_modal_edges_count"], 1)

    def test_public_build_emits_and_precaches_transfer_graph(self) -> None:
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

            tg_path = dist_dir / "data-public" / "transfer_graph.json"
            self.assertTrue(tg_path.is_file(), "Missing emitted transfer_graph.json")
            tg = json.loads(tg_path.read_text(encoding="utf-8"))
            self.assertEqual(tg["schema_version"], "arugil-transfer-graph/v1")
            self.assertEqual(tg["city_id"], "in-tn-chennai")

            sw_js = (dist_dir / "sw.js").read_text(encoding="utf-8")
            self.assertIn("./data-public/transfer_graph.json", sw_js)

    def test_trip_planner_reliability_warnings_and_transfer_graph_in_node(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed in PATH")

        script = f"""
import assert from "node:assert/strict";
import {{ planMultiModalTrip }} from "file://{ROOT}/ui/commute/trip_planner.js";

const catalog = {{
  stops: [
    {{ id: "S1", name: "Central Metro", lat: 13.0827, lon: 80.2707, operator: "CMRL_P1" }},
    {{ id: "S2", name: "Guindy Metro", lat: 13.0067, lon: 80.2206, operator: "CMRL_P1" }},
    {{ id: "S3", name: "Guindy Bus Stand", lat: 13.0072, lon: 80.2215, operator: "MTC" }},
    {{ id: "S4", name: "Adyar Depot", lat: 13.0012, lon: 80.2565, operator: "MTC" }},
  ],
  routes: [
    {{
      id: "CMRL-C1",
      short_name: "Blue",
      name: "Central - Guindy Metro",
      operator: "CMRL_P1",
      corridor: "Blue Line (C1)",
      scheduled_trips: 140,
      ordered_stops: ["S1", "S2"],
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

const transferGraph = {{
  schema_version: "arugil-transfer-graph/v1",
  max_transfer_m: 400,
  stops_count: 4,
  adj: {{
    "1": [[2, 112]],
    "2": [[1, 112]],
  }},
}};

const peakNow = Date.UTC(2026, 11, 9, 4, 0, 0); // 09:30 IST

// Baseline without live disruptions
const baseRes = planMultiModalTrip({{
  fromLat: 13.0828,
  fromLon: 80.2708,
  toLat: 13.0012,
  toLon: 80.2565,
  catalog,
  transferGraph,
  nowMs: peakNow,
}});
assert.ok(baseRes.itineraries.length >= 1);
const baseItin = baseRes.itineraries[0];
assert.equal(baseItin.transfers, 1);
assert.equal(baseItin.disclosures.longWalkStart, false);

// With bottleneck + police alert + bunching + rider signal + >800m start walk
const warnRes = planMultiModalTrip({{
  fromLat: 13.0750, // ~860 m from S1 (>800 m longWalkStart)
  fromLon: 80.2708,
  toLat: 13.0012,
  toLon: 80.2565,
  catalog,
  transferGraph,
  maxWalkM: 1200,
  liveBuses: [
    {{ vehId: "B1", routeId: "47A", hasRoute: true, lat: 13.0072, lon: 80.2215 }},
    {{ vehId: "B2", routeId: "47A", hasRoute: true, lat: 13.0075, lon: 80.2218 }},
  ],
  bottlenecks: [
    {{ from_stop: "Guindy", to_stop: "Little Mount", speed_kmph_now: 6.2, speed_now: 6.2, lat: 13.0072, lon: 80.2215 }},
  ],
  alerts: [
    {{ place: "Guindy Estate", text: "Signal work", lat: 13.0070, lon: 80.2216 }},
  ],
  liveSignals: [
    {{ targetId: "MTC-47A", signalType: "crowded", count: 3, ageMin: 4, provenance: "RIDER_REPORTED" }},
  ],
  nowMs: peakNow,
}});
assert.ok(warnRes.itineraries.length >= 1);
const warnItin = warnRes.itineraries[0];
assert.equal(warnItin.disclosures.longWalkStart, true);
const mtcLeg = warnItin.legs[1];
assert.ok(mtcLeg.congestionDelayMin > 0);
assert.ok(mtcLeg.rideMin > baseItin.legs[1].rideMin);
assert.ok(mtcLeg.warnings.some((w) => w.type === "bottleneck"));
assert.ok(mtcLeg.warnings.some((w) => w.type === "police_alert"));
assert.ok(mtcLeg.warnings.some((w) => w.type === "bunching"));
const rSig = mtcLeg.warnings.find((w) => w.type === "rider_signal");
assert.ok(rSig && rSig.provenance === "RIDER_REPORTED" && rSig.count === 3);

// Off-hours Metro disclosure (02:00 IST)
const nightNow = Date.UTC(2026, 11, 9, 20, 30, 0); // 02:00 IST next day
const nightRes = planMultiModalTrip({{
  fromLat: 13.0828,
  fromLon: 80.2708,
  toLat: 13.0067,
  toLon: 80.2206,
  catalog,
  nowMs: nightNow,
}});
assert.ok(nightRes.itineraries.length >= 1);
assert.equal(nightRes.itineraries[0].disclosures.hasMetroClosed, true);
assert.ok(nightRes.itineraries[0].legs[0].warnings.some((w) => w.type === "metro_closed"));

console.log("NODE_V21_RELIABILITY_OK");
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
            f"Node V2.1 reliability test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        self.assertIn("NODE_V21_RELIABILITY_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
