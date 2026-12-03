"""Lab-only GTFS-RT scheduled-vs-observed snapshot archiver.

Archives periodic GTFS-RT JSON snapshots (``trip_updates`` and/or
``vehicle_positions``) from an explicitly provided authorized feed URL
(``--url``) or local JSON fixture (``--input-json``) into DuckDB table
``gtfs_rt_observations``, strictly tagged
``source_key="chennai_gtfs_rt_snapshots"`` and
``observation_kind="observed_lab_snapshot"``.

Fails closed whenever neither an authorized URL nor a local fixture is
supplied — ASTER Lab never fabricates live transit observations.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any
from urllib.parse import urlparse
from urllib.request import Request, urlopen
import uuid

import duckdb

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_DB_PATH = ROOT / "data" / "lab" / "aster_chennai_lab.duckdb"
SOURCE_KEY = "chennai_gtfs_rt_snapshots"
OBSERVATION_KIND = "observed_lab_snapshot"
COMPARISON_BASELINE = "static_gtfs_schedule"
LATE_THRESHOLD_SECONDS = 300.0
RECLAIM_MTC_TRIP_UPDATES_URL = "https://maps.reclaim.city/mapsv2/rt/trip_updates.json"
RECLAIM_MTC_VEHICLE_POSITIONS_URL = "https://maps.reclaim.city/mapsv2/rt/vehicle_positions.json"


def init_rt_table(con: duckdb.DuckDBPyConnection) -> None:
    """Create the ``gtfs_rt_observations`` table if it does not already exist."""
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS gtfs_rt_observations (
            observation_id VARCHAR PRIMARY KEY,
            source_key VARCHAR NOT NULL,
            observation_kind VARCHAR NOT NULL,
            record_type VARCHAR NOT NULL,
            captured_at_utc VARCHAR NOT NULL,
            feed_timestamp_utc VARCHAR,
            trip_id VARCHAR,
            route_id VARCHAR,
            stop_id VARCHAR,
            vehicle_id VARCHAR,
            delay_seconds DOUBLE,
            latitude DOUBLE,
            longitude DOUBLE,
            speed_mps DOUBLE,
            bearing DOUBLE,
            source_ref VARCHAR NOT NULL,
            payload_sha256 VARCHAR NOT NULL
        )
        """
    )
    con.execute("ALTER TABLE gtfs_rt_observations ADD COLUMN IF NOT EXISTS speed_mps DOUBLE")
    con.execute("ALTER TABLE gtfs_rt_observations ADD COLUMN IF NOT EXISTS bearing DOUBLE")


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


def _coerce_float(value: Any) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _coerce_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _normalize_timestamp(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return datetime.fromtimestamp(float(text), tz=timezone.utc).isoformat()
    return text


def _extract_trip_update_rows(
    item: dict[str, Any],
    default_feed_ts: str | None,
) -> list[dict[str, Any]]:
    trip_obj = item.get("trip") if isinstance(item.get("trip"), dict) else {}
    vehicle_obj = item.get("vehicle") if isinstance(item.get("vehicle"), dict) else {}

    trip_id = _coerce_str(
        item.get("trip_id")
        or item.get("tripId")
        or trip_obj.get("trip_id")
        or trip_obj.get("tripId")
    )
    route_id = _coerce_str(
        item.get("route_id")
        or item.get("routeId")
        or trip_obj.get("route_id")
        or trip_obj.get("routeId")
    )
    vehicle_id = _coerce_str(
        item.get("vehicle_id")
        or item.get("vehicleId")
        or vehicle_obj.get("id")
        or vehicle_obj.get("label")
    )
    feed_ts = _normalize_timestamp(
        item.get("observed_at_utc") or item.get("timestamp") or default_feed_ts
    )

    stop_time_updates = (
        item.get("stop_time_update")
        if item.get("stop_time_update") is not None
        else item.get("stopTimeUpdate")
    )
    if isinstance(stop_time_updates, list) and stop_time_updates:
        rows: list[dict[str, Any]] = []
        for stu in stop_time_updates:
            if not isinstance(stu, dict):
                continue
            arrival = stu.get("arrival") if isinstance(stu.get("arrival"), dict) else {}
            departure = stu.get("departure") if isinstance(stu.get("departure"), dict) else {}
            delay = _coerce_float(
                stu.get("delay_seconds")
                if "delay_seconds" in stu
                else stu.get("delay")
                if "delay" in stu
                else arrival.get("delay")
                if "delay" in arrival
                else departure.get("delay")
            )
            rows.append(
                {
                    "record_type": "trip_update",
                    "feed_timestamp_utc": feed_ts,
                    "trip_id": trip_id,
                    "route_id": route_id,
                    "stop_id": _coerce_str(stu.get("stop_id") or stu.get("stopId")),
                    "vehicle_id": vehicle_id,
                    "delay_seconds": delay,
                    "latitude": None,
                    "longitude": None,
                    "speed_mps": None,
                    "bearing": None,
                }
            )
        if rows:
            return rows

    delay = _coerce_float(
        item.get("delay_seconds")
        if "delay_seconds" in item
        else item.get("delay")
    )
    return [
        {
            "record_type": "trip_update",
            "feed_timestamp_utc": feed_ts,
            "trip_id": trip_id,
            "route_id": route_id,
            "stop_id": _coerce_str(item.get("stop_id") or item.get("stopId")),
            "vehicle_id": vehicle_id,
            "delay_seconds": delay,
            "latitude": None,
            "longitude": None,
            "speed_mps": None,
            "bearing": None,
        }
    ]


def _extract_vehicle_position_row(
    item: dict[str, Any],
    default_feed_ts: str | None,
) -> dict[str, Any]:
    trip_obj = item.get("trip") if isinstance(item.get("trip"), dict) else {}
    vehicle_obj = item.get("vehicle") if isinstance(item.get("vehicle"), dict) else {}
    pos_obj = item.get("position") if isinstance(item.get("position"), dict) else {}

    lat = _coerce_float(
        item.get("latitude")
        if "latitude" in item
        else item.get("lat")
        if "lat" in item
        else pos_obj.get("latitude")
    )
    lon = _coerce_float(
        item.get("longitude")
        if "longitude" in item
        else item.get("lon")
        if "lon" in item
        else item.get("lng")
        if "lng" in item
        else pos_obj.get("longitude")
    )
    delay = _coerce_float(
        item.get("delay_seconds")
        if "delay_seconds" in item
        else item.get("delay")
    )
    speed_mps = _coerce_float(
        item.get("speed_mps")
        if "speed_mps" in item
        else item.get("speed")
        if "speed" in item
        else pos_obj.get("speed")
    )
    if speed_mps is None and "speed_kmh" in item:
        kmh = _coerce_float(item.get("speed_kmh"))
        speed_mps = (kmh / 3.6) if kmh is not None else None
    bearing = _coerce_float(
        item.get("bearing") if "bearing" in item else pos_obj.get("bearing")
    )
    return {
        "record_type": "vehicle_position",
        "feed_timestamp_utc": _normalize_timestamp(
            item.get("observed_at_utc") or item.get("timestamp") or default_feed_ts
        ),
        "trip_id": _coerce_str(
            item.get("trip_id")
            or item.get("tripId")
            or trip_obj.get("trip_id")
            or trip_obj.get("tripId")
        ),
        "route_id": _coerce_str(
            item.get("route_id")
            or item.get("routeId")
            or trip_obj.get("route_id")
            or trip_obj.get("routeId")
        ),
        "stop_id": _coerce_str(item.get("stop_id") or item.get("stopId")),
        "vehicle_id": _coerce_str(
            item.get("vehicle_id")
            or item.get("vehicleId")
            or vehicle_obj.get("id")
            or vehicle_obj.get("label")
        ),
        "delay_seconds": delay,
        "latitude": lat,
        "longitude": lon,
        "speed_mps": speed_mps,
        "bearing": bearing,
    }


def parse_gtfs_rt_payload(payload: Any) -> list[dict[str, Any]]:
    """Parse a GTFS-RT JSON payload into normalized observation dictionaries."""
    if not isinstance(payload, dict):
        raise ValueError(
            "GTFS-RT payload must be a JSON object containing 'trip_updates' and/or 'vehicle_positions'"
        )

    header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
    default_feed_ts = _normalize_timestamp(
        payload.get("feed_timestamp_utc")
        or payload.get("timestamp")
        or header.get("timestamp")
    )

    trip_updates = payload.get("trip_updates")
    vehicle_positions = payload.get("vehicle_positions")
    entities = payload.get("entity")

    if trip_updates is None and vehicle_positions is None and entities is None:
        raise ValueError(
            "GTFS-RT payload must contain 'trip_updates', 'vehicle_positions', or GTFS-RT 'entity' list"
        )

    rows: list[dict[str, Any]] = []

    if trip_updates is not None:
        if not isinstance(trip_updates, list):
            raise ValueError("'trip_updates' must be a JSON array")
        for item in trip_updates:
            if not isinstance(item, dict):
                raise ValueError("Each item in 'trip_updates' must be a JSON object")
            rows.extend(_extract_trip_update_rows(item, default_feed_ts))

    if vehicle_positions is not None:
        if not isinstance(vehicle_positions, list):
            raise ValueError("'vehicle_positions' must be a JSON array")
        for item in vehicle_positions:
            if not isinstance(item, dict):
                raise ValueError("Each item in 'vehicle_positions' must be a JSON object")
            rows.append(_extract_vehicle_position_row(item, default_feed_ts))

    if entities is not None:
        if not isinstance(entities, list):
            raise ValueError("'entity' must be a JSON array")
        for entity in entities:
            if not isinstance(entity, dict):
                continue
            tu_item = (
                entity.get("trip_update")
                if isinstance(entity.get("trip_update"), dict)
                else entity.get("tripUpdate")
            )
            if isinstance(tu_item, dict):
                rows.extend(_extract_trip_update_rows(tu_item, default_feed_ts))
            if isinstance(entity.get("vehicle"), dict):
                rows.append(_extract_vehicle_position_row(entity["vehicle"], default_feed_ts))

    return rows


def _load_payload_bytes(
    *,
    url: str | None,
    input_json: Path | str | None,
    timeout_seconds: float,
) -> tuple[bytes, str]:
    has_url = bool(url and str(url).strip())
    has_input = bool(input_json and str(input_json).strip())

    if not has_url and not has_input:
        raise ValueError(
            "Fail-closed: provide an authorized GTFS-RT --url or a local --input-json fixture. "
            "ASTER Lab never fabricates live GTFS-RT observations."
        )
    if has_url and has_input:
        raise ValueError("Provide either --url or --input-json, not both.")

    if has_url:
        cleaned_url = str(url).strip()
        parsed = urlparse(cleaned_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(
                f"Invalid GTFS-RT feed URL (must be http/https with host): {cleaned_url!r}"
            )
        req = Request(
            cleaned_url,
            headers={
                "Accept": "application/json",
                "User-Agent": "ASTER-Lab-Chennai-GTFS-RT-Poller/0.1",
            },
        )
        with urlopen(req, timeout=timeout_seconds) as resp:
            raw_bytes = resp.read()
        return raw_bytes, cleaned_url

    fixture_path = Path(str(input_json))
    if not fixture_path.exists():
        raise FileNotFoundError(f"GTFS-RT JSON fixture not found: {fixture_path}")
    return fixture_path.read_bytes(), str(fixture_path)


def ingest_gtfs_rt_snapshot(
    db_path: Path | str,
    *,
    url: str | None = None,
    input_json: Path | str | None = None,
    timeout_seconds: float = 15.0,
) -> dict[str, Any]:
    """Ingest a GTFS-RT JSON snapshot from ``url`` or ``input_json`` into DuckDB.

    Fails closed if neither source is provided. All persisted rows are tagged
    ``source_key="chennai_gtfs_rt_snapshots"`` and
    ``observation_kind="observed_lab_snapshot"``.
    """
    raw_bytes, source_ref = _load_payload_bytes(
        url=url,
        input_json=input_json,
        timeout_seconds=timeout_seconds,
    )
    payload_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON in GTFS-RT snapshot ({source_ref}): {exc}") from exc

    parsed_rows = parse_gtfs_rt_payload(payload)
    captured_at_utc = datetime.now(timezone.utc).isoformat()

    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    trip_updates_count = 0
    vehicle_positions_count = 0

    con = duckdb.connect(str(target))
    try:
        init_rt_table(con)
        for row in parsed_rows:
            if row["record_type"] == "trip_update":
                trip_updates_count += 1
            elif row["record_type"] == "vehicle_position":
                vehicle_positions_count += 1

            obs_id = f"rt-{uuid.uuid4().hex[:12]}"
            con.execute(
                """
                INSERT INTO gtfs_rt_observations (
                    observation_id, source_key, observation_kind, record_type,
                    captured_at_utc, feed_timestamp_utc,
                    trip_id, route_id, stop_id, vehicle_id,
                    delay_seconds, latitude, longitude, speed_mps, bearing,
                    source_ref, payload_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    obs_id,
                    SOURCE_KEY,
                    OBSERVATION_KIND,
                    row["record_type"],
                    captured_at_utc,
                    row["feed_timestamp_utc"],
                    row["trip_id"],
                    row["route_id"],
                    row["stop_id"],
                    row["vehicle_id"],
                    row["delay_seconds"],
                    row["latitude"],
                    row["longitude"],
                    row.get("speed_mps"),
                    row.get("bearing"),
                    source_ref,
                    payload_sha256,
                ],
            )
    finally:
        con.close()

    return {
        "source_key": SOURCE_KEY,
        "observation_kind": OBSERVATION_KIND,
        "comparison_baseline": COMPARISON_BASELINE,
        "edition": "lab",
        "source_ref": source_ref,
        "payload_sha256": payload_sha256,
        "captured_at_utc": captured_at_utc,
        "inserted_count": len(parsed_rows),
        "trip_updates_count": trip_updates_count,
        "vehicle_positions_count": vehicle_positions_count,
    }


def summarize_rt_delays(
    db_path: Path | str,
    late_threshold_seconds: float = LATE_THRESHOLD_SECONDS,
) -> dict[str, Any]:
    """Summarize observed GTFS-RT delays from DuckDB.

    Clearly labels all metrics as ``observed_lab_snapshot`` compared against
    ``static_gtfs_schedule`` so observed Lab snapshots are never conflated
    with static scheduled GTFS metrics.
    """
    base_summary: dict[str, Any] = {
        "source_key": SOURCE_KEY,
        "observation_kind": OBSERVATION_KIND,
        "comparison_baseline": COMPARISON_BASELINE,
        "edition": "lab",
        "disclosure": (
            "Observed ASTER Lab GTFS-RT snapshot metrics (observed_lab_snapshot) "
            "compared against static GTFS schedules; strictly Lab-only and excluded "
            "from Public builds."
        ),
        "observed_count": 0,
        "trip_update_count": 0,
        "vehicle_position_count": 0,
        "delay_sample_count": 0,
        "median_delay_seconds": None,
        "p90_delay_seconds": None,
        "late_threshold_seconds": float(late_threshold_seconds),
        "late_count": 0,
        "late_share": None,
        "late_share_pct": None,
    }

    target = Path(db_path)
    if not target.exists():
        return base_summary

    con = duckdb.connect(str(target), read_only=True)
    try:
        if not _table_exists(con, "gtfs_rt_observations"):
            return base_summary

        counts_row = con.execute(
            """
            SELECT
                COUNT(*) AS observed_count,
                SUM(CASE WHEN record_type = 'trip_update' THEN 1 ELSE 0 END) AS trip_update_count,
                SUM(CASE WHEN record_type = 'vehicle_position' THEN 1 ELSE 0 END) AS vehicle_position_count
            FROM gtfs_rt_observations
            WHERE source_key = ?
            """,
            [SOURCE_KEY],
        ).fetchone()

        observed_count = int(counts_row[0] or 0) if counts_row else 0
        trip_update_count = int(counts_row[1] or 0) if counts_row else 0
        vehicle_position_count = int(counts_row[2] or 0) if counts_row else 0

        delay_row = con.execute(
            """
            SELECT
                COUNT(*) AS delay_sample_count,
                quantile_cont(delay_seconds, 0.5) AS median_delay_seconds,
                quantile_cont(delay_seconds, 0.9) AS p90_delay_seconds,
                SUM(CASE WHEN delay_seconds > ? THEN 1 ELSE 0 END) AS late_count
            FROM gtfs_rt_observations
            WHERE source_key = ? AND delay_seconds IS NOT NULL
            """,
            [float(late_threshold_seconds), SOURCE_KEY],
        ).fetchone()
    finally:
        con.close()

    delay_sample_count = int(delay_row[0] or 0) if delay_row else 0
    late_count = int(delay_row[3] or 0) if delay_row else 0

    if delay_sample_count > 0 and delay_row is not None:
        median_delay = round(float(delay_row[1]), 2)
        p90_delay = round(float(delay_row[2]), 2)
        late_share = round(late_count / delay_sample_count, 4)
        late_share_pct = round(100.0 * late_count / delay_sample_count, 2)
    else:
        median_delay = None
        p90_delay = None
        late_share = None
        late_share_pct = None

    base_summary.update(
        {
            "observed_count": observed_count,
            "trip_update_count": trip_update_count,
            "vehicle_position_count": vehicle_position_count,
            "delay_sample_count": delay_sample_count,
            "median_delay_seconds": median_delay,
            "p90_delay_seconds": p90_delay,
            "late_count": late_count,
            "late_share": late_share,
            "late_share_pct": late_share_pct,
        }
    )
    return base_summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Lab-only GTFS-RT snapshot archiver (chennai_gtfs_rt_snapshots). "
            "Fails closed unless --url, --input-json, or --summarize is supplied."
        )
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="Path to ASTER Lab DuckDB database",
    )
    parser.add_argument(
        "--url",
        default=None,
        help="Authorized GTFS-RT JSON feed URL (http/https)",
    )
    parser.add_argument(
        "--reclaim-mtc",
        action="store_true",
        help="Poll Reclaim City's open MTC GTFS-RT trip_updates.json feed (explicit opt-in)",
    )
    parser.add_argument(
        "--input-json",
        type=Path,
        default=None,
        help="Path to a local GTFS-RT JSON fixture",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="HTTP fetch timeout in seconds for --url (default: 15.0)",
    )
    parser.add_argument(
        "--summarize",
        action="store_true",
        help="Summarize stored GTFS-RT delay observations without ingesting",
    )
    parser.add_argument(
        "--watch-interval",
        type=float,
        default=0.0,
        help="Optional polling interval in seconds for continuous live tracking (0 = single run)",
    )
    parser.add_argument(
        "--max-polls",
        type=int,
        default=0,
        help="Maximum poll iterations when --watch-interval > 0 (0 = unlimited)",
    )
    return parser


def run_watch_loop(
    db_path: Path | str,
    url: str | None = None,
    input_json: Path | str | None = None,
    timeout_seconds: float = 15.0,
    interval_seconds: float = 30.0,
    max_polls: int = 1,
) -> list[dict[str, Any]]:
    """Poll GTFS-RT repeatedly into DuckDB at ``interval_seconds`` intervals."""
    import time

    history: list[dict[str, Any]] = []
    polls = 0
    while True:
        polls += 1
        rec = ingest_gtfs_rt_snapshot(
            db_path=db_path,
            url=url,
            input_json=input_json,
            timeout_seconds=timeout_seconds,
        )
        history.append(rec)
        if max_polls > 0 and polls >= max_polls:
            break
        if interval_seconds <= 0:
            break
        time.sleep(interval_seconds)
    return history


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    effective_url = args.url or (RECLAIM_MTC_TRIP_UPDATES_URL if args.reclaim_mtc else None)
    has_ingest_source = bool(effective_url) or args.input_json is not None
    if not has_ingest_source and not args.summarize:
        parser.error(
            "Fail-closed: must provide --url, --reclaim-mtc, or --input-json (or --summarize to inspect existing Lab snapshots). "
            "Never fabricates live GTFS-RT observations."
        )

    output: dict[str, Any] = {}
    if has_ingest_source:
        try:
            if args.watch_interval and args.watch_interval > 0:
                receipts = run_watch_loop(
                    db_path=args.db_path,
                    url=effective_url,
                    input_json=args.input_json,
                    timeout_seconds=args.timeout,
                    interval_seconds=args.watch_interval,
                    max_polls=args.max_polls,
                )
                output["ingestion"] = receipts[-1] if receipts else {}
                output["polls_completed"] = len(receipts)
            else:
                receipt = ingest_gtfs_rt_snapshot(
                    db_path=args.db_path,
                    url=effective_url,
                    input_json=args.input_json,
                    timeout_seconds=args.timeout,
                )
                output["ingestion"] = receipt
        except (ValueError, FileNotFoundError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2

    output["summary"] = summarize_rt_delays(args.db_path)
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
