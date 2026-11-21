"""Phase 1 GTFS acquisition & qualification adapter for ASTER Chennai.

Downloads Chennai Unified Static GTFS into gitignored ``data/raw/gtfs/``,
records a SHA-256 receipt, quarantines malformed ``service_id`` rows, audits
expired calendar windows and missing ``stop_times``, separates SRR vs MRTS
routes, and emits source-scoped normalized records into ``data/qualified/``.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import asdict
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import re
import sys
import urllib.request
import zipfile
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.contracts import (
    ExclusionEntry,
    SourceReceipt,
    load_city_config,
    sha256_file,
    validate_source_scoped_record,
)

SOURCE_KEY = "chennai_unified_gtfs"
SAFE_SERVICE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def is_malformed_service_id(service_id: str) -> tuple[bool, str]:
    """Return (is_malformed, reason) for a GTFS service_id."""
    if not service_id:
        return True, "empty_service_id"
    if service_id != service_id.strip():
        return True, "leading_or_trailing_whitespace"
    lowered = service_id.lower()
    if "<script" in lowered or "</" in lowered or "'" in service_id or '"' in service_id:
        return True, "xss_or_html_injection_pattern"
    if "test" in lowered:
        return True, "test_service_id"
    if not SAFE_SERVICE_ID_RE.match(service_id):
        return True, "non_alphanumeric_characters"
    return False, ""


def parse_gtfs_time_seconds(time_str: str) -> int | None:
    """Parse HH:MM:SS (allowing >=24h GTFS times) into seconds since service day start."""
    raw = (time_str or "").strip()
    if not raw:
        return None
    parts = raw.split(":")
    if len(parts) != 3:
        return None
    try:
        hours, minutes, seconds = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None
    if minutes < 0 or minutes >= 60 or seconds < 0 or seconds >= 60 or hours < 0:
        return None
    return hours * 3600 + minutes * 60 + seconds


def classify_operator(route_row: dict[str, str]) -> tuple[str, str, str]:
    """Classify (operator_id, mode, lifecycle) from route_id, agency_id, and names."""
    route_id = (route_row.get("route_id") or "").strip()
    agency_id = (route_row.get("agency_id") or "").strip()
    long_name = (route_row.get("route_long_name") or "").upper()
    short_name = (route_row.get("route_short_name") or "").upper()

    if route_id.startswith("CMRL2-"):
        return "CMRL_P2", "metro", "planned_under_construction"
    if route_id.startswith("CMRL-") or agency_id == "CMRL":
        return "CMRL_P1", "metro", "operating"
    if route_id.startswith("MRTS-") or "MRTS" in long_name or "MRTS" in short_name:
        return "MRTS", "elevated_rail", "operating"
    if route_id.startswith("SRR-") or agency_id == "SR":
        return "SRR", "suburban_rail", "operating"
    if route_id.startswith("MTC-") or agency_id == "69":
        return "MTC", "bus", "operating"
    return "UNKNOWN", "unknown", "operating"


def download_if_needed(url: str, dest: Path, force: bool = False) -> None:
    """Download ``url`` to ``dest`` unless already present and ``force`` is False."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not force:
        return
    req = urllib.request.Request(url, headers={"User-Agent": "aster-chennai/0.1"})
    with urllib.request.urlopen(req, timeout=60) as resp, dest.open("wb") as out:
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            out.write(chunk)


def qualify_gtfs(
    zip_path: Path,
    city_config_path: Path,
    sources_path: Path,
    out_dir: Path,
    upstream_url: str | None = None,
) -> dict[str, Any]:
    """Audit, quarantine, and normalize Chennai Unified Static GTFS."""
    cfg = load_city_config(city_config_path)
    sources_doc = json.loads(sources_path.read_text(encoding="utf-8"))
    source_meta = next(s for s in sources_doc["sources"] if s["source_key"] == SOURCE_KEY)
    url = upstream_url or source_meta["candidate_urls"][0]

    file_sha256 = sha256_file(zip_path)
    byte_size = zip_path.stat().st_size
    retrieved_at = datetime.now(timezone.utc).isoformat()

    exclusions: list[ExclusionEntry] = []
    quarantined_service_ids: dict[str, str] = {}
    valid_calendars: dict[str, dict[str, Any]] = {}
    expired_calendars: list[dict[str, Any]] = []
    today_yyyymmdd = datetime.now(timezone.utc).strftime("%Y%m%d")

    out_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        def read_csv(name: str) -> list[dict[str, str]]:
            if name not in zf.namelist():
                return []
            with zf.open(name) as raw_f:
                wrapper = io.TextIOWrapper(raw_f, encoding="utf-8-sig", errors="replace")
                return list(csv.DictReader(wrapper))

        # 1. Audit calendar.txt & quarantine malformed service_ids
        calendar_rows = read_csv("calendar.txt")
        for row in calendar_rows:
            sid = row.get("service_id", "")
            malformed, reason = is_malformed_service_id(sid)
            if malformed:
                quarantined_service_ids[sid] = reason
                exclusions.append(
                    ExclusionEntry(
                        source_key=SOURCE_KEY,
                        source_record_id=repr(sid),
                        reason_code=f"malformed_service_id:{reason}",
                        detail=f"Quarantined calendar.txt row with service_id={sid!r}",
                    )
                )
                continue

            start_date = (row.get("start_date") or "").strip()
            end_date = (row.get("end_date") or "").strip()
            is_expired = bool(end_date and end_date < today_yyyymmdd)
            cal_entry = {
                "service_id": sid,
                "monday": int(row.get("monday", "0") or 0),
                "tuesday": int(row.get("tuesday", "0") or 0),
                "wednesday": int(row.get("wednesday", "0") or 0),
                "thursday": int(row.get("thursday", "0") or 0),
                "friday": int(row.get("friday", "0") or 0),
                "saturday": int(row.get("saturday", "0") or 0),
                "sunday": int(row.get("sunday", "0") or 0),
                "start_date": start_date,
                "end_date": end_date,
                "is_expired_against_utc_today": is_expired,
            }
            valid_calendars[sid] = cal_entry
            if is_expired:
                expired_calendars.append(cal_entry)

        # Audit calendar_dates.txt
        for row in read_csv("calendar_dates.txt"):
            sid = row.get("service_id", "")
            malformed, reason = is_malformed_service_id(sid)
            if malformed or sid in quarantined_service_ids:
                exclusions.append(
                    ExclusionEntry(
                        source_key=SOURCE_KEY,
                        source_record_id=repr(sid),
                        reason_code=f"malformed_service_id:{reason or 'quarantined'}",
                        detail=f"Quarantined calendar_dates.txt row on {row.get('date')}",
                    )
                )

        # 2. Audit routes.txt (SRR vs MRTS separation, missing agency_id)
        routes_by_id: dict[str, dict[str, Any]] = {}
        missing_agency_routes = 0
        operator_route_counts: Counter[str] = Counter()
        for row in read_csv("routes.txt"):
            rid = (row.get("route_id") or "").strip()
            if not (row.get("agency_id") or "").strip():
                missing_agency_routes += 1
            op_id, mode, lifecycle = classify_operator(row)
            operator_route_counts[op_id] += 1
            routes_by_id[rid] = {
                "route_id": rid,
                "route_short_name": (row.get("route_short_name") or "").strip(),
                "route_long_name": (row.get("route_long_name") or "").strip(),
                "route_type": (row.get("route_type") or "").strip(),
                "agency_id": (row.get("agency_id") or "").strip(),
                "operator_id": op_id,
                "mode": mode,
                "lifecycle": lifecycle,
            }

        # 3. Audit stops.txt
        stops_by_id: dict[str, dict[str, Any]] = {}
        invalid_stop_count = 0
        for row in read_csv("stops.txt"):
            stop_id = (row.get("stop_id") or "").strip()
            try:
                lat = float(row.get("stop_lat", ""))
                lon = float(row.get("stop_lon", ""))
            except ValueError:
                invalid_stop_count += 1
                exclusions.append(
                    ExclusionEntry(
                        source_key=SOURCE_KEY,
                        source_record_id=stop_id or "<empty>",
                        reason_code="invalid_coordinates",
                        detail=f"Non-numeric lat/lon: {row.get('stop_lat')}, {row.get('stop_lon')}",
                    )
                )
                continue

            if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0) or (lat == 0.0 and lon == 0.0):
                invalid_stop_count += 1
                exclusions.append(
                    ExclusionEntry(
                        source_key=SOURCE_KEY,
                        source_record_id=stop_id,
                        reason_code="invalid_coordinates",
                        detail=f"Out-of-range or null-island coordinates: ({lat}, {lon})",
                    )
                )
                continue

            op_prefix = stop_id.split("-")[0] if "-" in stop_id else ""
            op_id = {
                "MTC": "MTC",
                "CMRL": "CMRL_P1",
                "SRR": "SRR",
                "MRTS": "MRTS",
            }.get(op_prefix, "UNKNOWN")
            record = {
                "jurisdiction_id": "in-tn-gcc",
                "source_key": SOURCE_KEY,
                "source_record_id": stop_id,
                "record_kind": "transit_stop",
                "source_scope": source_meta["scope"],
                "original_status": "operating",
                "geometry_provenance": "EPSG:4326",
                "stop_id": stop_id,
                "stop_name": (row.get("stop_name") or "").strip(),
                "stop_lat": lat,
                "stop_lon": lon,
                "operator_id": op_id,
            }
            validate_source_scoped_record(record)
            stops_by_id[stop_id] = record

        # 4. Audit trips.txt
        trips_by_id: dict[str, dict[str, str]] = {}
        quarantined_trips = 0
        for row in read_csv("trips.txt"):
            tid = (row.get("trip_id") or "").strip()
            sid = row.get("service_id", "")
            malformed, reason = is_malformed_service_id(sid)
            if malformed or sid in quarantined_service_ids or sid not in valid_calendars:
                quarantined_trips += 1
                exclusions.append(
                    ExclusionEntry(
                        source_key=SOURCE_KEY,
                        source_record_id=tid or repr(sid),
                        reason_code=f"quarantined_trip_service_id:{reason or 'unknown_service_id'}",
                        detail=f"Trip {tid} references excluded service_id={sid!r}",
                    )
                )
                continue
            trips_by_id[tid] = {
                "trip_id": tid,
                "route_id": (row.get("route_id") or "").strip(),
                "service_id": sid,
            }

        # 5. Stream stop_times.txt and build qualified departures CSV
        departures_csv = out_dir / "gtfs_stop_departures.csv"
        trip_stop_counts: Counter[str] = Counter()
        accepted_departures = 0
        excluded_departures = 0

        with zf.open("stop_times.txt") as raw_st, departures_csv.open(
            "w", newline="", encoding="utf-8"
        ) as out_f:
            reader = csv.DictReader(
                io.TextIOWrapper(raw_st, encoding="utf-8-sig", errors="replace")
            )
            writer = csv.writer(out_f)
            writer.writerow(
                [
                    "stop_id",
                    "trip_id",
                    "route_id",
                    "service_id",
                    "operator_id",
                    "mode",
                    "lifecycle",
                    "departure_seconds",
                ]
            )
            for row in reader:
                tid = (row.get("trip_id") or "").strip()
                stop_id = (row.get("stop_id") or "").strip()
                trip = trips_by_id.get(tid)
                if trip is None or stop_id not in stops_by_id:
                    excluded_departures += 1
                    continue
                dep_sec = parse_gtfs_time_seconds(row.get("departure_time") or row.get("arrival_time") or "")
                if dep_sec is None:
                    excluded_departures += 1
                    continue
                route = routes_by_id.get(trip["route_id"], {})
                trip_stop_counts[tid] += 1
                writer.writerow(
                    [
                        stop_id,
                        tid,
                        trip["route_id"],
                        trip["service_id"],
                        route.get("operator_id", "UNKNOWN"),
                        route.get("mode", "unknown"),
                        route.get("lifecycle", "operating"),
                        dep_sec,
                    ]
                )
                accepted_departures += 1

        trips_without_stop_times = sum(1 for tid in trips_by_id if trip_stop_counts[tid] == 0)
        if trips_without_stop_times:
            exclusions.append(
                ExclusionEntry(
                    source_key=SOURCE_KEY,
                    source_record_id="trips_missing_stop_times",
                    reason_code="missing_stop_times",
                    detail=f"{trips_without_stop_times} accepted trips have 0 rows in stop_times.txt",
                )
            )

    # Write normalized outputs
    (out_dir / "gtfs_stops.json").write_text(
        json.dumps(list(stops_by_id.values()), ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / "gtfs_routes.json").write_text(
        json.dumps(list(routes_by_id.values()), ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / "gtfs_calendar.json").write_text(
        json.dumps(list(valid_calendars.values()), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (out_dir / "gtfs_exclusions.json").write_text(
        json.dumps([asdict(e) for e in exclusions], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    total_input = len(calendar_rows) + len(stops_by_id) + invalid_stop_count + len(trips_by_id) + quarantined_trips
    receipt = SourceReceipt(
        source_key=SOURCE_KEY,
        retrieved_at_utc=retrieved_at,
        sha256=file_sha256,
        byte_size=byte_size,
        upstream_url=url,
        licence=source_meta["licence"],
        row_count_input=total_input,
        row_count_accepted=len(valid_calendars) + len(stops_by_id) + len(trips_by_id),
        row_count_excluded=len(quarantined_service_ids) + invalid_stop_count + quarantined_trips,
    )
    audit_report = {
        "receipt": asdict(receipt),
        "city_id": cfg.city_id,
        "quarantined_service_ids": quarantined_service_ids,
        "expired_calendars": expired_calendars,
        "missing_agency_id_routes": missing_agency_routes,
        "operator_route_counts": dict(operator_route_counts),
        "stops_accepted": len(stops_by_id),
        "stops_invalid": invalid_stop_count,
        "trips_accepted": len(trips_by_id),
        "trips_quarantined": quarantined_trips,
        "trips_without_stop_times": trips_without_stop_times,
        "stop_departures_accepted": accepted_departures,
        "stop_departures_excluded": excluded_departures,
        "exclusion_count": len(exclusions),
    }
    (out_dir / "gtfs_receipt.json").write_text(
        json.dumps(audit_report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return audit_report


def main() -> None:
    parser = argparse.ArgumentParser(description="Acquire and qualify Chennai Unified GTFS")
    parser.add_argument("--raw-zip", type=Path, default=ROOT / "data" / "raw" / "gtfs" / "chennai-unified-gtfs.zip")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data" / "qualified")
    parser.add_argument("--force-download", action="store_true")
    parser.add_argument("--skip-download", action="store_true")
    args = parser.parse_args()

    sources_path = ROOT / "cities" / "chennai" / "sources.json"
    city_config_path = ROOT / "cities" / "chennai" / "city.config.json"
    sources_doc = json.loads(sources_path.read_text(encoding="utf-8"))
    source_meta = next(s for s in sources_doc["sources"] if s["source_key"] == SOURCE_KEY)
    url = source_meta["candidate_urls"][0]

    if not args.skip_download:
        download_if_needed(url, args.raw_zip, force=args.force_download)

    report = qualify_gtfs(args.raw_zip, city_config_path, sources_path, args.out_dir, upstream_url=url)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
