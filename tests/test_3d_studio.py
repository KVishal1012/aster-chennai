"""Integration tests for 3D City Twin and 3D Hub Diorama wiring in Lab and Public editions."""

from __future__ import annotations

import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

from cities.chennai.adapters.acquire_gtfs import qualify_gtfs
from cities.chennai.adapters.acquire_wards import qualify_wards
from core.boundary_check import FORBIDDEN_LAB_MARKERS, check_public_build
from lab.build_snapshot import build_lab_snapshot
import lab.viewer as lab_viewer
import public.build_public as build_public
from tests.test_operator_brief import _write_multi_operator_gtfs
from tests.test_phase1_pipeline import (
    CITY_CONFIG_PATH,
    PRESETS_PATH,
    SOURCES_PATH,
    _write_synthetic_wards,
)
from tests.test_public_build import _write_synthetic_gtfs

ROOT = Path(__file__).resolve().parents[1]


def _call_handler(handler_cls: type, path: str) -> tuple[int, dict[str, str], str]:
    """Invoke LabHandler.do_GET in memory without binding a TCP socket."""
    out_buf = io.BytesIO()
    h = handler_cls.__new__(handler_cls)
    h.path = path
    h.request_version = "HTTP/1.1"
    h.requestline = f"GET {path} HTTP/1.1"
    h.client_address = ("127.0.0.1", 0)
    h.command = "GET"
    h.headers = {}
    h.rfile = io.BytesIO()
    h.wfile = out_buf
    h.close_connection = True
    h.do_GET()

    raw = out_buf.getvalue().decode("utf-8")
    head, body = raw.split("\r\n\r\n", 1)
    lines = head.split("\r\n")
    status_code = int(lines[0].split(" ", 2)[1])
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return status_code, headers, body


class Lab3dStudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.tmp_path = Path(cls._tmpdir.name)

        raw_gtfs = cls.tmp_path / "gtfs.zip"
        _write_multi_operator_gtfs(raw_gtfs)
        raw_bounds = cls.tmp_path / "bounds"
        _write_synthetic_wards(raw_bounds)

        qual_dir = cls.tmp_path / "qualified"
        qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
        qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)

        cls.db_path = cls.tmp_path / "lab.duckdb"
        build_lab_snapshot(qual_dir, cls.db_path, CITY_CONFIG_PATH)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmpdir.cleanup()

    def test_lab_html_contains_3d_view_switcher_and_containers(self) -> None:
        handler_cls = lab_viewer.make_handler(self.db_path, PRESETS_PATH)
        status, headers, body = _call_handler(handler_cls, "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("content-type", ""))

        for required_id in (
            'id="view2dBtn"',
            'id="view3dCityBtn"',
            'id="view3dHubBtn"',
            'id="map3dContainer"',
            'id="hub3dContainer"',
        ):
            self.assertIn(required_id, body)

        self.assertIn("🗺 2D Map", body)
        self.assertIn("🌆 3D City Twin", body)
        self.assertIn("🏛 3D Hub Diorama", body)
        self.assertIn('/assets/map3d.js', body)
        self.assertIn('/assets/hub3d.js', body)
        self.assertIn("AsterMap3D.mount", body)
        self.assertIn("AsterMap3D.updateData", body)
        self.assertIn("AsterHub3D.mount", body)

    def test_lab_serves_3d_assets_when_present_and_404_when_missing(self) -> None:
        handler_cls = lab_viewer.make_handler(self.db_path, PRESETS_PATH)

        # Check live ROOT behavior (200 if file exists, 404 gracefully if absent)
        for route, filename, expected_ct in (
            ("/assets/map3d.js", "map3d.js", "application/javascript"),
            ("/assets/hub3d.js", "hub3d.js", "application/javascript"),
            ("/assets/studio3d.css", "studio3d.css", "text/css"),
        ):
            status, headers, _ = _call_handler(handler_cls, route)
            if (ROOT / "ui" / filename).is_file():
                self.assertEqual(status, 200)
                self.assertIn(expected_ct, headers.get("content-type", ""))
            else:
                self.assertEqual(status, 404)

        # Explicitly verify 200 when present and 404 when missing using a synthetic ROOT
        with tempfile.TemporaryDirectory() as fake_root_str:
            fake_root = Path(fake_root_str)
            (fake_root / "ui").mkdir(parents=True)
            (fake_root / "ui" / "map3d.js").write_text("window.AsterMap3D = {};\n", encoding="utf-8")
            (fake_root / "ui" / "hub3d.js").write_text("window.AsterHub3D = {};\n", encoding="utf-8")
            (fake_root / "ui" / "studio3d.css").write_text(".aster-3d-shell {}\n", encoding="utf-8")

            with mock.patch.object(lab_viewer, "ROOT", fake_root):
                for route, expected_ct, expected_body in (
                    ("/assets/map3d.js", "application/javascript", "AsterMap3D"),
                    ("/assets/hub3d.js", "application/javascript", "AsterHub3D"),
                    ("/assets/studio3d.css", "text/css", ".aster-3d-shell"),
                ):
                    st, hdrs, body = _call_handler(handler_cls, route)
                    self.assertEqual(st, 200)
                    self.assertIn(expected_ct, hdrs.get("content-type", ""))
                    self.assertIn(expected_body, body)

                (fake_root / "ui" / "map3d.js").unlink()
                st_missing, _, _ = _call_handler(handler_cls, "/assets/map3d.js")
                self.assertEqual(st_missing, 404)


class Public3dStudioTests(unittest.TestCase):
    def test_public_build_wires_3d_controls_and_passes_boundary_check(self) -> None:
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
            summary = build_public.build_public_dist(
                qualified_dir=qual_dir,
                dist_dir=dist_dir,
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                sources_path=SOURCES_PATH,
            )
            self.assertTrue(summary["boundary_check_passed"])
            check_public_build(dist_dir)

            index_html = (dist_dir / "index.html").read_text(encoding="utf-8")
            for required_id in (
                'id="view2dBtn"',
                'id="view3dCityBtn"',
                'id="view3dHubBtn"',
                'id="map3dContainer"',
                'id="hub3dContainer"',
                './assets/map3d.js',
                './assets/hub3d.js',
            ):
                self.assertIn(required_id, index_html)
            self.assertIn('<button id="view3dHubBtn" type="button" aria-pressed="false" hidden>', index_html)

            app_js = (dist_dir / "assets" / "app.js").read_text(encoding="utf-8")
            self.assertIn("AsterMap3D.mount", app_js)
            self.assertIn("AsterMap3D.updateData", app_js)
            self.assertIn("AsterHub3D.mount", app_js)
            self.assertIn("buildPublicWardsGeoJson", app_js)

            for file_path in dist_dir.rglob("*"):
                if not file_path.is_file():
                    continue
                text = file_path.read_text(encoding="utf-8", errors="ignore")
                for marker in (*FORBIDDEN_LAB_MARKERS, "worldpop_india_100m", "cmrl_phase2_planned", "lab/"):
                    self.assertNotIn(marker, text, f"Forbidden marker {marker} found in {file_path}")

    def test_public_build_copies_3d_assets_and_injects_studio_css_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_gtfs = tmp_path / "gtfs.zip"
            _write_synthetic_gtfs(raw_gtfs)
            raw_bounds = tmp_path / "bounds"
            _write_synthetic_wards(raw_bounds)

            qual_dir = tmp_path / "qualified"
            qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
            qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)

            fake_root = tmp_path / "fake_root"
            shutil.copytree(ROOT / "ui", fake_root / "ui")
            (fake_root / "ui" / "map3d.js").write_text("window.AsterMap3D = { mount() {} };\n", encoding="utf-8")
            (fake_root / "ui" / "hub3d.js").write_text("window.AsterHub3D = { mount() {} };\n", encoding="utf-8")
            (fake_root / "ui" / "studio3d.css").write_text(".aster-3d-hud { z-index: 900; }\n", encoding="utf-8")

            dist_dir = tmp_path / "dist-public"
            with mock.patch.object(build_public, "ROOT", fake_root):
                summary = build_public.build_public_dist(
                    qualified_dir=qual_dir,
                    dist_dir=dist_dir,
                    city_config_path=CITY_CONFIG_PATH,
                    presets_path=PRESETS_PATH,
                    sources_path=SOURCES_PATH,
                )
            self.assertTrue(summary["boundary_check_passed"])
            check_public_build(dist_dir)

            self.assertTrue((dist_dir / "assets" / "map3d.js").is_file())
            self.assertTrue((dist_dir / "assets" / "hub3d.js").is_file())
            index_html = (dist_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn(".aster-3d-hud { z-index: 900; }", index_html)


if __name__ == "__main__":
    unittest.main()
