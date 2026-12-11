"""Unit & integration tests for Arugil V2.0 Milestone 3 (/api/signals, Rider Signals, Civic Rollup)."""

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


class CommuteMilestone3Tests(unittest.TestCase):
    def test_api_routes_boundary_and_public_build_signals_modules(self) -> None:
        check_api_routes(ROOT / "api")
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
                "assets/modules/signals/signals_client.js",
                "assets/modules/signals/civic_rollup.js",
            ):
                self.assertTrue((dist_dir / rel).is_file(), f"Missing M3 module {rel}")

            commute_view = (dist_dir / "assets" / "modules" / "commute" / "commute_view.js").read_text(encoding="utf-8")
            self.assertIn("../signals/signals_client.js?v=", commute_view)
            self.assertIn("../signals/civic_rollup.js?v=", commute_view)

            sw_js = (dist_dir / "sw.js").read_text(encoding="utf-8")
            self.assertIn("./assets/modules/signals/signals_client.js?v=", sw_js)
            self.assertIn("./assets/modules/signals/civic_rollup.js?v=", sw_js)

    def test_m3_signals_api_client_and_civic_rollup_in_node(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed in PATH")

        script = f"""
import assert from "node:assert/strict";
import {{ createMemorySignalStore, processSignalSubmission }} from "file://{ROOT}/api/signals.js";
import {{
  formatConsensusText,
  fetchLiveSignals,
  submitRiderSignal,
}} from "file://{ROOT}/ui/signals/signals_client.js";
import {{
  buildWardRiderSummary,
  renderWardRiderBadgeHtml,
  formatRiderMemoAddendum,
}} from "file://{ROOT}/ui/signals/civic_rollup.js";

const store = createMemorySignalStore();
const t0 = Date.UTC(2026, 6, 1, 8, 0, 0);

// 1. Validation rejects invalid signalType and missing targetId
const badType = await processSignalSubmission({{ signalType: "fake", targetId: "MTC-21G" }}, store, t0);
assert.equal(badType.status, 400);
const badTarget = await processSignalSubmission({{ signalType: "ghost_bus", targetId: "" }}, store, t0);
assert.equal(badTarget.status, 400);

// 2. Nearby submission passes with verified_nearby
const ok1 = await processSignalSubmission({{
  signalType: "ghost_bus",
  targetId: "MTC-21G",
  routeId: "21G",
  wardNo: 119,
  deviceToken: "device-A",
  targetLat: 13.0418,
  targetLon: 80.2341,
  userLat: 13.0420,
  userLon: 80.2342,
}}, store, t0);
assert.equal(ok1.status, 201);
assert.equal(ok1.payload.proximity, "verified_nearby");
assert.equal(ok1.payload.provenance, "RIDER_REPORTED");

// 3. Same device duplicate within 10 min is rate-limited (429)
const dup = await processSignalSubmission({{
  signalType: "ghost_bus",
  targetId: "MTC-21G",
  routeId: "21G",
  wardNo: 119,
  deviceToken: "device-A",
}}, store, t0 + 60_000);
assert.equal(dup.status, 429);
assert.equal(dup.payload.rate_limited, true);

// 4. Second device (remote) increments consensus to 2 riders
const ok2 = await processSignalSubmission({{
  signalType: "ghost_bus",
  targetId: "MTC-21G",
  routeId: "21G",
  wardNo: 119,
  deviceToken: "device-B",
  targetLat: 13.0418,
  targetLon: 80.2341,
  userLat: 13.1200,
  userLon: 80.2900,
}}, store, t0 + 120_000);
assert.equal(ok2.status, 201);
assert.equal(ok2.payload.proximity, "remote");
assert.equal(ok2.payload.signals[0].count, 2);
assert.equal(ok2.payload.signals[0].nearbyCount, 1);

// 5. After 31 min (> 30m TTL), live signal expires but 30-day civic rollup retains it
const liveAfterTtl = await store.getLiveSignals(["MTC-21G"], t0 + 35 * 60_000);
assert.equal(liveAfterTtl.length, 0);

const rollup = await store.getCivicRollup(30, t0 + 35 * 60_000);
assert.equal(rollup.provenance, "RIDER_REPORTED");
assert.equal(rollup.total_reports, 2);
assert.equal(rollup.by_ward["119"].total, 2);
assert.equal(rollup.by_route["21G"].by_type.ghost_bus, 2);

// 6. Client formatting (EN + TA) and offline graceful degradation
assert.ok(formatConsensusText({{ signalType: "ghost_bus", count: 2, ageMin: 4 }}, "en").includes("2 riders · 4m ago"));
assert.ok(formatConsensusText({{ signalType: "ghost_bus", count: 2, ageMin: 4 }}, "ta").includes("2 பயணிகள் · 4 நி முன்பு"));

const offlineFetch = async () => ({{ ok: false, status: 404, json: async () => null }});
const liveOff = await fetchLiveSignals(["MTC-21G"], offlineFetch);
assert.equal(liveOff.offline, true);
const postOff = await submitRiderSignal({{ signalType: "ghost_bus", targetId: "MTC-21G" }}, offlineFetch);
assert.equal(postOff.ok, false);
assert.equal(postOff.offline, true);

// 7. Civic Rollup UI badge & MTC/CUMTA memo addendum
const wardSummary = buildWardRiderSummary(rollup, 119);
assert.equal(wardSummary.hasData, true);
assert.equal(wardSummary.totalReports, 2);
const badgeHtml = renderWardRiderBadgeHtml(wardSummary, "en");
assert.ok(badgeHtml.includes("RIDER-REPORTED"));
assert.ok(badgeHtml.includes("strictly separated from official GTFS"));
const memoAdd = formatRiderMemoAddendum(wardSummary);
assert.ok(memoAdd.includes("Rider-Reported Field Signals"));
assert.ok(memoAdd.includes("21G"));

console.log("NODE_M3_OK");
"""
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Node M3 test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        self.assertIn("NODE_M3_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
