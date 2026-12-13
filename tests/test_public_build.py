"""Unit tests for the zero-backend ASTER Public static build and boundary gate."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from cities.chennai.adapters.acquire_cmrl_official import qualify_cmrl_official
from cities.chennai.adapters.acquire_gtfs import qualify_gtfs
from cities.chennai.adapters.acquire_wards import qualify_wards
from core.boundary_check import FORBIDDEN_LAB_MARKERS, check_public_build
from public.build_public import build_public_dist

ROOT = Path(__file__).resolve().parents[1]
CITY_CONFIG_PATH = ROOT / "cities" / "chennai" / "city.config.json"
PRESETS_PATH = ROOT / "cities" / "chennai" / "presets.json"
SOURCES_PATH = ROOT / "cities" / "chennai" / "sources.json"
LOCALITIES_PATH = ROOT / "cities" / "chennai" / "localities.json"
CMRL_HEADWAYS_PATH = ROOT / "cities" / "chennai" / "cmrl_official_headways.json"


def _write_synthetic_gtfs(zip_path: Path) -> None:
    files = {
        "agency.txt": (
            "agency_id,agency_name,agency_url,agency_timezone\n"
            "69,MTC,https://mtcbus.tn.gov.in,Asia/Kolkata\n"
            "SR,Southern Railway,https://sr.indianrailways.gov.in,Asia/Kolkata\n"
        ),
        "calendar.txt": (
            "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
            "MTC-Regular,1,1,1,1,1,1,1,20240501,20300501\n"
            "CMRL-WD,1,1,1,1,1,1,0,20210420,20211231\n"
        ),
        "calendar_dates.txt": "date,service_id,exception_type\n",
        "routes.txt": (
            "route_id,route_short_name,route_long_name,route_type,agency_id\n"
            "MTC-1,29A,Anna Square TO Perambur,3,69\n"
            "CMRL-1,Blue,Airport - Wimco Nagar,1,\n"
        ),
        "stops.txt": (
            "stop_id,stop_name,stop_lat,stop_lon\n"
            "MTC-100,Central Bus,13.0827,80.2707\n"
            "CMRL-100,Central Metro,13.0820,80.2750\n"
        ),
        "trips.txt": (
            "route_id,service_id,trip_id\n"
            "MTC-1,MTC-Regular,T1\n"
            "MTC-1,MTC-Regular,T2\n"
            "MTC-1,MTC-Regular,T3\n"
            "MTC-1,MTC-Regular,T4\n"
            "MTC-1,MTC-Regular,T5\n"
            "CMRL-1,CMRL-WD,T6\n"
        ),
        "stop_times.txt": (
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
            + "\n".join(
                f"T{i},07:{10 + i}:00,07:{10 + i}:00,MTC-100,1" for i in range(1, 6)
            )
            + "\nT6,08:00:00,08:00:00,CMRL-100,1\n"
        ),
    }
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)


def _write_synthetic_wards(raw_dir: Path) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    features = []
    for w in range(1, 201):
        row = (w - 1) // 20
        col = (w - 1) % 20
        x0 = 80.15 + col * 0.008
        y0 = 12.90 + row * 0.008
        poly = [[
            [x0, y0],
            [x0 + 0.007, y0],
            [x0 + 0.007, y0 + 0.007],
            [x0, y0 + 0.007],
            [x0, y0],
        ]]
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "Ward_No": w,
                    "Zone_No": f"Z{(w - 1) // 14 + 1}",
                    "Zone_Name": f"Zone {(w - 1) // 14 + 1}",
                },
                "geometry": {"type": "Polygon", "coordinates": poly},
            }
        )
    (raw_dir / "Wards.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": features}),
        encoding="utf-8",
    )


class PublicBuildTests(unittest.TestCase):
    def test_public_build_passes_boundary_gate_and_excludes_lab_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_gtfs = tmp_path / "gtfs.zip"
            _write_synthetic_gtfs(raw_gtfs)
            raw_bounds = tmp_path / "bounds"
            _write_synthetic_wards(raw_bounds)

            qual_dir = tmp_path / "qualified"
            qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)

            # Place Lab-only / unverified files in qualified_dir to prove they are ignored
            (qual_dir / "worldpop_chennai_100m.csv").write_text("x,y,pop\n", encoding="utf-8")
            (qual_dir / "worldpop_receipt.json").write_text(
                json.dumps({"source_key": "worldpop_india_100m"}), encoding="utf-8"
            )
            (qual_dir / "cmrl_phase2_planned.json").write_text(
                json.dumps({"source_key": "cmrl_phase2_planned"}), encoding="utf-8"
            )

            dist_dir = tmp_path / "dist-public"
            summary = build_public_dist(
                qualified_dir=qual_dir,
                dist_dir=dist_dir,
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                sources_path=SOURCES_PATH,
            )

            self.assertTrue(summary["boundary_check_passed"])
            self.assertEqual(summary["wards_count"], 200)
            check_public_build(dist_dir)

            required_files = [
                "index.html",
                ".nojekyll",
                ".vite/manifest.json",
                "assets/app.js",
                "data-public/wards_summary.json",
                "data-public/presets.json",
                "data-public/localities.json",
                "data-public/receipts.json",
                "release-validation.json",
            ]
            for rel in required_files:
                self.assertTrue((dist_dir / rel).is_file(), f"Missing {rel}")

            manifest = json.loads((dist_dir / ".vite" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["public/index.html"]["src"], "public/index.html")

            index_html = (dist_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn("சென்னை", index_html)
            self.assertIn("EPSG:4326", index_html)
            self.assertIn("Scheduled vs. Observed", index_html)

            app_js = (dist_dir / "assets" / "app.js").read_text(encoding="utf-8")

            # Assert 5-step semantic coverage color palette in both HTML legend and JS mapper
            palette = ("#e11d48", "#f97316", "#f59e0b", "#06b6d4", "#10b981")
            for hex_color in palette:
                self.assertIn(hex_color, index_html, f"Missing palette color {hex_color} in index.html")
                self.assertIn(hex_color, app_js, f"Missing palette color {hex_color} in assets/app.js")

            # Assert plain-English walk-radius and metric labels
            plain_labels = (
                "5-min walk (400 m)",
                "10-min walk (800 m)",
                "20-min walk (1,600 m)",
                "Any Transit",
                "Frequent (≥4/hr)",
                "Frequent Transit Coverage Gap",
            )
            for label in plain_labels:
                self.assertIn(label, index_html, f"Missing label '{label}' in index.html")
                self.assertIn(label, app_js, f"Missing label '{label}' in assets/app.js")

            # Assert Tamil / English search support stays wired
            self.assertIn("label_local", app_js)
            self.assertIn("localities_search", app_js)
            self.assertIn("loc-tag", app_js)

            presets_out = json.loads((dist_dir / "data-public" / "presets.json").read_text(encoding="utf-8"))
            self.assertTrue(any("label_local" in p for p in presets_out["presets"]))

            localities_out = json.loads((dist_dir / "data-public" / "localities.json").read_text(encoding="utf-8"))
            self.assertEqual(localities_out["schema_version"], "aster-localities/v1")
            self.assertEqual(localities_out["city_id"], "in-tn-chennai")
            self.assertGreaterEqual(len(localities_out["localities"]), 50)
            gcc_locs = [loc for loc in localities_out["localities"] if not loc.get("local_body_id")]
            outer_locs = [loc for loc in localities_out["localities"] if loc.get("local_body_id")]
            self.assertGreaterEqual(len(gcc_locs), 25)
            self.assertGreaterEqual(len(outer_locs), 25)
            self.assertTrue(all(loc.get("ward_no") is not None for loc in gcc_locs))
            self.assertTrue(all(loc.get("ward_no") is None for loc in outer_locs))

            receipts_out = json.loads((dist_dir / "data-public" / "receipts.json").read_text(encoding="utf-8"))
            self.assertEqual(
                [r["source_key"] for r in receipts_out["receipts"]],
                ["chennai_unified_gtfs", "gcc_wards_200"],
            )

            wards_summary = json.loads((dist_dir / "data-public" / "wards_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(len(wards_summary["wards"]), 200)
            self.assertEqual(wards_summary["display_epsg"], "EPSG:4326")
            all_ward_search = " ".join(w.get("localities_search", "") for w in wards_summary["wards"])
            for sample_term in ("Adyar", "அடையாறு", "T. Nagar", "தி. நகர்", "Velachery", "வேளச்சேரி", "Anna Nagar", "அண்ணா நகர்"):
                self.assertIn(sample_term, all_ward_search)

            forbidden_extra = (
                "worldpop_india_100m",
                "cmrl_phase2_planned",
                "lab/",
            )
            for file_path in dist_dir.rglob("*"):
                if not file_path.is_file():
                    continue
                text = file_path.read_text(encoding="utf-8", errors="ignore")
                for marker in (*FORBIDDEN_LAB_MARKERS, *forbidden_extra):
                    self.assertNotIn(marker, text, f"Forbidden marker {marker} found in {file_path}")

    def test_localities_gazetteer_contract(self) -> None:
        self.assertTrue(LOCALITIES_PATH.is_file(), f"Missing {LOCALITIES_PATH}")
        data = json.loads(LOCALITIES_PATH.read_text(encoding="utf-8"))
        self.assertEqual(data["schema_version"], "aster-localities/v1")
        self.assertEqual(data["city_id"], "in-tn-chennai")
        locs = data["localities"]
        self.assertGreaterEqual(len(locs), 25)
        required_names = {
            "Adyar",
            "T. Nagar",
            "Velachery",
            "Anna Nagar",
            "Mylapore",
            "Guindy",
            "Alandur",
            "Tondiarpet",
            "Royapuram",
            "Perambur",
            "Egmore",
            "Nungambakkam",
            "Kodambakkam",
            "Vadapalani",
            "Porur",
            "Ambattur",
            "Sholinganallur",
            "Thiruvottiyur",
            "Madhavaram",
            "Besant Nagar",
            "Saidapet",
            "Koyambedu",
            "Thiruvanmiyur",
            "Chepauk",
            "Triplicane",
        }
        names_present = {loc["name"] for loc in locs}
        self.assertTrue(required_names.issubset(names_present))
        for loc in locs:
            self.assertTrue(loc["locality_id"])
            self.assertTrue(loc["name"])
            self.assertTrue(loc["name_local"])
            self.assertIn(loc["kind"], {"neighbourhood", "transit_hub"})
            lon, lat = loc["center_wgs84"]
            self.assertTrue(79.65 <= float(lon) <= 80.36)
            self.assertTrue(12.60 <= float(lat) <= 13.56)

    def test_public_build_integrates_active_cmrl_official_supplement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_gtfs = tmp_path / "gtfs.zip"
            _write_synthetic_gtfs(raw_gtfs)
            raw_bounds = tmp_path / "bounds"
            _write_synthetic_wards(raw_bounds)

            qual_dir = tmp_path / "qualified"
            qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            qualify_cmrl_official(CMRL_HEADWAYS_PATH, qual_dir)

            dist_dir = tmp_path / "dist-public"
            summary = build_public_dist(
                qualified_dir=qual_dir,
                dist_dir=dist_dir,
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                sources_path=SOURCES_PATH,
                localities_path=LOCALITIES_PATH,
            )

            self.assertTrue(summary["boundary_check_passed"])
            self.assertIn("cmrl_official_headways", summary["qualified_sources"])
            check_public_build(dist_dir)

            receipts_out = json.loads((dist_dir / "data-public" / "receipts.json").read_text(encoding="utf-8"))
            self.assertEqual(
                [r["source_key"] for r in receipts_out["receipts"]],
                ["chennai_unified_gtfs", "gcc_wards_200", "cmrl_official_headways"],
            )

            wards_summary = json.loads((dist_dir / "data-public" / "wards_summary.json").read_text(encoding="utf-8"))
            active_am_800 = next(
                r
                for r in wards_summary["city_summary"]["active_only"]
                if r["window_id"] == "weekday_am" and r["radius_m"] == 800
            )
            # Both MTC-100 and CMRL-100 are active, and CMRL-100 is frequent (≥4/hr) via official headway supplement
            self.assertEqual(active_am_800["active_stops_count"], 2)
            self.assertEqual(active_am_800["frequent_stops_count"], 1)

    def test_deploy_public_github_pages_workflow_exists_and_is_wired(self) -> None:
        workflow_path = ROOT / ".github" / "workflows" / "deploy-public.yml"
        self.assertTrue(workflow_path.is_file(), f"Missing workflow file: {workflow_path}")
        content = workflow_path.read_text(encoding="utf-8")

        required_snippets = (
            "workflow_dispatch",
            "main",
            'python-version: "3.12"',
            "requirements.txt",
            "python -m unittest discover -s tests -v",
            "acquire_gtfs.py",
            "acquire_cmrl_official.py",
            "acquire_wards.py",
            "public/build_public.py",
            "core/boundary_check.py",
            "actions/upload-pages-artifact@v3",
            "actions/deploy-pages@v4",
            "dist-public",
        )
        for snippet in required_snippets:
            self.assertIn(snippet, content, f"Missing '{snippet}' in deploy-public.yml")
        self.assertLess(
            content.index("acquire_cmrl_official.py"),
            content.index("public/build_public.py"),
        )

    def test_pwa_icons_sw_lazy_hub3d_compact_catalog_and_attributions(self) -> None:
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
            build_public_dist(
                qualified_dir=qual_dir,
                dist_dir=dist_dir,
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                sources_path=SOURCES_PATH,
            )
            check_public_build(dist_dir)

            for icon_rel in (
                "assets/icon-192.png",
                "assets/icon-512.png",
                "assets/apple-touch-icon.png",
                "sw.js",
            ):
                p = dist_dir / icon_rel
                self.assertTrue(p.is_file(), f"Missing {icon_rel}")
                if icon_rel.endswith(".png"):
                    self.assertEqual(p.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

            index_html = (dist_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn('<meta name="aster-hub3d-src" content="./assets/hub3d.js?v=', index_html)
            self.assertNotIn('<script defer src="./assets/hub3d.js', index_html)
            self.assertIn('./assets/app.js?v=', index_html)
            self.assertIn('./assets/apple-touch-icon.png?v=', index_html)

            manifest = json.loads((dist_dir / "assets" / "manifest.webmanifest").read_text(encoding="utf-8"))
            icon_types = {ic["type"] for ic in manifest["icons"]}
            self.assertIn("image/png", icon_types)

            catalog = json.loads((dist_dir / "data-public" / "transit_catalog.json").read_text(encoding="utf-8"))
            self.assertEqual(catalog["schema_version"], "aster-public-transit/v2")
            self.assertIn("window_profiles", catalog)

            receipts = json.loads((dist_dir / "data-public" / "receipts.json").read_text(encoding="utf-8"))
            self.assertTrue(receipts.get("live_feeds"))
            self.assertTrue(any("ODbL-1.0" in a for a in receipts.get("attributions", [])))

    def test_public_build_attaches_receipt_bound_worldpop_equity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_gtfs = tmp_path / "gtfs.zip"
            _write_synthetic_gtfs(raw_gtfs)
            raw_bounds = tmp_path / "bounds"
            _write_synthetic_wards(raw_bounds)

            qual_dir = tmp_path / "qualified"
            gtfs_rcpt = qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            wards_rcpt = qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)

            sources_doc = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
            wp_sha = next(
                s["verified_sha256"] for s in sources_doc["sources"] if s["source_key"] == "worldpop_india_100m"
            )
            equity_path = tmp_path / "worldpop_equity.json"
            equity_payload = {
                "schema_version": "aster-public-worldpop-equity/v1",
                "source_key": "worldpop_india_100m",
                "bound_receipts": {
                    "gtfs_sha256": gtfs_rcpt["receipt"]["sha256"],
                    "wards_sha256": wards_rcpt["receipt"]["sha256"],
                    "cmrl_official_sha256": None,
                    "worldpop_sha256": wp_sha,
                },
                "receipt": {
                    "source_key": "worldpop_india_100m",
                    "sha256": wp_sha,
                    "licence": "CC-BY-4.0 (WorldPop)",
                    "row_count_accepted": 194184,
                    "row_count_excluded": 122616,
                },
                "gcc_200_wards_modelled_population_2025": 3712076.7,
                "gcc_census_2011_baseline": 6727000,
                "disclosure": "Modelled 2025 WorldPop R2025A 100 m constrained estimates (CC-BY-4.0); not an official Census of India headcount.",
                "city_summary": {
                    "active_only": {
                        "weekday_am": {
                            "800": {
                                "any_service_pop_pct": 88.2,
                                "frequent_service_pop_pct": 76.4,
                                "total_population_modelled": 3712076.7,
                            }
                        }
                    }
                },
                "wards": {
                    "GCC-WARD-001": {
                        "ward_no": 1,
                        "population_modelled": 18500.0,
                        "metrics": {
                            "active_only": {
                                "weekday_am": {
                                    "800": {
                                        "any_service_pop_pct": 91.0,
                                        "frequent_service_pop_pct": 82.5,
                                    }
                                }
                            }
                        },
                    }
                },
            }
            equity_path.write_text(json.dumps(equity_payload), encoding="utf-8")

            dist_dir = tmp_path / "dist-public"
            summary = build_public_dist(
                qualified_dir=qual_dir,
                dist_dir=dist_dir,
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                sources_path=SOURCES_PATH,
                worldpop_equity_path=equity_path,
            )
            check_public_build(dist_dir)
            self.assertIn("worldpop_india_100m", summary["qualified_sources"])

            wards_summary = json.loads((dist_dir / "data-public" / "wards_summary.json").read_text(encoding="utf-8"))
            self.assertIn("CC-BY-4.0", wards_summary.get("worldpop_disclosure", ""))
            ward1 = next(w for w in wards_summary["wards"] if w["ward_no"] == 1)
            self.assertEqual(ward1["population_modelled"], 18500.0)
            self.assertEqual(ward1["metrics"]["active_only"]["weekday_am"]["800"]["frequent_service_pop_pct"], 82.5)
            city_am800 = next(
                r
                for r in wards_summary["city_summary"]["active_only"]
                if r["window_id"] == "weekday_am" and r["radius_m"] == 800
            )
            self.assertEqual(city_am800["population_frequent_pct"], 76.4)
            self.assertEqual(city_am800["pop_frequent_pct"], 76.4)

            for file_path in dist_dir.rglob("*"):
                if not file_path.is_file():
                    continue
                text = file_path.read_text(encoding="utf-8", errors="ignore")
                for marker in (*FORBIDDEN_LAB_MARKERS, "cmrl_phase2_planned", "lab/"):
                    self.assertNotIn(marker, text, f"Forbidden marker {marker} found in {file_path}")

    def test_public_build_attaches_outer_cma_grid_and_planned_phase2_opt_in(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_gtfs = tmp_path / "gtfs.zip"
            _write_synthetic_gtfs(raw_gtfs)
            raw_bounds = tmp_path / "bounds"
            _write_synthetic_wards(raw_bounds)

            qual_dir = tmp_path / "qualified"
            gtfs_rcpt = qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            wards_rcpt = qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)

            outer_path = tmp_path / "outer_cma_grid.json"
            outer_payload = {
                "schema_version": "aster-public-outer-cma-grid/v1",
                "city_id": "in-tn-chennai",
                "jurisdiction_id": "in-tn-cma-other",
                "bound_receipts": {
                    "gtfs_sha256": gtfs_rcpt["receipt"]["sha256"],
                    "wards_sha256": wards_rcpt["receipt"]["sha256"],
                },
                "summary": {"cells_count": 1, "total_area_km2": 1.0},
                "cells": [
                    {
                        "id": "CMA-GRID-0001",
                        "subregion": "South Outer CMA (Tambaram–Pallavaram)",
                        "area_km2": 1.0,
                        "pop": 4500.0,
                        "m": {"weekday_am": {"800": [80.0, 50.0, 55.0]}},
                        "g": {"type": "Polygon", "coordinates": [[[80.1, 12.9], [80.11, 12.9], [80.11, 12.91], [80.1, 12.91], [80.1, 12.9]]]},
                    }
                ],
            }
            outer_path.write_text(json.dumps(outer_payload), encoding="utf-8")

            phase2_path = ROOT / "cities" / "chennai" / "cmrl_phase2_planned.json"
            dist_dir = tmp_path / "dist-public"
            summary = build_public_dist(
                qualified_dir=qual_dir,
                dist_dir=dist_dir,
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                sources_path=SOURCES_PATH,
                outer_cma_grid_path=outer_path,
                phase2_planned_path=phase2_path,
            )
            check_public_build(dist_dir)
            self.assertIn("cmrl_phase2_planned", summary["qualified_sources"])

            outer_out = json.loads((dist_dir / "data-public" / "outer_cma_grid.json").read_text(encoding="utf-8"))
            self.assertEqual(outer_out["summary"]["cells_count"], 1)

            planned_out = json.loads((dist_dir / "data-public" / "planned_metro.json").read_text(encoding="utf-8"))
            self.assertEqual(planned_out["lifecycle"], "planned_under_construction")
            self.assertTrue(planned_out["exclude_from_operating_metrics"])
            self.assertEqual(len(planned_out["stations"]), 34)

            wards_summary = json.loads((dist_dir / "data-public" / "wards_summary.json").read_text(encoding="utf-8"))
            active_am_800 = next(
                r for r in wards_summary["city_summary"]["active_only"]
                if r["window_id"] == "weekday_am" and r["radius_m"] == 800
            )
            self.assertEqual(active_am_800["active_stops_count"], 1)

            receipts = json.loads((dist_dir / "data-public" / "receipts.json").read_text(encoding="utf-8"))
            self.assertIn("cmrl_phase2_planned", [r["source_key"] for r in receipts["receipts"]])

            app_js = (dist_dir / "assets" / "app.js").read_text(encoding="utf-8")
            self.assertIn("எளிய வழிகாட்டி", app_js)
            self.assertIn("திட்டமிடப்பட்ட மெட்ரோ கட்டம் 2", app_js)
            self.assertIn("toggleOuterCma", app_js)
            self.assertIn("togglePlannedMetro", app_js)
            self.assertIn("வார்டு, மண்டலம், பகுதியை வடிகட்டு", app_js)

            index_html = (dist_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn('property="og:image"', index_html)
            self.assertIn('name="twitter:card" content="summary_large_image"', index_html)
            self.assertIn('integrity="sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo="', index_html)
            self.assertIn('id="feedbackLink"', index_html)
            self.assertIn('/_vercel/insights/script.js', index_html)
            self.assertIn("Arugil (அருகில்)", index_html)

            manifest_json = json.loads((dist_dir / "assets" / "manifest.webmanifest").read_text(encoding="utf-8"))
            self.assertIn("Arugil (அருகில்)", manifest_json["name"])
            self.assertEqual(manifest_json["short_name"], "Arugil")

            self.assertTrue(all("key_stops" in w for w in wards_summary["wards"]))

            from public.build_public import _extract_key_stops_by_ward
            mock_fc = {
                "features": [
                    {
                        "properties": {"source_record_id": "GCC-WARD-TEST"},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[80.20, 13.00], [80.22, 13.00], [80.22, 13.02], [80.20, 13.02], [80.20, 13.00]]],
                        },
                    }
                ]
            }
            mock_stops = [
                {"stop_id": "S1", "stop_name": "B1", "stop_lat": 13.01, "stop_lon": 80.21, "operator_id": "SRR"},
                {"stop_id": "S2", "stop_name": "Guindy Metro", "stop_lat": 13.01, "stop_lon": 80.21, "operator_id": "CMRL_P1"},
                {"stop_id": "S3", "stop_name": "Little Mount (Opp)", "stop_lat": 13.01, "stop_lon": 80.21, "operator_id": "MTC"},
                {"stop_id": "S4", "stop_name": "Little Mount", "stop_lat": 13.01, "stop_lon": 80.21, "operator_id": "MTC"},
            ]
            extracted = _extract_key_stops_by_ward(mock_fc, mock_stops, {"S4": {"weekday_am": {"departures": 12}}})
            self.assertEqual(extracted["GCC-WARD-TEST"], ["Guindy Metro", "Little Mount"])

            og_png = (dist_dir / "assets" / "og-preview.png").read_bytes()
            self.assertTrue(og_png.startswith(b"\x89PNG\r\n\x1a\n"))
            import struct
            ihdr_w, ihdr_h = struct.unpack(">II", og_png[16:24])
            self.assertEqual((ihdr_w, ihdr_h), (1200, 630))


if __name__ == "__main__":
    unittest.main()
