"""Contract and boundary tests for ASTER Chennai."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from core.boundary_check import check_public_build
from core.contracts import (
    load_city_config,
    sha256_file,
    validate_source_scoped_record,
)

ROOT = Path(__file__).resolve().parents[1]
CHENNAI_DIR = ROOT / "cities" / "chennai"


class ChennaiCityPackTests(unittest.TestCase):
    def test_city_config_contract(self) -> None:
        cfg = load_city_config(CHENNAI_DIR / "city.config.json")
        self.assertEqual(cfg.city_id, "in-tn-chennai")
        self.assertEqual(cfg.crs.display_epsg, "EPSG:4326")
        self.assertEqual(cfg.crs.metric_epsg, "EPSG:32644")
        self.assertEqual(cfg.radii_metres, (400, 800, 1600))

        operator_lifecycles = {
            op["operator_id"]: op["lifecycle"] for op in cfg.transit_operators
        }
        self.assertEqual(operator_lifecycles["MTC"], "operating")
        self.assertEqual(operator_lifecycles["CMRL_P1"], "operating")
        self.assertEqual(operator_lifecycles["CMRL_P2"], "planned_under_construction")

    def test_sources_start_unverified_with_explicit_gates(self) -> None:
        sources_doc = json.loads(
            (CHENNAI_DIR / "sources.json").read_text(encoding="utf-8")
        )
        self.assertEqual(sources_doc["city_id"], "in-tn-chennai")
        keys = {src["source_key"] for src in sources_doc["sources"]}
        self.assertIn("chennai_unified_gtfs", keys)
        self.assertIn("gcc_wards_200", keys)
        self.assertIn("worldpop_india_100m", keys)
        for src in sources_doc["sources"]:
            if src["status"] == "qualified":
                self.assertTrue(src.get("verified_sha256"), f"Qualified source {src['source_key']} missing verified_sha256")
                self.assertEqual(src["open_gates"], [], f"Qualified source {src['source_key']} still has open_gates")
            else:
                self.assertTrue(src["open_gates"], f"Missing open_gates on {src['source_key']}")

    def test_presets_have_valid_coordinates(self) -> None:
        presets_doc = json.loads(
            (CHENNAI_DIR / "presets.json").read_text(encoding="utf-8")
        )
        self.assertGreaterEqual(len(presets_doc["presets"]), 3)
        for preset in presets_doc["presets"]:
            lon, lat = preset["center_wgs84"]
            self.assertTrue(79.9 <= lon <= 80.4, f"Unexpected lon in {preset['preset_id']}")
            self.assertTrue(12.7 <= lat <= 13.4, f"Unexpected lat in {preset['preset_id']}")

    def test_source_scoped_record_validation(self) -> None:
        valid = {
            "jurisdiction_id": "in-tn-gcc",
            "source_key": "chennai_unified_gtfs",
            "source_record_id": "MTC-1001",
            "record_kind": "transit_stop",
            "source_scope": "CUMTA static GTFS",
            "original_status": "operating",
            "geometry_provenance": "EPSG:4326 -> EPSG:32644",
        }
        validate_source_scoped_record(valid)

        invalid = dict(valid)
        del invalid["jurisdiction_id"]
        with self.assertRaises(ValueError):
            validate_source_scoped_record(invalid)

    def test_sha256_file_and_boundary_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sample = tmp_path / "sample.txt"
            sample.write_text("aster-chennai", encoding="utf-8")
            self.assertEqual(len(sha256_file(sample)), 64)

            # Valid minimal dist-public passes
            dist = tmp_path / "dist-public"
            (dist / ".vite").mkdir(parents=True)
            (dist / "assets").mkdir()
            (dist / ".vite" / "manifest.json").write_text(
                json.dumps({"index.html": {"src": "public/index.html"}}),
                encoding="utf-8",
            )
            (dist / "index.html").write_text("<html></html>", encoding="utf-8")
            (dist / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")
            check_public_build(dist)

            # Leaking a Lab marker fails closed
            (dist / "assets" / "app.js").write_text(
                "const key = 'ASTER_LAB_PRIVATE';", encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                check_public_build(dist)


if __name__ == "__main__":
    unittest.main()
