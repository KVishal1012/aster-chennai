"""DuckDB-backed RWA (Residents' Welfare Association) field observations ledger.

Lab-only persistence module for recording ward- and stop-level civic field
notes (missing shelters, unsafe crossings, waterlogging, lighting, feeder gaps)
alongside the ASTER Lab DuckDB snapshot.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import sys
from typing import Any
import uuid

import duckdb

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_DB_PATH = ROOT / "data" / "lab" / "aster_chennai_lab.duckdb"

ALLOWED_CATEGORIES: frozenset[str] = frozenset(
    {
        "missing_shelter",
        "unsafe_crossing",
        "waterlogging",
        "lighting",
        "feeder_gap",
        "other",
    }
)

CATEGORY_LABELS: dict[str, str] = {
    "missing_shelter": "Missing Shelter",
    "unsafe_crossing": "Unsafe Crossing",
    "waterlogging": "Waterlogging",
    "lighting": "Lighting",
    "feeder_gap": "Feeder Gap",
    "other": "Other",
}


def init_notes_table(con: duckdb.DuckDBPyConnection) -> None:
    """Create the ``rwa_field_notes`` table if it does not already exist."""
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS rwa_field_notes (
            note_id VARCHAR PRIMARY KEY,
            ward_no INTEGER NOT NULL,
            stop_id VARCHAR NOT NULL,
            category VARCHAR NOT NULL,
            note_text VARCHAR NOT NULL,
            reporter VARCHAR NOT NULL,
            created_at_utc VARCHAR NOT NULL
        )
        """
    )


def _table_exists(con: duckdb.DuckDBPyConnection, table_name: str) -> bool:
    row = con.execute(
        """
        SELECT COUNT(*)
        FROM information_schema.tables
        WHERE table_name = ?
        """,
        [table_name],
    ).fetchone()
    return bool(row and row[0] > 0)


def _validate_ward_no(ward_no: int) -> int:
    if isinstance(ward_no, bool) or not isinstance(ward_no, int):
        raise ValueError(f"ward_no must be an integer, got {ward_no!r}")
    if ward_no < 1:
        raise ValueError(f"ward_no must be >= 1, got {ward_no}")
    return ward_no


def _validate_category(category: str) -> str:
    if not isinstance(category, str):
        raise ValueError(f"category must be a string, got {category!r}")
    normalized = category.strip().lower()
    if normalized not in ALLOWED_CATEGORIES:
        allowed = ", ".join(sorted(ALLOWED_CATEGORIES))
        raise ValueError(f"Invalid category {category!r}; allowed categories: {allowed}")
    return normalized


def add_note(
    db_path: Path | str,
    ward_no: int,
    category: str,
    note_text: str,
    stop_id: str = "",
    reporter: str = "RWA",
) -> dict[str, Any]:
    """Persist a new RWA field observation in DuckDB and return the stored record."""
    validated_ward = _validate_ward_no(ward_no)
    validated_category = _validate_category(category)

    cleaned_text = (note_text or "").strip() if isinstance(note_text, str) else ""
    if not cleaned_text:
        raise ValueError("note_text must be a non-empty string")

    cleaned_stop_id = str(stop_id or "").strip()
    cleaned_reporter = str(reporter or "").strip() or "RWA"

    note_id = f"rwa-{uuid.uuid4().hex[:12]}"
    created_at_utc = datetime.now(timezone.utc).isoformat()

    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(str(target))
    try:
        init_notes_table(con)
        con.execute(
            """
            INSERT INTO rwa_field_notes (
                note_id, ward_no, stop_id, category, note_text, reporter, created_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                note_id,
                validated_ward,
                cleaned_stop_id,
                validated_category,
                cleaned_text,
                cleaned_reporter,
                created_at_utc,
            ],
        )
    finally:
        con.close()

    return {
        "note_id": note_id,
        "ward_no": validated_ward,
        "stop_id": cleaned_stop_id,
        "category": validated_category,
        "note_text": cleaned_text,
        "reporter": cleaned_reporter,
        "created_at_utc": created_at_utc,
    }


def list_notes(
    db_path: Path | str,
    ward_no: int | None = None,
) -> list[dict[str, Any]]:
    """List RWA field notes from DuckDB, optionally filtered by ``ward_no``."""
    validated_ward: int | None = None
    if ward_no is not None:
        validated_ward = _validate_ward_no(ward_no)

    target = Path(db_path)
    if not target.exists():
        return []

    con = duckdb.connect(str(target), read_only=True)
    try:
        if not _table_exists(con, "rwa_field_notes"):
            return []

        if validated_ward is not None:
            rows = con.execute(
                """
                SELECT note_id, ward_no, stop_id, category, note_text, reporter, created_at_utc
                FROM rwa_field_notes
                WHERE ward_no = ?
                ORDER BY created_at_utc DESC, note_id ASC
                """,
                [validated_ward],
            ).fetchall()
        else:
            rows = con.execute(
                """
                SELECT note_id, ward_no, stop_id, category, note_text, reporter, created_at_utc
                FROM rwa_field_notes
                ORDER BY created_at_utc DESC, note_id ASC
                """
            ).fetchall()
    finally:
        con.close()

    return [
        {
            "note_id": r[0],
            "ward_no": int(r[1]),
            "stop_id": r[2],
            "category": r[3],
            "note_text": r[4],
            "reporter": r[5],
            "created_at_utc": r[6],
        }
        for r in rows
    ]


def delete_note(db_path: Path | str, note_id: str) -> bool:
    """Delete a field note by ``note_id``. Returns True if a row was removed."""
    cleaned_id = (note_id or "").strip() if isinstance(note_id, str) else ""
    if not cleaned_id:
        return False

    target = Path(db_path)
    if not target.exists():
        return False

    con = duckdb.connect(str(target))
    try:
        if not _table_exists(con, "rwa_field_notes"):
            return False

        exists_row = con.execute(
            "SELECT COUNT(*) FROM rwa_field_notes WHERE note_id = ?",
            [cleaned_id],
        ).fetchone()
        if not exists_row or exists_row[0] == 0:
            return False

        con.execute("DELETE FROM rwa_field_notes WHERE note_id = ?", [cleaned_id])
        return True
    finally:
        con.close()


def render_notes_html(notes: list[dict[str, Any]]) -> str:
    """Render RWA field notes as an escaped HTML section for briefs or Lab views."""
    if not notes:
        return (
            '<section class="rwa-field-notes">\n'
            "  <h2>RWA Field Observations</h2>\n"
            '  <p class="empty-notes">No RWA field notes recorded.</p>\n'
            "</section>"
        )

    rows_html: list[str] = []
    for note in notes:
        note_id = html.escape(str(note.get("note_id", "")))
        ward_no = html.escape(str(note.get("ward_no", "")))
        stop_id_raw = str(note.get("stop_id", "") or "").strip()
        stop_display = html.escape(stop_id_raw) if stop_id_raw else "&mdash;"
        category_raw = str(note.get("category", "other"))
        category_class = html.escape(category_raw)
        category_label = html.escape(CATEGORY_LABELS.get(category_raw, category_raw))
        note_text = html.escape(str(note.get("note_text", "")))
        reporter = html.escape(str(note.get("reporter", "RWA")))
        created_at = html.escape(str(note.get("created_at_utc", "")))

        rows_html.append(
            f'      <tr data-note-id="{note_id}">'
            f"<td>Ward {ward_no}</td>"
            f"<td>{stop_display}</td>"
            f'<td><span class="note-category note-cat-{category_class}">{category_label}</span></td>'
            f"<td>{note_text}</td>"
            f"<td>{reporter}</td>"
            f"<td>{created_at}</td>"
            f"</tr>"
        )

    body = "\n".join(rows_html)
    return (
        '<section class="rwa-field-notes">\n'
        f"  <h2>RWA Field Observations ({len(notes)})</h2>\n"
        '  <table class="rwa-notes-table">\n'
        "    <thead>\n"
        "      <tr>"
        "<th>Ward</th><th>Stop ID</th><th>Category</th>"
        "<th>Observation</th><th>Reporter</th><th>Recorded (UTC)</th>"
        "</tr>\n"
        "    </thead>\n"
        "    <tbody>\n"
        f"{body}\n"
        "    </tbody>\n"
        "  </table>\n"
        "</section>"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage DuckDB-backed RWA field observations in ASTER Lab"
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="Path to ASTER Lab DuckDB database",
    )
    action_group = parser.add_mutually_exclusive_group(required=True)
    action_group.add_argument(
        "--add",
        action="store_true",
        help="Add a new RWA field observation (requires --ward, --category, --note)",
    )
    action_group.add_argument(
        "--list",
        action="store_true",
        help="List stored RWA field observations (optionally filtered by --ward)",
    )
    action_group.add_argument(
        "--delete",
        metavar="NOTE_ID",
        help="Delete a stored field observation by note_id",
    )

    parser.add_argument("--ward", type=int, help="GCC ward number (>= 1)")
    parser.add_argument(
        "--category",
        choices=sorted(ALLOWED_CATEGORIES),
        help="Observation category",
    )
    parser.add_argument(
        "--note",
        "--note-text",
        dest="note_text",
        help="Field observation text",
    )
    parser.add_argument(
        "--stop-id",
        default="",
        help="Optional transit stop_id associated with the note",
    )
    parser.add_argument(
        "--reporter",
        default="RWA",
        help="Reporter name or RWA group (default: RWA)",
    )
    parser.add_argument(
        "--html",
        action="store_true",
        help="Render --list output as HTML instead of JSON",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.add:
        if args.ward is None:
            parser.error("--add requires --ward")
        if not args.category:
            parser.error("--add requires --category")
        if not args.note_text:
            parser.error("--add requires --note")
        record = add_note(
            db_path=args.db_path,
            ward_no=args.ward,
            category=args.category,
            note_text=args.note_text,
            stop_id=args.stop_id,
            reporter=args.reporter,
        )
        print(json.dumps(record, indent=2))
        return 0

    if args.list:
        notes = list_notes(db_path=args.db_path, ward_no=args.ward)
        if args.html:
            print(render_notes_html(notes))
        else:
            print(json.dumps(notes, indent=2))
        return 0

    if args.delete:
        deleted = delete_note(db_path=args.db_path, note_id=args.delete)
        print(json.dumps({"note_id": args.delete, "deleted": deleted}, indent=2))
        return 0 if deleted else 1

    parser.error("One of --add, --list, or --delete is required")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
