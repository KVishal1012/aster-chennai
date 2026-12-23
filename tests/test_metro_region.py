"""Tests for Chennai Metro Region expansion beyond the 200 GCC wards."""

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
    LOCALITIES_PATH,
    PRESETS_PATH,
    SOURCES_PATH,
    _write_synthetic_gtfs,
    _write_synthetic_wards,
)

ROOT = Path(__file__).resolve().parents[1]
METRO_BODIES_PATH = ROOT / "data" / "public_archive" / "chennai_metro_local_bodies.json"
OUTER_GRID_PATH = ROOT / "data" / "public_archive" / "chennai_outer_cma_grid.json"


class MetroRegionTests(unittest.TestCase):
    def test_metro_local_bodies_archive_and_grid_contract(self) -> None:
        self.assertTrue(METRO_BODIES_PATH.is_file(), f"Missing {METRO_BODIES_PATH}")
        self.assertTrue(OUTER_GRID_PATH.is_file(), f"Missing {OUTER_GRID_PATH}")
        self.assertLess(OUTER_GRID_PATH.stat().st_size, 1_500_000)

        bodies_doc = json.loads(METRO_BODIES_PATH.read_text(encoding="utf-8"))
        self.assertEqual(bodies_doc["schema_version"], "aster-public-metro-bodies/v1")
        self.assertEqual(bodies_doc["city_id"], "in-tn-chennai")
        self.assertEqual(bodies_doc["source_key"], "osm_chennai_metro_boundaries")

        bodies = bodies_doc.get("bodies") or []
        self.assertEqual(len(bodies), 12)
        rings = {b["ring"] for b in bodies}
        self.assertEqual(rings, {"outer_cma", "extended_metro"})
        self.assertEqual(sum(1 for b in bodies if b["ring"] == "outer_cma"), 6)
        self.assertEqual(sum(1 for b in bodies if b["ring"] == "extended_metro"), 6)
        self.assertIn("vandalur", {b["id"] for b in bodies})

        for b in bodies:
            self.assertGreater(b["area_km2"], 10.0)
            self.assertGreater(b["population_modelled"], 50_000.0)
            pm800 = b["metrics"]["all_including_expired"]["weekday_pm"]["800"]
            self.assertGreater(pm800["any_service_area_pct"], 0.0)
            self.assertTrue(b["localities"])
            self.assertTrue(b["key_stops"])
            self.assertIn(b["geometry"]["type"], {"Polygon", "MultiPolygon"})

        reg = bodies_doc.get("regional_summary") or {}
        for k in ("outer_cma", "extended_metro", "outer_all"):
            self.assertIn(k, reg)
            self.assertGreater(reg[k]["total_population_modelled"], 1_000_000.0)

        grid_doc = json.loads(OUTER_GRID_PATH.read_text(encoding="utf-8"))
        self.assertEqual(grid_doc["schema_version"], "aster-public-outer-cma-grid/v1")
        self.assertEqual(
            grid_doc.get("window_order"),
            ["weekday_am", "weekday_pm", "saturday_midday", "late_evening"],
        )
        self.assertEqual(grid_doc.get("radius_order"), ["400", "800", "1600"])
        cells = grid_doc.get("cells") or []
        self.assertGreater(len(cells), 2000)
        self.assertTrue(any(c.get("r") == "outer_cma" for c in cells))
        self.assertTrue(any(c.get("r") == "extended_metro" for c in cells))
        sample_m = cells[0]["m"]
        self.assertIsInstance(sample_m, list)
        self.assertEqual(len(sample_m), 12)

    def test_public_build_emits_metro_local_bodies_when_receipts_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_gtfs = tmp_path / "gtfs.zip"
            _write_synthetic_gtfs(raw_gtfs)
            raw_bounds = tmp_path / "bounds"
            _write_synthetic_wards(raw_bounds)

            qual_dir = tmp_path / "qualified"
            gtfs_rcpt = qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            wards_rcpt = qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)

            real_bodies = json.loads(METRO_BODIES_PATH.read_text(encoding="utf-8"))
            synth_bodies = {
                **real_bodies,
                "bound_receipts": {
                    "gtfs_sha256": gtfs_rcpt["receipt"]["sha256"],
                    "wards_sha256": wards_rcpt["receipt"]["sha256"],
                    "osm_metro_sha256": real_bodies["bound_receipts"]["osm_metro_sha256"],
                },
            }
            metro_path = tmp_path / "metro_local_bodies.json"
            metro_path.write_text(json.dumps(synth_bodies), encoding="utf-8")

            dist_dir = tmp_path / "dist-public"
            summary = build_public_dist(
                qualified_dir=qual_dir,
                dist_dir=dist_dir,
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                sources_path=SOURCES_PATH,
                localities_path=LOCALITIES_PATH,
                metro_local_bodies_path=metro_path,
            )
            check_public_build(dist_dir)
            self.assertIn("osm_chennai_metro_boundaries", summary["qualified_sources"])
            self.assertGreaterEqual(summary["presets_count"], 9)
            self.assertGreaterEqual(summary["localities_count"], 55)

            emitted = dist_dir / "data-public" / "metro_local_bodies.json"
            self.assertTrue(emitted.is_file())

            receipts = json.loads((dist_dir / "data-public" / "receipts.json").read_text(encoding="utf-8"))
            self.assertIn(
                "osm_chennai_metro_boundaries",
                [r["source_key"] for r in receipts["receipts"]],
            )

            sw_js = (dist_dir / "sw.js").read_text(encoding="utf-8")
            self.assertIn("./data-public/metro_local_bodies.json", sw_js)

    def test_outer_locality_search_and_multimodal_trip_in_node(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node is not installed in PATH")

        catalog_path = ROOT / "dist-public" / "data-public" / "transit_catalog.json"
        if not catalog_path.is_file():
            self.skipTest("dist-public/data-public/transit_catalog.json not built yet")

        script = f"""
import assert from "node:assert/strict";
import fs from "node:fs";
import {{ searchPlacesAndStops }} from "file://{ROOT}/ui/core/search_index.js";
import {{ planMultiModalTrip, POPULAR_CHENNAI_TRIPS }} from "file://{ROOT}/ui/commute/trip_planner.js";

const locDoc = JSON.parse(fs.readFileSync("{LOCALITIES_PATH}", "utf-8"));
const rawCat = JSON.parse(fs.readFileSync("{catalog_path}", "utf-8"));
const stopIds = [];
const stops = rawCat.stops.map((row) => {{
  stopIds.push(String(row[0]));
  return {{ id: String(row[0]), name: row[1] || "", lat: Number(row[2]), lon: Number(row[3]), operator: row[4] || "" }};
}});
const routes = rawCat.routes.map((r) => ({{
  id: r.id,
  short_name: r.short_name || "",
  name: r.name || "",
  operator: r.operator || "",
  corridor: r.corridor ?? null,
  ordered_stops: (r.o || []).map((idx) => stopIds[idx]).filter(Boolean),
  scheduled_trips: r.scheduled_trips || 0,
}}));
const catalog = {{ stops, routes }};

// 1. Search outer EN + Tamil localities
for (const q of ["Tambaram", "தாம்பரம்", "Kilambakkam", "Siruseri"]) {{
  const res = searchPlacesAndStops({{ query: q, catalog, localities: locDoc.localities, limit: 8 }});
  assert.ok(res.length > 0, `Expected search match for ${{q}}`);
}}

// 2. Plan outer-corridor A->B trips across Tambaram -> Central & Kilambakkam -> Guindy
for (const id of ["tambaram-central", "kilambakkam-guindy"]) {{
  const preset = POPULAR_CHENNAI_TRIPS.find((p) => p.id === id);
  assert.ok(preset, `Missing trip preset ${{id}}`);
  const plan = planMultiModalTrip({{
    fromLat: preset.from.lat,
    fromLon: preset.from.lon,
    toLat: preset.to.lat,
    toLon: preset.to.lon,
    catalog,
  }});
  assert.ok(plan.itineraries.length > 0, `Expected itinerary for ${{id}}`);
}}
"""
        res = subprocess.run(
            [node_bin, "--input-type=module", "-e", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, res.stderr or res.stdout)
