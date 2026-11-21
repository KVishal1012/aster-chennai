"""Unit tests for Feature 3: RWA Field Notes & GTFS-RT Lab Poller Scaffold."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

import duckdb

from lab.field_notes import (
    ALLOWED_CATEGORIES,
    add_note,
    delete_note,
    init_notes_table,
    list_notes,
    main as field_notes_main,
    render_notes_html,
)
from lab.gtfs_rt_poller import (
    COMPARISON_BASELINE,
    OBSERVATION_KIND,
    SOURCE_KEY,
    ingest_gtfs_rt_snapshot,
    main as gtfs_rt_main,
    summarize_rt_delays,
)


class RwaFieldNotesTests(unittest.TestCase):
    def test_crud_lifecycle_and_ward_filtering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "lab.duckdb"

            # Empty / missing DB returns empty list cleanly
            self.assertEqual(list_notes(db_path), [])
            self.assertFalse(delete_note(db_path, "rwa-nonexistent"))

            n1 = add_note(
                db_path=db_path,
                ward_no=173,
                category="missing_shelter",
                note_text="Bus bay opposite Adyar depot lacks rain shelter.",
                stop_id="MTC_101",
                reporter="Adyar RWA",
            )
            n2 = add_note(
                db_path=db_path,
                ward_no=173,
                category="waterlogging",
                note_text="Knee-deep water at bus stop approach after monsoon rain.",
                stop_id="MTC_102",
                reporter="Indira Nagar RWA",
            )
            n3 = add_note(
                db_path=db_path,
                ward_no=140,
                category="feeder_gap",
                note_text="No share-auto or feeder bus after 21:00.",
            )

            self.assertTrue(n1["note_id"].startswith("rwa-"))
            self.assertEqual(n3["reporter"], "RWA")
            self.assertEqual(n3["stop_id"], "")

            all_notes = list_notes(db_path)
            self.assertEqual(len(all_notes), 3)

            ward_173 = list_notes(db_path, ward_no=173)
            self.assertEqual(len(ward_173), 2)
            self.assertTrue(all(row["ward_no"] == 173 for row in ward_173))

            ward_140 = list_notes(db_path, ward_no=140)
            self.assertEqual(len(ward_140), 1)
            self.assertEqual(ward_140[0]["note_id"], n3["note_id"])

            # Delete one note and verify persistence
            self.assertTrue(delete_note(db_path, n1["note_id"]))
            self.assertFalse(delete_note(db_path, n1["note_id"]))
            self.assertEqual(len(list_notes(db_path)), 2)
            self.assertEqual(len(list_notes(db_path, ward_no=173)), 1)

    def test_validation_and_allowed_categories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "lab.duckdb"

            # All allowed categories are accepted
            for idx, cat in enumerate(sorted(ALLOWED_CATEGORIES), start=1):
                rec = add_note(db_path, ward_no=idx, category=cat, note_text=f"Note for {cat}")
                self.assertEqual(rec["category"], cat)

            with self.assertRaises(ValueError):
                add_note(db_path, ward_no=10, category="invalid_cat", note_text="Bad category")

            with self.assertRaises(ValueError):
                add_note(db_path, ward_no=10, category="lighting", note_text="   ")

            with self.assertRaises(ValueError):
                add_note(db_path, ward_no=0, category="lighting", note_text="Invalid ward")

    def test_init_notes_table_schema(self) -> None:
        con = duckdb.connect(":memory:")
        try:
            init_notes_table(con)
            cols = [
                r[0]
                for r in con.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_name = 'rwa_field_notes' ORDER BY ordinal_position"
                ).fetchall()
            ]
            self.assertEqual(
                cols,
                [
                    "note_id",
                    "ward_no",
                    "stop_id",
                    "category",
                    "note_text",
                    "reporter",
                    "created_at_utc",
                ],
            )
        finally:
            con.close()

    def test_render_notes_html_empty_and_escaped(self) -> None:
        empty_html = render_notes_html([])
        self.assertIn("No RWA field notes recorded.", empty_html)

        rendered = render_notes_html(
            [
                {
                    "note_id": "rwa-abc123",
                    "ward_no": 120,
                    "stop_id": "S<1>",
                    "category": "unsafe_crossing",
                    "note_text": "<script>alert('xss')</script> No zebra crossing.",
                    "reporter": "T. Nagar & Co.",
                    "created_at_utc": "2026-01-01T00:00:00+00:00",
                }
            ]
        )
        self.assertIn("Ward 120", rendered)
        self.assertIn("Unsafe Crossing", rendered)
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;", rendered)
        self.assertIn("T. Nagar &amp; Co.", rendered)
        self.assertIn("S&lt;1&gt;", rendered)

    def test_cli_add_list_and_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "cli_notes.duckdb"

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = field_notes_main(
                    [
                        "--db-path",
                        str(db_path),
                        "--add",
                        "--ward",
                        "55",
                        "--category",
                        "lighting",
                        "--note",
                        "Broken streetlamp near bus shelter",
                        "--stop-id",
                        "MTC_55",
                        "--reporter",
                        "Ward 55 RWA",
                    ]
                )
            self.assertEqual(rc, 0)
            added = json.loads(buf.getvalue())
            self.assertEqual(added["ward_no"], 55)
            self.assertEqual(added["category"], "lighting")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = field_notes_main(
                    ["--db-path", str(db_path), "--list", "--ward", "55"]
                )
            self.assertEqual(rc, 0)
            listed = json.loads(buf.getvalue())
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["note_id"], added["note_id"])

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = field_notes_main(
                    ["--db-path", str(db_path), "--list", "--ward", "55", "--html"]
                )
            self.assertEqual(rc, 0)
            self.assertIn("Broken streetlamp near bus shelter", buf.getvalue())


class GtfsRtPollerTests(unittest.TestCase):
    def test_fail_closed_when_no_source_provided(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "rt.duckdb"

            with self.assertRaises(ValueError) as ctx:
                ingest_gtfs_rt_snapshot(db_path)
            self.assertIn("Fail-closed", str(ctx.exception))
            self.assertFalse(db_path.exists())

            with self.assertRaises(ValueError):
                ingest_gtfs_rt_snapshot(
                    db_path,
                    url="https://example.org/rt.json",
                    input_json=Path(tmp) / "fixture.json",
                )

            with self.assertRaises(ValueError):
                ingest_gtfs_rt_snapshot(db_path, url="file:///etc/passwd")

            # CLI fails closed with non-zero exit when neither --url nor --input-json nor --summarize is given
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                with self.assertRaises(SystemExit) as sys_exit:
                    gtfs_rt_main(["--db-path", str(db_path)])
            self.assertNotEqual(sys_exit.exception.code, 0)

    def test_fixture_ingestion_and_delay_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "rt_lab.duckdb"
            fixture_path = Path(tmp) / "gtfs_rt_fixture.json"

            # Delays: [60, 120, 240, 360, 600] -> 5 samples
            # Median = 240.0, P90 (linear interp at 0.9*(5-1)=3.6) = 360 + 0.6*(600-360) = 504.0
            # Late (> 300s): 360, 600 -> 2 of 5 = 0.4 (40.0%)
            fixture_payload = {
                "feed_timestamp_utc": "2026-03-01T08:15:00+00:00",
                "trip_updates": [
                    {
                        "trip_id": "T1",
                        "route_id": "MTC_21G",
                        "stop_id": "S1",
                        "vehicle_id": "V1",
                        "delay_seconds": 60,
                    },
                    {
                        "trip_id": "T2",
                        "route_id": "MTC_21G",
                        "stop_id": "S2",
                        "vehicle_id": "V2",
                        "delay_seconds": 120,
                    },
                    {
                        "trip": {"trip_id": "T3", "route_id": "MTC_23C"},
                        "stop_time_update": [
                            {"stop_id": "S3", "arrival": {"delay": 240}},
                            {"stop_id": "S4", "departure": {"delay": 360}},
                        ],
                    },
                    {
                        "trip_id": "T4",
                        "route_id": "MTC_29C",
                        "stop_id": "S5",
                        "delay_seconds": 600,
                    },
                ],
                "vehicle_positions": [
                    {
                        "vehicle_id": "V1",
                        "trip_id": "T1",
                        "route_id": "MTC_21G",
                        "latitude": 13.0067,
                        "longitude": 80.2572,
                    },
                    {
                        "vehicle": {"id": "V2"},
                        "trip": {"trip_id": "T2", "route_id": "MTC_21G"},
                        "position": {"latitude": 13.0123, "longitude": 80.2611},
                    },
                ],
            }
            fixture_path.write_text(json.dumps(fixture_payload), encoding="utf-8")

            receipt = ingest_gtfs_rt_snapshot(db_path, input_json=fixture_path)
            self.assertEqual(receipt["source_key"], SOURCE_KEY)
            self.assertEqual(receipt["observation_kind"], OBSERVATION_KIND)
            self.assertEqual(receipt["edition"], "lab")
            self.assertEqual(receipt["inserted_count"], 7)
            self.assertEqual(receipt["trip_updates_count"], 5)
            self.assertEqual(receipt["vehicle_positions_count"], 2)

            # Verify DuckDB rows are strictly tagged
            con = duckdb.connect(str(db_path), read_only=True)
            try:
                tags = con.execute(
                    "SELECT DISTINCT source_key, observation_kind FROM gtfs_rt_observations"
                ).fetchall()
                self.assertEqual(tags, [(SOURCE_KEY, OBSERVATION_KIND)])
            finally:
                con.close()

            summary = summarize_rt_delays(db_path)
            self.assertEqual(summary["source_key"], "chennai_gtfs_rt_snapshots")
            self.assertEqual(summary["observation_kind"], "observed_lab_snapshot")
            self.assertEqual(summary["comparison_baseline"], COMPARISON_BASELINE)
            self.assertEqual(summary["edition"], "lab")
            self.assertEqual(summary["observed_count"], 7)
            self.assertEqual(summary["trip_update_count"], 5)
            self.assertEqual(summary["vehicle_position_count"], 2)
            self.assertEqual(summary["delay_sample_count"], 5)
            self.assertAlmostEqual(summary["median_delay_seconds"], 240.0, places=2)
            self.assertAlmostEqual(summary["p90_delay_seconds"], 504.0, places=2)
            self.assertEqual(summary["late_threshold_seconds"], 300.0)
            self.assertEqual(summary["late_count"], 2)
            self.assertAlmostEqual(summary["late_share"], 0.4, places=4)
            self.assertAlmostEqual(summary["late_share_pct"], 40.0, places=2)

    def test_summarize_empty_or_missing_db_and_cli_ingest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "missing.duckdb"
            empty_summary = summarize_rt_delays(db_path)
            self.assertEqual(empty_summary["observation_kind"], "observed_lab_snapshot")
            self.assertEqual(empty_summary["source_key"], "chennai_gtfs_rt_snapshots")
            self.assertEqual(empty_summary["observed_count"], 0)
            self.assertIsNone(empty_summary["median_delay_seconds"])
            self.assertIsNone(empty_summary["p90_delay_seconds"])
            self.assertIsNone(empty_summary["late_share_pct"])

            fixture_path = Path(tmp) / "cli_fixture.json"
            fixture_path.write_text(
                json.dumps(
                    {
                        "trip_updates": [
                            {"trip_id": "T10", "route_id": "MTC_1", "stop_id": "S10", "delay_seconds": 400}
                        ]
                    }
                ),
                encoding="utf-8",
            )

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = gtfs_rt_main(
                    ["--db-path", str(db_path), "--input-json", str(fixture_path)]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["ingestion"]["inserted_count"], 1)
            self.assertEqual(payload["summary"]["late_count"], 1)
            self.assertEqual(payload["summary"]["late_share_pct"], 100.0)


if __name__ == "__main__":
    unittest.main()
