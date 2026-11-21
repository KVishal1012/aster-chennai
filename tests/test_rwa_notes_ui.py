"""Unit tests for interactive RWA Field Notes API/UI and Ward Brief embedding."""

from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest

from cities.chennai.adapters.acquire_gtfs import qualify_gtfs
from cities.chennai.adapters.acquire_wards import qualify_wards
from lab.brief import build_ward_brief_data, render_ward_brief_html
from lab.build_snapshot import build_lab_snapshot
from lab.field_notes import ALLOWED_CATEGORIES, add_note
from lab.viewer import make_handler
from tests.test_operator_brief import _write_multi_operator_gtfs
from tests.test_phase1_pipeline import (
    CITY_CONFIG_PATH,
    PRESETS_PATH,
    SOURCES_PATH,
    _write_synthetic_wards,
)


def _call_handler(
    handler_cls: type,
    method: str,
    path: str,
    body_bytes: bytes = b"",
    content_type: str = "application/json",
) -> tuple[int, dict[str, str], str]:
    """Invoke LabHandler do_GET / do_POST / do_DELETE in memory without binding a TCP socket."""
    out_buf = io.BytesIO()
    h = handler_cls.__new__(handler_cls)
    h.path = path
    h.request_version = "HTTP/1.1"
    h.requestline = f"{method} {path} HTTP/1.1"
    h.client_address = ("127.0.0.1", 0)
    h.command = method
    headers_in: dict[str, str] = {}
    if body_bytes:
        headers_in["Content-Length"] = str(len(body_bytes))
        headers_in["Content-Type"] = content_type
    h.headers = headers_in
    h.rfile = io.BytesIO(body_bytes)
    h.wfile = out_buf
    h.close_connection = True

    if method == "GET":
        h.do_GET()
    elif method == "POST":
        h.do_POST()
    elif method == "DELETE":
        h.do_DELETE()
    else:
        raise ValueError(f"Unsupported method: {method}")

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


class RwaNotesUiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmpdir.name)

        raw_gtfs = self.tmp_path / "gtfs.zip"
        _write_multi_operator_gtfs(raw_gtfs)
        raw_bounds = self.tmp_path / "bounds"
        _write_synthetic_wards(raw_bounds)

        qual_dir = self.tmp_path / "qualified"
        qualify_gtfs(raw_gtfs, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)
        qualify_wards(raw_bounds, CITY_CONFIG_PATH, SOURCES_PATH, qual_dir)

        self.db_path = self.tmp_path / "lab.duckdb"
        build_lab_snapshot(qual_dir, self.db_path, CITY_CONFIG_PATH)
        self.handler_cls = make_handler(self.db_path, PRESETS_PATH)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_index_html_has_inline_rwa_note_form_and_delete_controls(self) -> None:
        status, headers, body = _call_handler(self.handler_cls, "GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("content-type", ""))
        self.assertIn('id="rwaNoteForm"', body)
        self.assertIn("Add RWA Field Note", body)
        self.assertIn('id="noteWardInput"', body)
        self.assertIn('id="noteStopInput"', body)
        self.assertIn('id="noteCategorySel"', body)
        self.assertIn('id="noteTextInput"', body)
        self.assertIn('id="noteReporterInput"', body)
        for cat in ALLOWED_CATEGORIES:
            self.assertIn(f'value="{cat}"', body)
        self.assertIn("note-del-btn", body)
        self.assertIn("method: \"DELETE\"", body)
        self.assertIn("/api/notes?note_id=", body)

    def test_post_get_delete_notes_roundtrip(self) -> None:
        # Initially empty when table does not exist
        st0, _, body0 = _call_handler(self.handler_cls, "GET", "/api/notes")
        self.assertEqual(st0, 200)
        self.assertEqual(json.loads(body0), [])

        # POST a note for Ward 1
        payload1 = json.dumps(
            {
                "ward_no": 1,
                "stop_id": "MTC-100",
                "category": "missing_shelter",
                "note_text": "Bus bay has no roof shade",
                "reporter": "Ward 1 RWA",
            }
        ).encode("utf-8")
        st_post1, _, body_post1 = _call_handler(self.handler_cls, "POST", "/api/notes", payload1)
        self.assertEqual(st_post1, 201)
        rec1 = json.loads(body_post1)
        self.assertTrue(rec1["note_id"].startswith("rwa-"))
        self.assertEqual(rec1["ward_no"], 1)
        self.assertEqual(rec1["stop_id"], "MTC-100")
        self.assertEqual(rec1["category"], "missing_shelter")
        self.assertEqual(rec1["note_text"], "Bus bay has no roof shade")
        self.assertEqual(rec1["reporter"], "Ward 1 RWA")

        # POST a second note for Ward 2 with default reporter and empty stop_id
        payload2 = json.dumps(
            {
                "ward_no": "2",
                "category": "waterlogging",
                "note_text": "Standing water after monsoon showers",
            }
        ).encode("utf-8")
        st_post2, _, body_post2 = _call_handler(self.handler_cls, "POST", "/api/notes", payload2)
        self.assertEqual(st_post2, 201)
        rec2 = json.loads(body_post2)
        self.assertEqual(rec2["ward_no"], 2)
        self.assertEqual(rec2["stop_id"], "")
        self.assertEqual(rec2["reporter"], "RWA")

        # GET all notes and ward-filtered notes
        st_all, _, body_all = _call_handler(self.handler_cls, "GET", "/api/notes")
        self.assertEqual(st_all, 200)
        all_notes = json.loads(body_all)
        self.assertEqual(len(all_notes), 2)

        st_w1, _, body_w1 = _call_handler(self.handler_cls, "GET", "/api/notes?ward=1")
        self.assertEqual(st_w1, 200)
        w1_notes = json.loads(body_w1)
        self.assertEqual(len(w1_notes), 1)
        self.assertEqual(w1_notes[0]["note_id"], rec1["note_id"])

        # DELETE first note
        st_del, _, body_del = _call_handler(
            self.handler_cls, "DELETE", f"/api/notes?note_id={rec1['note_id']}"
        )
        self.assertEqual(st_del, 200)
        self.assertEqual(json.loads(body_del), {"note_id": rec1["note_id"], "deleted": True})

        # Confirm only second note remains
        st_after, _, body_after = _call_handler(self.handler_cls, "GET", "/api/notes")
        self.assertEqual(st_after, 200)
        remaining = json.loads(body_after)
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["note_id"], rec2["note_id"])

        # Deleting the same note again returns 404
        st_del2, _, body_del2 = _call_handler(
            self.handler_cls, "DELETE", f"/api/notes?note_id={rec1['note_id']}"
        )
        self.assertEqual(st_del2, 404)
        self.assertFalse(json.loads(body_del2)["deleted"])

    def test_post_and_delete_validation_errors(self) -> None:
        # Invalid JSON body
        st_bad_json, _, _ = _call_handler(self.handler_cls, "POST", "/api/notes", b"{not-json")
        self.assertEqual(st_bad_json, 400)

        # Empty body
        st_empty, _, _ = _call_handler(self.handler_cls, "POST", "/api/notes", b"")
        self.assertEqual(st_empty, 400)

        # Invalid category
        bad_cat = json.dumps(
            {"ward_no": 1, "category": "invalid_cat", "note_text": "Test note"}
        ).encode("utf-8")
        st_cat, _, body_cat = _call_handler(self.handler_cls, "POST", "/api/notes", bad_cat)
        self.assertEqual(st_cat, 400)
        self.assertIn("error", json.loads(body_cat))

        # Invalid ward_no (0, bool, non-numeric)
        for bad_ward in (0, True, "abc", 1.5):
            bad_payload = json.dumps(
                {"ward_no": bad_ward, "category": "lighting", "note_text": "Dark footpath"}
            ).encode("utf-8")
            st_w, _, _ = _call_handler(self.handler_cls, "POST", "/api/notes", bad_payload)
            self.assertEqual(st_w, 400)

        # Empty note_text
        empty_text = json.dumps(
            {"ward_no": 1, "category": "lighting", "note_text": "   "}
        ).encode("utf-8")
        st_txt, _, _ = _call_handler(self.handler_cls, "POST", "/api/notes", empty_text)
        self.assertEqual(st_txt, 400)

        # Unknown POST and DELETE paths -> 404
        st_404_post, _, _ = _call_handler(self.handler_cls, "POST", "/api/unknown", b"{}")
        self.assertEqual(st_404_post, 404)
        st_404_del, _, _ = _call_handler(self.handler_cls, "DELETE", "/api/unknown?note_id=x")
        self.assertEqual(st_404_del, 404)

        # Missing note_id on DELETE -> 400
        st_missing_id, _, _ = _call_handler(self.handler_cls, "DELETE", "/api/notes")
        self.assertEqual(st_missing_id, 400)

    def test_ward_brief_embeds_field_notes_when_absent_and_present(self) -> None:
        # Before rwa_field_notes table exists
        brief_empty = build_ward_brief_data(self.db_path, ward_no=1)
        self.assertEqual(brief_empty["field_notes"], [])
        html_empty = render_ward_brief_html(brief_empty)
        self.assertIn("Local RWA Field Observations", html_empty)
        self.assertIn("No RWA field notes recorded.", html_empty)

        # Add notes for Ward 1 and Ward 2
        add_note(
            self.db_path,
            ward_no=1,
            category="unsafe_crossing",
            note_text="Missing zebra crossing near <script>alert(1)</script> junction",
            stop_id="MTC-100",
            reporter="Adyar Civic Group",
        )
        add_note(
            self.db_path,
            ward_no=2,
            category="feeder_gap",
            note_text="No share-auto feeder to MRTS",
            reporter="Ward 2 RWA",
        )

        brief_w1 = build_ward_brief_data(self.db_path, ward_no=1)
        self.assertEqual(len(brief_w1["field_notes"]), 1)
        self.assertEqual(brief_w1["field_notes"][0]["ward_no"], 1)

        html_w1 = render_ward_brief_html(brief_w1)
        self.assertIn("Local RWA Field Observations", html_w1)
        self.assertIn("Unsafe Crossing", html_w1)
        self.assertIn("Adyar Civic Group", html_w1)
        self.assertIn("MTC-100", html_w1)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_w1)
        self.assertNotIn("<script>alert(1)</script>", html_w1)
        self.assertNotIn("No share-auto feeder to MRTS", html_w1)

        # Verify /api/brief?ward=1 returns the embedded section too
        st_brief, headers_brief, body_brief = _call_handler(
            self.handler_cls, "GET", "/api/brief?ward=1"
        )
        self.assertEqual(st_brief, 200)
        self.assertIn("text/html", headers_brief.get("content-type", ""))
        self.assertIn("Local RWA Field Observations", body_brief)
        self.assertIn("Adyar Civic Group", body_brief)


if __name__ == "__main__":
    unittest.main()
