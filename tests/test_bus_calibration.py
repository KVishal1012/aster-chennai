"""Tests for road-centerline live MTC bus calibration & polyline animation."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
CAL_JS = ROOT / "ui" / "bus_calibration.js"


def _run_node_check(script_body: str) -> dict:
    node_bin = shutil.which("node")
    if not node_bin:
        raise unittest.SkipTest("node binary is required for bus_calibration.js tests")
    res = subprocess.run(
        [node_bin, "-e", script_body],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(res.stdout.strip())


class BusCalibrationTests(unittest.TestCase):
    def test_orthogonal_snapping_heading_and_corner_animation_precision(self) -> None:
        script = f"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const sb = {{}}; sb.globalThis = sb;
vm.runInNewContext(fs.readFileSync({json.dumps(str(CAL_JS))}, 'utf8'), sb);
const mod = sb.AsterBusCalibrator;
const cal = mod.createCalibrator();

// Build a synthetic divided road + 90-degree L-junction corner in Chennai (near Central)
const fc = {{
  type: 'FeatureCollection',
  features: [
    {{
      type: 'Feature',
      properties: {{ id: 'seg_northbound', from_stop: 'Park Town', to_stop: 'Central' }},
      geometry: {{
        type: 'LineString',
        coordinates: [
          [80.27500, 13.08000],
          [80.27500, 13.08200],
          [80.27700, 13.08200]
        ]
      }}
    }},
    {{
      type: 'Feature',
      properties: {{ id: 'seg_southbound', from_stop: 'Central Opp', to_stop: 'Park Opp' }},
      geometry: {{
        type: 'LineString',
        coordinates: [
          [80.27512, 13.08200],
          [80.27512, 13.08000]
        ]
      }}
    }}
  ]
}};
const added = cal.ingestGeoJson(fc);
assert.strictEqual(added, 2);

// 1. Orthogonal snap with 6m lateral drift near 80.27500
const snap1 = cal.calibrateVehicle({{ lat: 13.08080, lon: 80.27506, bearing: 2, routeId: '21G' }});
assert.strictEqual(snap1.calibrated, true);
assert(snap1.roadDiscrepancyM < 1e-6, 'roadDiscrepancyM too high: ' + snap1.roadDiscrepancyM);
assert(snap1.roadDiscrepancyDeg < 1e-9, 'roadDiscrepancyDeg too high: ' + snap1.roadDiscrepancyDeg);
// Should prefer northbound carriageway (lon 80.27500) over southbound (80.27512) due to heading=2 deg
assert(Math.abs(snap1.lon - 80.27500) < 1e-6, 'expected northbound snap: ' + snap1.lon);
assert.strictEqual(snap1.bearing, 0);

// Heading south should prefer southbound carriageway even at midpoint lon=80.27506
const snapSouth = cal.calibrateVehicle({{ lat: 13.08080, lon: 80.27506, bearing: 180, routeId: '21G' }});
assert.strictEqual(snapSouth.calibrated, true);
assert(Math.abs(snapSouth.lon - 80.27512) < 1e-6, 'expected southbound snap: ' + snapSouth.lon);
assert.strictEqual(snapSouth.bearing, 180);

// 2. 90-degree corner animation must follow polyline vertices, NOT cut the corner diagonal!
const snap2 = cal.calibrateVehicle({{ lat: 13.08198, lon: 80.27640, bearing: 90, routeId: '21G' }});
assert.strictEqual(snap2.calibrated, true);
const path = cal.buildRoadPath(snap1, snap2);
assert(path && path.length >= 3, 'expected multi-vertex corner path');

let maxAnimErrM = 0;
let cornerVertexVisited = false;
for (let i = 0; i <= 100; i++) {{
  const u = i / 100;
  const pt = cal.samplePath(path, u);
  const reSnap = cal.calibrateVehicle({{ lat: pt.lat, lon: pt.lon, bearing: pt.bearing, routeId: '21G' }});
  assert.strictEqual(reSnap.calibrated, true);
  if (reSnap.rawOffsetM > maxAnimErrM) maxAnimErrM = reSnap.rawOffsetM;
  if (Math.abs(pt.lon - 80.27500) < 0.00025 && Math.abs(pt.lat - 13.08200) < 0.00025) {{
    cornerVertexVisited = true;
  }}
}}
assert(maxAnimErrM < 1e-6, 'corner animation strayed from road by ' + maxAnimErrM + 'm');
assert(cornerVertexVisited, 'animation cut across corner instead of passing corner vertex');

// 3. Reject off-road/waterway/building points & Koyambedu water outlier
const waterSnap = cal.calibrateVehicle({{ lat: 13.06468, lon: 80.20489, bearing: 180, routeId: '' }});
assert.strictEqual(waterSnap.calibrated, false);
assert.strictEqual(waterSnap.reason, 'off_road');

const buildingOnRoute = cal.calibrateVehicle({{ lat: 13.08100, lon: 80.27550, bearing: 10, routeId: '21G' }}); // ~54m off
assert.strictEqual(buildingOnRoute.calibrated, false);
assert.strictEqual(buildingOnRoute.reason, 'off_road');

const unassignedDepot = cal.calibrateVehicle({{ lat: 13.08100, lon: 80.27480, bearing: 0, routeId: '' }}); // ~22m off (>18m gate)
assert.strictEqual(unassignedDepot.calibrated, false);
assert.strictEqual(unassignedDepot.reason, 'off_road');

// 4. Disconnected jump (> 1200m) must return null path (snap, no straight-line chord)
cal.ingestGeoJson({{
  type: 'FeatureCollection',
  features: [{{
    type: 'Feature',
    properties: {{ id: 'seg_far', from_stop: 'FarA', to_stop: 'FarB' }},
    geometry: {{ type: 'LineString', coordinates: [[80.29500, 13.08200], [80.29700, 13.08200]] }}
  }}]
}});
const snapFar = cal.calibrateVehicle({{ lat: 13.08200, lon: 80.29600, bearing: 90, routeId: '21G' }});
assert.strictEqual(snapFar.calibrated, true);
assert.strictEqual(cal.buildRoadPath(snap1, snapFar), null);

console.log(JSON.stringify({{ ok: true, maxAnimErrM, snap1ErrDeg: snap1.roadDiscrepancyDeg }}));
"""
        out = _run_node_check(script)
        self.assertTrue(out["ok"])
        self.assertLess(out["maxAnimErrM"], 1e-3)
        self.assertLess(out["snap1ErrDeg"], 1e-3)

    def test_real_chennai_mtc_feed_calibration_when_cached(self) -> None:
        roads_path = Path("/tmp/reclaim_chennai_roads_h9.json")
        vp_path = Path("/tmp/reclaim_mtc_vp.json")
        if not roads_path.is_file() or not vp_path.is_file():
            self.skipTest("Cached Reclaim road/VP snapshots not present in /tmp")

        script = f"""
const fs = require('fs');
const assert = require('assert');
const vm = require('vm');
const sb = {{}}; sb.globalThis = sb;
vm.runInNewContext(fs.readFileSync({json.dumps(str(CAL_JS))}, 'utf8'), sb);
const mod = sb.AsterBusCalibrator;
const cal = mod.createCalibrator();
const roads = JSON.parse(fs.readFileSync({json.dumps(str(roads_path))}, 'utf8'));
const vp = JSON.parse(fs.readFileSync({json.dumps(str(vp_path))}, 'utf8'));
cal.ingestGeoJson(roads);

let calibratedCount = 0;
let filteredOffRoad = 0;
let maxRoadDiscrepancyM = 0;
let maxRoadDiscrepancyDeg = 0;
let koyambeduWaterCount = 0;

for (const e of vp.entity || []) {{
  const v = e && e.vehicle;
  const pos = v && v.position;
  if (!pos) continue;
  const routeId = String((v.trip && (v.trip.routeId || v.trip.route_id)) || '');
  const res = cal.calibrateVehicle({{
    lat: pos.latitude,
    lon: pos.longitude,
    bearing: pos.bearing,
    routeId,
  }});
  if (res.calibrated) {{
    calibratedCount++;
    if (res.roadDiscrepancyM > maxRoadDiscrepancyM) maxRoadDiscrepancyM = res.roadDiscrepancyM;
    if (res.roadDiscrepancyDeg > maxRoadDiscrepancyDeg) maxRoadDiscrepancyDeg = res.roadDiscrepancyDeg;
    if (res.lat >= 13.063 && res.lat <= 13.067 && res.lon >= 80.203 && res.lon <= 80.208) {{
      koyambeduWaterCount++;
    }}
  }} else {{
    filteredOffRoad++;
  }}
}}

assert(calibratedCount > 450, 'expected >450 calibrated buses, got ' + calibratedCount);
assert(filteredOffRoad > 30, 'expected >30 off-road/depot buses filtered, got ' + filteredOffRoad);
assert(maxRoadDiscrepancyM <= 1e-3, 'maxRoadDiscrepancyM exceeded 1e-3: ' + maxRoadDiscrepancyM);
assert(maxRoadDiscrepancyDeg <= 1e-3, 'maxRoadDiscrepancyDeg exceeded 1e-3: ' + maxRoadDiscrepancyDeg);
assert.strictEqual(koyambeduWaterCount, 0, 'buses still inside Koyambedu water body');

console.log(JSON.stringify({{
  ok: true,
  calibratedCount,
  filteredOffRoad,
  maxRoadDiscrepancyM,
  maxRoadDiscrepancyDeg,
  koyambeduWaterCount,
}}));
"""
        out = _run_node_check(script)
        self.assertTrue(out["ok"])
        self.assertLessEqual(out["maxRoadDiscrepancyM"], 1e-3)
        self.assertLessEqual(out["maxRoadDiscrepancyDeg"], 1e-3)
        self.assertEqual(out["koyambeduWaterCount"], 0)

    def test_route_corridor_bunching_and_stop_arrivals(self) -> None:
        script = f"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const sb = {{}}; sb.globalThis = sb;
vm.runInNewContext(fs.readFileSync({json.dumps(str(CAL_JS))}, 'utf8'), sb);
const cal = sb.AsterBusCalibrator.createCalibrator();

cal.ingestGeoJson({{
  type: 'FeatureCollection',
  features: [{{
    type: 'Feature',
    properties: {{ id: 'anna_salai', from_stop: 'Saidapet', to_stop: 'Mount Rd' }},
    geometry: {{
      type: 'LineString',
      coordinates: [
        [80.22000, 13.02000],
        [80.22000, 13.03000],
        [80.23000, 13.03000]
      ]
    }}
  }}]
}});

const stops = [
  {{ id: 'S1', name: 'Stop 1', lat: 13.02050, lon: 80.22002 }},
  {{ id: 'S2', name: 'Stop 2 (Corner)', lat: 13.02998, lon: 80.22003 }},
  {{ id: 'S3', name: 'Stop 3', lat: 13.03002, lon: 80.22800 }}
];
const corridor = cal.buildRouteCorridor(stops);
assert(corridor && corridor.coords.length >= 4, 'expected road-following corridor coordinates');
assert(corridor.totalLenM > 1500, 'expected > 1.5km corridor, got ' + corridor.totalLenM);
assert.strictEqual(corridor.stops.length, 3);

// Two bunched buses (~220m apart) + one distant spaced bus
const bunch = cal.analyzeRouteBunching(corridor, [
  {{ vehId: 'B1', routeId: '21G', lat: 13.02200, lon: 80.22000 }},
  {{ vehId: 'B2', routeId: '21G', lat: 13.02400, lon: 80.22000 }},
  {{ vehId: 'B3', routeId: '21G', lat: 13.03000, lon: 80.22700 }}
], 400);
assert.strictEqual(bunch.busCount, 3);
assert.strictEqual(bunch.bunchedPairs.length, 1);
assert(bunch.minGapM < 250 && bunch.minGapM > 180, 'unexpected minGapM: ' + bunch.minGapM);
assert(bunch.statusText.includes('bunched pair'), bunch.statusText);

const arrivals = cal.estimateStopArrivals(corridor.stops[2], corridor, corridor.stops[2].chainageM, [
  {{ vehId: 'B1', routeId: '21G', lat: 13.02200, lon: 80.22000 }},
  {{ vehId: 'B3', routeId: '21G', lat: 13.03000, lon: 80.22700, etaIst: '09:15' }}
]);
assert.strictEqual(arrivals.length, 2);
assert.strictEqual(arrivals[0].vehId, 'B3');
assert.strictEqual(arrivals[0].etaIst, '09:15');
assert(arrivals[0].distM < arrivals[1].distM);

console.log(JSON.stringify({{ ok: true, lenM: Math.round(corridor.totalLenM), minGapM: bunch.minGapM }}));
"""
        out = _run_node_check(script)
        self.assertTrue(out["ok"])
        self.assertGreater(out["lenM"], 1500)


if __name__ == "__main__":
    unittest.main()
