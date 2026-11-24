"""Transit timetable search engine by bus/train number, route name, or area/stop.

Builds indexed DuckDB tables ``routes_catalog`` and ``stop_route_timetables``
from ``gtfs_stops.json``, ``gtfs_routes.json``, ``gtfs_calendar.json``,
``gtfs_stop_departures.csv``, and optional ``cmrl_official_departures.csv``,
and supports fast queries by:
  - Bus / train number (e.g. ``29A``, ``21G``, ``570``, ``SWN-SAP``)
  - Route name / corridor (e.g. ``Anna Square``, ``Wimco Nagar - Airport``)
  - Area / stop name in English or Tamil (e.g. ``Adyar``, ``Guindy``, ``வேளச்சேரி``)
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

CHENNAI_TZ = ZoneInfo("Asia/Kolkata")


def get_chennai_now(now_dt: datetime | None = None) -> tuple[int, str, str]:
    """Return (seconds_since_midnight_ist, 'HH:MM IST', day_type) for Chennai."""
    dt = (now_dt or datetime.now(timezone.utc)).astimezone(CHENNAI_TZ)
    sec = dt.hour * 3600 + dt.minute * 60 + dt.second
    wd = dt.weekday()
    day_t = "sunday" if wd == 6 else "saturday" if wd == 5 else "weekday"
    return sec, dt.strftime("%H:%M IST"), day_t


def _upcoming_from_secs(secs_list: list[int] | None, now_sec: int, count: int = 6) -> list[str]:
    if not secs_list:
        return []
    upcoming = []
    for t in secs_list:
        ts = int(t)
        if ts >= now_sec:
            wait_m = max(0, int(round((ts - now_sec) / 60.0)))
            upcoming.append(f"{_fmt_hhmm(ts)} ({'now' if wait_m == 0 else f'in {wait_m}m'})")
            if len(upcoming) >= count:
                break
    return upcoming

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_DB_PATH = ROOT / "data" / "lab" / "aster_chennai_lab.duckdb"
DEFAULT_QUALIFIED_DIR = ROOT / "data" / "qualified"
LOCALITIES_PATH = ROOT / "cities" / "chennai" / "localities.json"


def _fmt_hhmm(sec: int | float | None) -> str:
    if sec is None:
        return "—"
    s = int(sec)
    h = (s // 3600) % 24
    m = (s % 3600) // 60
    return f"{h:02d}:{m:02d}"


# Multimodal interchange & Indian Railways hub metadata
_METRO_INTERCHANGE_CODES = {
    "MAS", "MPK", "MPKT", "MS", "GDY", "STM", "TLM", "WST", "WCN", "SP", "MBM",
}
_METRO_INTERCHANGE_KEYWORDS = (
    "CENTRAL METRO",
    "EGMORE METRO",
    "GUINDY",
    "ST.THOMAS MOUNT",
    "ST. THOMAS MOUNT",
    "AIRPORT",
    "TIRUSULAM",
    "WASHERMENPET",
    "WASHERMANPET",
    "WIMCO NAGAR",
    "ALANDUR",
    "CMBT",
    "KOYAMBEDU",
    "SAIDAPET",
)
_LONG_DISTANCE_RAIL_CODES = {"MAS", "MS", "TBM", "CGL", "AJJ", "PER", "AVD", "TRL", "GPD", "SPE"}
_AIRPORT_CODES = {"TLM"}
_SUBURBAN_MRTS_HUB_CODES = {"MSB", "MSF", "MPK", "MPKT", "STM", "VLCY", "MTMY", "MAS"}

# Interchange clusters linking Suburban / MRTS / Metro / Bus hubs for 1-transfer journey planning
INTERCHANGE_CLUSTERS: list[dict[str, Any]] = [
    {
        "cluster_id": "central_park_beach",
        "hub_name": "Chennai Central / Park / Park Town Interchange",
        "ir_codes": {"MAS", "MPK", "MPKT"},
        "name_tokens": ("CENTRAL METRO", "CHENNAI CENTRAL", "CHENNAI PARK"),
        "transfer_minutes": 6,
    },
    {
        "cluster_id": "chennai_beach_fort",
        "hub_name": "Chennai Beach Jn. / Fort (Suburban ↔ MRTS)",
        "ir_codes": {"MSB", "MSF"},
        "name_tokens": ("CHENNAI BEACH", "CHENNAI FORT", "BROADWAY", "HIGH COURT"),
        "transfer_minutes": 4,
    },
    {
        "cluster_id": "guindy_alandur",
        "hub_name": "Guindy / Alandur Multimodal Hub",
        "ir_codes": {"GDY"},
        "name_tokens": ("GUINDY", "ALANDUR"),
        "transfer_minutes": 5,
    },
    {
        "cluster_id": "st_thomas_mount",
        "hub_name": "St. Thomas Mount Multimodal Hub",
        "ir_codes": {"STM"},
        "name_tokens": ("ST. THOMAS MOUNT", "ST.THOMAS MOUNT"),
        "transfer_minutes": 4,
    },
    {
        "cluster_id": "egmore",
        "hub_name": "Chennai Egmore (Suburban ↔ Metro ↔ IR)",
        "ir_codes": {"MS"},
        "name_tokens": ("CHENNAI EGMORE", "EGMORE METRO", "EGMORE"),
        "transfer_minutes": 5,
    },
    {
        "cluster_id": "airport_tirusulam",
        "hub_name": "Tirusulam / Chennai Airport (Suburban ↔ Metro ↔ MAA)",
        "ir_codes": {"TLM"},
        "name_tokens": ("TIRUSULAM", "AIRPORT"),
        "transfer_minutes": 6,
    },
    {
        "cluster_id": "washermanpet",
        "hub_name": "Washermanpet (Suburban ↔ Blue Line Metro)",
        "ir_codes": {"WST"},
        "name_tokens": ("WASHERMANPET", "WASHERMENPET"),
        "transfer_minutes": 5,
    },
    {
        "cluster_id": "wimco_nagar",
        "hub_name": "Wimco Nagar (North Line ↔ Blue Line Metro)",
        "ir_codes": {"WCN"},
        "name_tokens": ("WIMCO NAGAR",),
        "transfer_minutes": 5,
    },
    {
        "cluster_id": "tambaram",
        "hub_name": "Tambaram Transit Hub (South Line ↔ MTC)",
        "ir_codes": {"TBM"},
        "name_tokens": ("TAMBARAM",),
        "transfer_minutes": 5,
    },
    {
        "cluster_id": "velachery",
        "hub_name": "Velachery MRTS & Bus Hub",
        "ir_codes": {"VLCY"},
        "name_tokens": ("VELACHERY",),
        "transfer_minutes": 5,
    },
    {
        "cluster_id": "chengalpattu",
        "hub_name": "Chengalpattu Jn. (South Line ↔ South West Line)",
        "ir_codes": {"CGL"},
        "name_tokens": ("CHENGALPATTU",),
        "transfer_minutes": 5,
    },
    {
        "cluster_id": "arakkonam",
        "hub_name": "Arakkonam Jn. (West Line ↔ South West Line)",
        "ir_codes": {"AJJ"},
        "name_tokens": ("ARAKKONAM",),
        "transfer_minutes": 5,
    },
]


def extract_ir_station_code(stop_id: str) -> str | None:
    """Return official Indian Railways station code (e.g. TBM, MSB, VLCY) for SRR stops."""
    sid = (stop_id or "").strip()
    if not sid.startswith("SRR-"):
        return None
    raw = sid[4:].split("_")[0].strip().upper()
    return raw if raw and raw.isalpha() else None


def get_stop_metadata(stop_id: str, stop_name: str, operator_id: str = "") -> dict[str, Any]:
    """Return Indian Railways code and multimodal interchange badges for a stop."""
    ir_code = extract_ir_station_code(stop_id)
    up_name = (stop_name or "").upper()
    badges: list[dict[str, str]] = []

    if ir_code in _AIRPORT_CODES or "AIRPORT" in up_name:
        badges.append({"type": "airport", "label": "✈️ Airport (MAA)"})
    if ir_code in _METRO_INTERCHANGE_CODES or any(k in up_name for k in _METRO_INTERCHANGE_KEYWORDS):
        badges.append({"type": "metro", "label": "🚇 Metro Interchange"})
    if ir_code in _LONG_DISTANCE_RAIL_CODES or "CENTRAL" in up_name or "EGMORE" in up_name:
        badges.append({"type": "rail_hub", "label": "🚆 Long-Distance Rail"})
    if ir_code in _SUBURBAN_MRTS_HUB_CODES or "VELACHERY" in up_name or "BEACH" in up_name:
        badges.append({"type": "suburban_mrts", "label": "⇄ Suburban / MRTS Hub"})

    return {
        "ir_station_code": ir_code,
        "interchange_badges": badges,
    }


def _classify_srr_line(route_long_name: str) -> str | None:
    """Classify an SRR GTFS route_long_name (e.g. MSB-TBM, MSB-VLCY) into one of the 5 Railzi lines."""
    rl = (route_long_name or "").upper()
    if not rl:
        return None
    if "VLCY" in rl:
        return "SRR-LINE-MRTS"
    if "TMLP" in rl or "CJ" in rl or rl in ("AJJ-CGL", "CGL-AJJ"):
        return "SRR-LINE-SW"
    if "TBM" in rl or "CGL" in rl or "GI" in rl:
        return "SRR-LINE-SOUTH"
    if "GPD" in rl or "SPE" in rl or "PON" in rl or "ENR" in rl:
        return "SRR-LINE-NORTH"
    return "SRR-LINE-WEST"



def _table_exists(con: duckdb.DuckDBPyConnection, name: str) -> bool:
    row = con.execute(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?",
        [name],
    ).fetchone()
    return bool(row and row[0] > 0)


def attach_timetable_tables(
    db_path: Path,
    qualified_dir: Path,
) -> dict[str, Any]:
    """Build ``routes_catalog`` and ``stop_route_timetables`` in DuckDB."""
    stops_path = qualified_dir / "gtfs_stops.json"
    routes_path = qualified_dir / "gtfs_routes.json"
    cal_path = qualified_dir / "gtfs_calendar.json"
    dep_csv = qualified_dir / "gtfs_stop_departures.csv"
    cmrl_cal_path = qualified_dir / "cmrl_official_calendar.json"
    cmrl_dep_csv = qualified_dir / "cmrl_official_departures.csv"

    stops = json.loads(stops_path.read_text(encoding="utf-8"))
    routes = json.loads(routes_path.read_text(encoding="utf-8"))
    cals = json.loads(cal_path.read_text(encoding="utf-8"))
    if cmrl_cal_path.exists():
        cals = list(cals) + json.loads(cmrl_cal_path.read_text(encoding="utf-8"))

    # Add synthetic official CMRL route rows and 5 Railzi-style Suburban/MRTS Line corridors
    existing_rids = {r["route_id"] for r in routes}
    synthetic_corridor_routes = [
        {
            "route_id": "CMRL-OFFICIAL-C1",
            "route_short_name": "Blue Line (C1)",
            "route_long_name": "Wimco Nagar Depot <-> Airport (via Central & Alandur)",
            "operator_id": "CMRL_P1",
            "mode": "metro",
        },
        {
            "route_id": "CMRL-OFFICIAL-C2",
            "route_short_name": "Green Line (C2)",
            "route_long_name": "Chennai Central <-> St. Thomas Mount (via Egmore & CMBT)",
            "operator_id": "CMRL_P1",
            "mode": "metro",
        },
        {
            "route_id": "CMRL-OFFICIAL-IC",
            "route_short_name": "Inter-Corridor",
            "route_long_name": "Chennai Central <-> Airport (via Egmore, CMBT & Alandur)",
            "operator_id": "CMRL_P1",
            "mode": "metro",
        },
        {
            "route_id": "SRR-LINE-SOUTH",
            "route_short_name": "South Line",
            "route_long_name": "Chennai Beach Jn. <-> Guindy <-> Tambaram <-> Chengalpattu Jn.",
            "operator_id": "SRR",
            "mode": "rail",
        },
        {
            "route_id": "SRR-LINE-MRTS",
            "route_short_name": "MRTS Line",
            "route_long_name": "Chennai Beach Jn. <-> Thirumayilai <-> Tiruvanmiyur <-> Velachery (MRTS)",
            "operator_id": "MRTS",
            "mode": "rail",
        },
        {
            "route_id": "SRR-LINE-WEST",
            "route_short_name": "West Line",
            "route_long_name": "Chennai Central / Beach <-> Avadi <-> Tiruvallur <-> Arakkonam <-> Tiruttani",
            "operator_id": "SRR",
            "mode": "rail",
        },
        {
            "route_id": "SRR-LINE-NORTH",
            "route_short_name": "North Line",
            "route_long_name": "Chennai Central / Beach <-> Ennore <-> Ponneri <-> Gummidipundi <-> Sullurpeta",
            "operator_id": "SRR",
            "mode": "rail",
        },
        {
            "route_id": "SRR-LINE-SW",
            "route_short_name": "South West Line",
            "route_long_name": "Chengalpattu Jn. <-> Kanchipuram <-> Tirumalpur <-> Arakkonam Jn.",
            "operator_id": "SRR",
            "mode": "rail",
        },
    ]
    for orow in synthetic_corridor_routes:
        if orow["route_id"] not in existing_rids:
            routes.append(orow)

    con = duckdb.connect(str(db_path))
    try:
        con.execute("DROP TABLE IF EXISTS _tmp_routes")
        con.execute("DROP TABLE IF EXISTS _tmp_stops")
        con.execute("DROP TABLE IF EXISTS _tmp_cals")
        con.execute("DROP TABLE IF EXISTS routes_catalog")
        con.execute("DROP TABLE IF EXISTS stop_route_timetables")
        con.execute("DROP TABLE IF EXISTS route_stop_sequences")

        con.execute(
            """
            CREATE TEMP TABLE _tmp_routes (
                route_id VARCHAR,
                route_short_name VARCHAR,
                route_long_name VARCHAR,
                operator_id VARCHAR,
                mode VARCHAR
            )
            """
        )
        con.executemany(
            "INSERT INTO _tmp_routes VALUES (?, ?, ?, ?, ?)",
            [
                (
                    r["route_id"],
                    r.get("route_short_name", "") or r["route_id"],
                    r.get("route_long_name", "") or "",
                    r.get("operator_id", "UNKNOWN"),
                    r.get("mode", "bus"),
                )
                for r in routes
            ],
        )

        con.execute(
            """
            CREATE TEMP TABLE _tmp_stops (
                stop_id VARCHAR,
                stop_name VARCHAR,
                stop_lat DOUBLE,
                stop_lon DOUBLE,
                operator_id VARCHAR
            )
            """
        )
        con.executemany(
            "INSERT INTO _tmp_stops VALUES (?, ?, ?, ?, ?)",
            [
                (
                    s["stop_id"],
                    s.get("stop_name", "") or s["stop_id"],
                    float(s["stop_lat"]),
                    float(s["stop_lon"]),
                    s.get("operator_id", "UNKNOWN"),
                )
                for s in stops
            ],
        )

        con.execute(
            """
            CREATE TEMP TABLE _tmp_cals (
                service_id VARCHAR,
                is_weekday BOOLEAN,
                is_saturday BOOLEAN,
                is_sunday BOOLEAN
            )
            """
        )
        con.executemany(
            "INSERT INTO _tmp_cals VALUES (?, ?, ?, ?)",
            [
                (
                    c["service_id"],
                    int(c.get("wednesday", 0)) == 1,
                    int(c.get("saturday", 0)) == 1,
                    int(c.get("sunday", 0)) == 1,
                )
                for c in cals
            ],
        )

        csv_list = [str(dep_csv)]
        if cmrl_dep_csv.exists():
            csv_list.append(str(cmrl_dep_csv))
        csv_sql = ", ".join(f"'{p}'" for p in csv_list)

        con.execute(
            f"""
            CREATE TEMP TABLE _tmp_deps AS
            SELECT
                stop_id,
                trip_id,
                route_id,
                service_id,
                operator_id,
                mode,
                CAST(departure_seconds AS INTEGER) AS dep_sec
            FROM read_csv_auto([{csv_sql}])
            WHERE lifecycle = 'operating'
            """
        )

        # Synthesize aggregated departures for the 5 Suburban/MRTS Line corridors
        # mapped onto parent SRR station stop_ids (e.g. SRR-TBM_P_1 -> SRR-TBM) when parent exists
        con.execute(
            """
            INSERT INTO _tmp_deps
            SELECT
                CASE
                    WHEN EXISTS (SELECT 1 FROM _tmp_stops ps WHERE ps.stop_id = SPLIT_PART(d.stop_id, '_', 1))
                    THEN SPLIT_PART(d.stop_id, '_', 1)
                    ELSE d.stop_id
                END AS stop_id,
                d.trip_id,
                CASE
                    WHEN UPPER(COALESCE(r.route_long_name, '')) LIKE '%VLCY%' THEN 'SRR-LINE-MRTS'
                    WHEN UPPER(COALESCE(r.route_long_name, '')) LIKE '%TMLP%'
                      OR UPPER(COALESCE(r.route_long_name, '')) LIKE '%CJ%'
                      OR UPPER(COALESCE(r.route_long_name, '')) IN ('AJJ-CGL', 'CGL-AJJ') THEN 'SRR-LINE-SW'
                    WHEN UPPER(COALESCE(r.route_long_name, '')) LIKE '%TBM%'
                      OR UPPER(COALESCE(r.route_long_name, '')) LIKE '%CGL%'
                      OR UPPER(COALESCE(r.route_long_name, '')) LIKE '%GI%' THEN 'SRR-LINE-SOUTH'
                    WHEN UPPER(COALESCE(r.route_long_name, '')) LIKE '%GPD%'
                      OR UPPER(COALESCE(r.route_long_name, '')) LIKE '%SPE%'
                      OR UPPER(COALESCE(r.route_long_name, '')) LIKE '%PON%'
                      OR UPPER(COALESCE(r.route_long_name, '')) LIKE '%ENR%' THEN 'SRR-LINE-NORTH'
                    ELSE 'SRR-LINE-WEST'
                END AS route_id,
                d.service_id,
                CASE
                    WHEN UPPER(COALESCE(r.route_long_name, '')) LIKE '%VLCY%' THEN 'MRTS'
                    ELSE 'SRR'
                END AS operator_id,
                'rail' AS mode,
                d.dep_sec
            FROM _tmp_deps d
            JOIN _tmp_routes r ON d.route_id = r.route_id
            WHERE d.operator_id = 'SRR' AND d.route_id NOT LIKE 'SRR-LINE-%'
            """
        )

        # Build stop_route_timetables across weekday / saturday / sunday
        con.execute(
            """
            CREATE TABLE stop_route_timetables AS
            WITH expanded AS (
                SELECT d.stop_id, d.route_id, d.operator_id, d.mode, 'weekday' AS day_type, d.dep_sec
                FROM _tmp_deps d JOIN _tmp_cals c ON d.service_id = c.service_id WHERE c.is_weekday
                UNION ALL
                SELECT d.stop_id, d.route_id, d.operator_id, d.mode, 'saturday' AS day_type, d.dep_sec
                FROM _tmp_deps d JOIN _tmp_cals c ON d.service_id = c.service_id WHERE c.is_saturday
                UNION ALL
                SELECT d.stop_id, d.route_id, d.operator_id, d.mode, 'sunday' AS day_type, d.dep_sec
                FROM _tmp_deps d JOIN _tmp_cals c ON d.service_id = c.service_id WHERE c.is_sunday
            ),
            dedup AS (
                SELECT DISTINCT stop_id, route_id, operator_id, mode, day_type, dep_sec
                FROM expanded
            ),
            grouped AS (
                SELECT
                    stop_id,
                    route_id,
                    operator_id,
                    mode,
                    day_type,
                    COUNT(*) AS dep_count,
                    MIN(dep_sec) AS first_dep_sec,
                    MAX(dep_sec) AS last_dep_sec,
                    LIST(dep_sec ORDER BY dep_sec) AS dep_secs_list
                FROM dedup
                GROUP BY stop_id, route_id, operator_id, mode, day_type
            )
            SELECT
                g.stop_id,
                s.stop_name,
                s.stop_lat,
                s.stop_lon,
                g.route_id,
                COALESCE(r.route_short_name, g.route_id) AS route_short_name,
                COALESCE(r.route_long_name, '') AS route_long_name,
                g.operator_id,
                g.mode,
                g.day_type,
                g.dep_count,
                g.first_dep_sec,
                g.last_dep_sec,
                CASE
                    WHEN g.dep_count > 1 AND g.last_dep_sec > g.first_dep_sec
                    THEN ROUND((g.last_dep_sec - g.first_dep_sec) / 60.0 / (g.dep_count - 1), 1)
                    ELSE NULL
                END AS avg_headway_min,
                g.dep_secs_list
            FROM grouped g
            JOIN _tmp_stops s ON g.stop_id = s.stop_id
            LEFT JOIN _tmp_routes r ON g.route_id = r.route_id
            """
        )

        con.execute(
            """
            CREATE TABLE routes_catalog AS
            SELECT
                route_id,
                ANY_VALUE(route_short_name) AS route_short_name,
                ANY_VALUE(route_long_name) AS route_long_name,
                ANY_VALUE(operator_id) AS operator_id,
                ANY_VALUE(mode) AS mode,
                day_type,
                COUNT(DISTINCT stop_id) AS stops_served,
                MAX(dep_count) AS daily_departures_per_stop,
                MIN(first_dep_sec) AS first_dep_sec,
                MAX(last_dep_sec) AS last_dep_sec,
                ROUND(AVG(avg_headway_min), 1) AS avg_headway_min
            FROM stop_route_timetables
            GROUP BY route_id, day_type
            """
        )

        # Build route_stop_sequences from canonical trip per route
        con.execute(
            """
            CREATE TABLE route_stop_sequences AS
            WITH trip_counts AS (
                SELECT
                    route_id,
                    trip_id,
                    COUNT(DISTINCT stop_id) AS n_stops,
                    MIN(dep_sec) AS min_dep,
                    MAX(dep_sec) - MIN(dep_sec) AS span_sec
                FROM _tmp_deps
                WHERE route_id NOT LIKE 'CMRL-OFFICIAL-%' AND route_id NOT LIKE 'SRR-LINE-%'
                GROUP BY route_id, trip_id
            ),
            canonical_trips AS (
                SELECT
                    route_id,
                    trip_id,
                    ROW_NUMBER() OVER (
                        PARTITION BY route_id
                        ORDER BY (CASE WHEN span_sec > 0 THEN 1 ELSE 0 END) DESC, n_stops DESC, min_dep ASC, trip_id ASC
                    ) AS rn
                FROM trip_counts
            ),
            raw_seq AS (
                SELECT
                    d.route_id,
                    d.stop_id,
                    s.stop_name,
                    s.stop_lat,
                    s.stop_lon,
                    MIN(d.dep_sec) AS dep_sec
                FROM _tmp_deps d
                JOIN canonical_trips ct ON d.route_id = ct.route_id AND d.trip_id = ct.trip_id AND ct.rn = 1
                JOIN _tmp_stops s ON d.stop_id = s.stop_id
                GROUP BY d.route_id, d.stop_id, s.stop_name, s.stop_lat, s.stop_lon
            ),
            ordered AS (
                SELECT
                    route_id,
                    ROW_NUMBER() OVER (PARTITION BY route_id ORDER BY dep_sec ASC, stop_id ASC) AS seq_no,
                    stop_id,
                    stop_name,
                    stop_lat,
                    stop_lon,
                    CAST(ROUND((dep_sec - MIN(dep_sec) OVER (PARTITION BY route_id)) / 60.0) AS INTEGER) AS offset_minutes
                FROM raw_seq
            )
            SELECT
                route_id,
                CAST(seq_no AS INTEGER) AS seq_no,
                stop_id,
                stop_name,
                stop_lat,
                stop_lon,
                offset_minutes,
                LAG(stop_name) OVER (PARTITION BY route_id ORDER BY seq_no ASC) AS prev_stop_name,
                LEAD(stop_name) OVER (PARTITION BY route_id ORDER BY seq_no ASC) AS next_stop_name
            FROM ordered
            """
        )

        # Attach canonical stop sequences for synthetic corridor routes from representative GTFS routes
        corridor_template_map = [
            ("CMRL-OFFICIAL-C1", "CMRL-141142", False),
            ("CMRL-OFFICIAL-C2", "CMRL-17201", False),
            ("CMRL-OFFICIAL-IC", "CMRL-2201", False),
            ("SRR-LINE-SOUTH", "SRR-40629", True),
            ("SRR-LINE-MRTS", "SRR-41003", True),
            ("SRR-LINE-WEST", "SRR-43501", True),
            ("SRR-LINE-NORTH", "SRR-42413", True),
            ("SRR-LINE-SW", "SRR-44001", True),
        ]
        for target_rid, template_rid, map_parent_srr in corridor_template_map:
            has_tpl = con.execute(
                "SELECT COUNT(*) FROM route_stop_sequences WHERE route_id = ?",
                [template_rid],
            ).fetchone()[0]
            if has_tpl > 0:
                if map_parent_srr:
                    con.execute(
                        """
                        INSERT INTO route_stop_sequences
                        SELECT
                            ? AS route_id,
                            seq_no,
                            CASE
                                WHEN EXISTS (SELECT 1 FROM _tmp_stops ps WHERE ps.stop_id = SPLIT_PART(r.stop_id, '_', 1))
                                THEN SPLIT_PART(r.stop_id, '_', 1)
                                ELSE r.stop_id
                            END AS stop_id,
                            stop_name,
                            stop_lat,
                            stop_lon,
                            offset_minutes,
                            prev_stop_name,
                            next_stop_name
                        FROM route_stop_sequences r
                        WHERE r.route_id = ?
                        ORDER BY seq_no
                        """,
                        [target_rid, template_rid],
                    )
                else:
                    con.execute(
                        """
                        INSERT INTO route_stop_sequences
                        SELECT
                            ? AS route_id,
                            seq_no,
                            stop_id,
                            stop_name,
                            stop_lat,
                            stop_lon,
                            offset_minutes,
                            prev_stop_name,
                            next_stop_name
                        FROM route_stop_sequences
                        WHERE route_id = ?
                        ORDER BY seq_no
                        """,
                        [target_rid, template_rid],
                    )

        # Fallback for any route in routes_catalog without a sequence (e.g. small unit test fixtures)
        con.execute(
            """
            INSERT INTO route_stop_sequences
            WITH missing_routes AS (
                SELECT DISTINCT route_id FROM routes_catalog
                EXCEPT
                SELECT DISTINCT route_id FROM route_stop_sequences
            ),
            fallback_stops AS (
                SELECT
                    t.route_id,
                    t.stop_id,
                    ANY_VALUE(t.stop_name) AS stop_name,
                    ANY_VALUE(t.stop_lat) AS stop_lat,
                    ANY_VALUE(t.stop_lon) AS stop_lon,
                    MIN(t.first_dep_sec) AS first_dep_sec
                FROM stop_route_timetables t
                JOIN missing_routes m ON t.route_id = m.route_id
                GROUP BY t.route_id, t.stop_id
            ),
            ordered_fb AS (
                SELECT
                    route_id,
                    CAST(ROW_NUMBER() OVER (PARTITION BY route_id ORDER BY first_dep_sec ASC, stop_id ASC) AS INTEGER) AS seq_no,
                    stop_id,
                    stop_name,
                    stop_lat,
                    stop_lon,
                    CAST(ROUND((first_dep_sec - MIN(first_dep_sec) OVER (PARTITION BY route_id)) / 60.0) AS INTEGER) AS offset_minutes
                FROM fallback_stops
            )
            SELECT
                route_id,
                seq_no,
                stop_id,
                stop_name,
                stop_lat,
                stop_lon,
                offset_minutes,
                LAG(stop_name) OVER (PARTITION BY route_id ORDER BY seq_no ASC) AS prev_stop_name,
                LEAD(stop_name) OVER (PARTITION BY route_id ORDER BY seq_no ASC) AS next_stop_name
            FROM ordered_fb
            """
        )

        routes_cnt = con.execute("SELECT COUNT(*) FROM routes_catalog").fetchone()[0]
        timetables_cnt = con.execute("SELECT COUNT(*) FROM stop_route_timetables").fetchone()[0]
        seq_cnt = con.execute("SELECT COUNT(*) FROM route_stop_sequences").fetchone()[0]
    finally:
        con.close()

    return {
        "db_path": str(db_path),
        "routes_catalog_rows": int(routes_cnt),
        "stop_route_timetables_rows": int(timetables_cnt),
        "route_stop_sequences_rows": int(seq_cnt),
    }


def _resolve_locality_aliases(query: str) -> tuple[list[str], tuple[float, float] | None]:
    """Resolve Tamil or English locality search strings to English tokens & center."""
    q_low = query.strip().lower()
    if not q_low or not LOCALITIES_PATH.exists():
        return [q_low] if q_low else [], None
    doc = json.loads(LOCALITIES_PATH.read_text(encoding="utf-8"))
    tokens = [q_low]
    matched_center: tuple[float, float] | None = None
    for loc in doc.get("localities", []):
        en = (loc.get("name") or "").strip().lower()
        ta = (loc.get("name_local") or "").strip().lower()
        if q_low in en or q_low in ta or en in q_low or (ta and ta in q_low):
            if en and en not in tokens:
                tokens.append(en)
            # Also add first word of multi-word locality (e.g. "T. Nagar" -> "nagar", "Puratchi..." -> "central")
            for part in en.replace(".", " ").split():
                if len(part) >= 4 and part not in tokens:
                    tokens.append(part)
            if matched_center is None and loc.get("center_wgs84"):
                c = loc["center_wgs84"]
                matched_center = (float(c[0]), float(c[1]))
    return tokens, matched_center


def search_timetables(
    db_path: Path | str,
    query: str,
    day_type: str = "weekday",
    limit: int = 25,
    now_sec: int | None = None,
) -> dict[str, Any]:
    """Search routes and stop timetables by bus/train number, route name, or area."""
    q_clean = (query or "").strip()
    ist_sec, ist_label, ist_day = get_chennai_now()
    cur_sec = now_sec if now_sec is not None else ist_sec
    day = day_type if day_type in ("weekday", "saturday", "sunday") else ist_day
    base_resp = {
        "query": q_clean,
        "day_type": day,
        "current_ist_time": ist_label,
        "current_ist_seconds": cur_sec,
        "disclosure": "Scheduled static GTFS + official CMRL headway timetable (scheduled != observed arrivals).",
        "routes": [],
        "stops": [],
    }
    if not q_clean:
        return base_resp

    target = Path(db_path)
    if not target.exists():
        return base_resp

    tokens, loc_center = _resolve_locality_aliases(q_clean)
    primary = tokens[0]

    con = duckdb.connect(str(target), read_only=True)
    try:
        if not _table_exists(con, "stop_route_timetables"):
            return base_resp

        has_seq = _table_exists(con, "route_stop_sequences")

        # 1. Search matching routes (by route_short_name, route_id, or route_long_name)
        like_pat = f"%{primary}%"
        compact = primary.replace(" ", "")
        route_rows = con.execute(
            """
            SELECT
                route_id, route_short_name, route_long_name, operator_id, mode,
                stops_served, daily_departures_per_stop, first_dep_sec, last_dep_sec, avg_headway_min
            FROM routes_catalog
            WHERE day_type = ?
              AND (
                LOWER(REPLACE(route_short_name, ' ', '')) = ?
                OR LOWER(route_short_name) LIKE ?
                OR LOWER(route_long_name) LIKE ?
                OR LOWER(route_id) LIKE ?
              )
            ORDER BY
              CASE
                WHEN route_id LIKE 'SRR-LINE-%' OR route_id LIKE 'CMRL-OFFICIAL-%' THEN 0
                WHEN LOWER(REPLACE(route_short_name, ' ', '')) = ? THEN 0
                WHEN LOWER(route_short_name) LIKE ? THEN 1
                ELSE 2
              END,
              daily_departures_per_stop DESC,
              route_short_name
            LIMIT ?
            """,
            [day, compact, like_pat, like_pat, like_pat, compact, f"{primary}%", limit],
        ).fetchall()

        routes_out: list[dict[str, Any]] = []
        for (
            rid,
            rshort,
            rlong,
            op_id,
            mode,
            stops_served,
            daily_deps,
            f_sec,
            l_sec,
            hw_min,
        ) in route_rows:
            # Fetch up to 6 key stops and sample departure times for this route
            stop_samples = con.execute(
                """
                SELECT stop_id, stop_name, stop_lat, stop_lon, dep_count,
                       first_dep_sec, last_dep_sec, avg_headway_min, dep_secs_list
                FROM stop_route_timetables
                WHERE route_id = ? AND day_type = ?
                ORDER BY dep_count DESC, first_dep_sec ASC
                LIMIT 6
                """,
                [rid, day],
            ).fetchall()

            ordered_stops: list[dict[str, Any]] = []
            if has_seq:
                seq_rows = con.execute(
                    """
                    SELECT seq_no, stop_id, stop_name, stop_lat, stop_lon,
                           offset_minutes, prev_stop_name, next_stop_name
                    FROM route_stop_sequences
                    WHERE route_id = ?
                    ORDER BY seq_no ASC
                    """,
                    [rid],
                ).fetchall()
                for sq in seq_rows:
                    meta = get_stop_metadata(sq[1], sq[2], op_id)
                    ordered_stops.append(
                        {
                            "seq_no": int(sq[0]),
                            "stop_id": sq[1],
                            "stop_name": sq[2],
                            "stop_lat": float(sq[3]),
                            "stop_lon": float(sq[4]),
                            "offset_minutes": int(sq[5] or 0),
                            "prev_stop_name": sq[6],
                            "next_stop_name": sq[7],
                            "ir_station_code": meta["ir_station_code"],
                            "interchange_badges": meta["interchange_badges"],
                        }
                    )

            routes_out.append(
                {
                    "route_id": rid,
                    "route_short_name": rshort,
                    "route_long_name": rlong,
                    "operator_id": op_id,
                    "mode": mode,
                    "stops_served": int(stops_served),
                    "daily_departures": int(daily_deps),
                    "first_departure": _fmt_hhmm(f_sec),
                    "last_departure": _fmt_hhmm(l_sec),
                    "avg_headway_min": float(hw_min) if hw_min is not None else None,
                    "ordered_stops": ordered_stops,
                    "sample_stops": [
                        {
                            "stop_id": s[0],
                            "stop_name": s[1],
                            "stop_lat": float(s[2]),
                            "stop_lon": float(s[3]),
                            "dep_count": int(s[4]),
                            "first_departure": _fmt_hhmm(s[5]),
                            "last_departure": _fmt_hhmm(s[6]),
                            "avg_headway_min": float(s[7]) if s[7] is not None else None,
                            "next_departures": _upcoming_from_secs(s[8], cur_sec, count=6),
                            "times": [_fmt_hhmm(t) for t in (s[8] or [])[:36]],
                            **get_stop_metadata(s[0], s[1], op_id),
                        }
                        for s in stop_samples
                    ],
                }
            )

        # 2. Search matching stops / area (by stop_name, IR station code, route_short_name, or proximity)
        where_clauses = [
            "LOWER(stop_name) LIKE ?",
            "LOWER(REPLACE(route_short_name, ' ', '')) = ?",
            "LOWER(SPLIT_PART(REPLACE(stop_id, 'SRR-', ''), '_', 1)) = ?",
        ]
        params: list[Any] = [day, like_pat, compact, compact]
        for extra_tok in tokens[1:3]:
            where_clauses.append("LOWER(stop_name) LIKE ?")
            params.append(f"%{extra_tok}%")
        if loc_center is not None:
            lon0, lat0 = loc_center
            where_clauses.append("(ABS(stop_lon - ?) <= 0.012 AND ABS(stop_lat - ?) <= 0.012)")
            params.extend([lon0, lat0])

        where_sql = " OR ".join(where_clauses)
        params.append(limit * 4)

        stop_rows = con.execute(
            f"""
            SELECT
                stop_id, stop_name, stop_lat, stop_lon,
                route_id, route_short_name, route_long_name, operator_id, mode,
                dep_count, first_dep_sec, last_dep_sec, avg_headway_min, dep_secs_list
            FROM stop_route_timetables
            WHERE day_type = ? AND ({where_sql})
            ORDER BY
                CASE WHEN route_id LIKE 'SRR-LINE-%' OR route_id LIKE 'CMRL-OFFICIAL-%' THEN 0 ELSE 1 END,
                dep_count DESC,
                stop_name,
                route_short_name
            LIMIT ?
            """,
            params,
        ).fetchall()

        stops_grouped: dict[str, dict[str, Any]] = {}
        for (
            sid,
            sname,
            slat,
            slon,
            rid,
            rshort,
            rlong,
            op_id,
            mode,
            dep_cnt,
            f_sec,
            l_sec,
            hw_min,
            secs_list,
        ) in stop_rows:
            if sid not in stops_grouped:
                if len(stops_grouped) >= limit:
                    continue
                meta = get_stop_metadata(sid, sname, op_id)
                adj_list: list[dict[str, Any]] = []
                if has_seq:
                    adj_rows = con.execute(
                        """
                        SELECT rs.route_id, COALESCE(rc.route_short_name, rs.route_id),
                               rs.prev_stop_name, rs.next_stop_name
                        FROM route_stop_sequences rs
                        LEFT JOIN (
                            SELECT DISTINCT route_id, route_short_name FROM routes_catalog
                        ) rc ON rs.route_id = rc.route_id
                        WHERE rs.stop_id = ? OR UPPER(rs.stop_name) = UPPER(?)
                        ORDER BY
                            CASE WHEN rs.route_id LIKE 'SRR-LINE-%' OR rs.route_id LIKE 'CMRL-OFFICIAL-%' THEN 0 ELSE 1 END,
                            rs.route_id
                        LIMIT 4
                        """,
                        [sid, sname],
                    ).fetchall()
                    seen_adj = set()
                    for ar in adj_rows:
                        key = (ar[1], ar[2], ar[3])
                        if key in seen_adj or (not ar[2] and not ar[3]):
                            continue
                        seen_adj.add(key)
                        adj_list.append(
                            {
                                "route_id": ar[0],
                                "route_short_name": ar[1],
                                "prev_stop_name": ar[2],
                                "next_stop_name": ar[3],
                            }
                        )
                stops_grouped[sid] = {
                    "stop_id": sid,
                    "stop_name": sname,
                    "stop_lat": float(slat),
                    "stop_lon": float(slon),
                    "ir_station_code": meta["ir_station_code"],
                    "interchange_badges": meta["interchange_badges"],
                    "adjacent_stops": adj_list,
                    "routes": [],
                }
            if len(stops_grouped[sid]["routes"]) < 15:
                stops_grouped[sid]["routes"].append(
                    {
                        "route_id": rid,
                        "route_short_name": rshort,
                        "route_long_name": rlong,
                        "operator_id": op_id,
                        "mode": mode,
                        "dep_count": int(dep_cnt),
                        "first_departure": _fmt_hhmm(f_sec),
                        "last_departure": _fmt_hhmm(l_sec),
                        "avg_headway_min": float(hw_min) if hw_min is not None else None,
                        "next_departures": _upcoming_from_secs(secs_list, cur_sec, count=6),
                        "times": [_fmt_hhmm(t) for t in (secs_list or [])[:36]],
                    }
                )
    finally:
        con.close()

    base_resp["routes"] = routes_out
    base_resp["stops"] = list(stops_grouped.values())
    return base_resp


def _match_stop_cluster(stop_id: str, stop_name: str) -> dict[str, Any] | None:
    """Return the interchange cluster dict if a stop belongs to a multimodal hub."""
    ir_code = extract_ir_station_code(stop_id)
    up_name = (stop_name or "").upper()
    for cl in INTERCHANGE_CLUSTERS:
        if ir_code and ir_code in cl["ir_codes"]:
            return cl
        if any(tok in up_name for tok in cl["name_tokens"]):
            return cl
    return None


def _build_leg_summary(
    con: duckdb.DuckDBPyConnection,
    route_id: str,
    seq_a: int,
    seq_b: int,
    day: str,
    cur_sec: int,
) -> dict[str, Any] | None:
    """Build a single journey leg between seq_a and seq_b on route_id."""
    lo, hi = min(seq_a, seq_b), max(seq_a, seq_b)
    seq_rows = con.execute(
        """
        SELECT seq_no, stop_id, stop_name, stop_lat, stop_lon, offset_minutes
        FROM route_stop_sequences
        WHERE route_id = ? AND seq_no BETWEEN ? AND ?
        ORDER BY seq_no ASC
        """,
        [route_id, lo, hi],
    ).fetchall()
    if len(seq_rows) < 2:
        return None
    if seq_a > seq_b:
        seq_rows = list(reversed(seq_rows))

    origin_row = seq_rows[0]
    dest_row = seq_rows[-1]
    travel_min = max(2, abs(int(dest_row[5] or 0) - int(origin_row[5] or 0)))
    if travel_min <= 2 and len(seq_rows) > 2:
        travel_min = (len(seq_rows) - 1) * 3

    rc_row = con.execute(
        """
        SELECT route_short_name, route_long_name, operator_id, mode, avg_headway_min
        FROM routes_catalog
        WHERE route_id = ? AND day_type = ?
        LIMIT 1
        """,
        [route_id, day],
    ).fetchone()
    if not rc_row:
        return None
    rshort, rlong, op_id, mode, hw_min = rc_row

    # Fetch departure times at origin stop (by stop_id or stop_name on this route)
    dep_row = con.execute(
        """
        SELECT dep_secs_list, dep_count, first_dep_sec, last_dep_sec
        FROM stop_route_timetables
        WHERE route_id = ? AND day_type = ? AND (stop_id = ? OR UPPER(stop_name) = UPPER(?))
        ORDER BY dep_count DESC
        LIMIT 1
        """,
        [route_id, day, origin_row[1], origin_row[2]],
    ).fetchone()
    secs_list = (dep_row[0] if dep_row else None) or []
    next_deps = _upcoming_from_secs(secs_list, cur_sec, count=5)
    first_next_sec = next((int(t) for t in secs_list if int(t) >= cur_sec), None)
    est_arr_sec = (first_next_sec + travel_min * 60) if first_next_sec is not None else None

    intermediate_stops = []
    for r in seq_rows:
        meta = get_stop_metadata(r[1], r[2], op_id)
        intermediate_stops.append(
            {
                "stop_id": r[1],
                "stop_name": r[2],
                "stop_lat": float(r[3]),
                "stop_lon": float(r[4]),
                "ir_station_code": meta["ir_station_code"],
                "interchange_badges": meta["interchange_badges"],
            }
        )

    return {
        "route_id": route_id,
        "route_short_name": rshort,
        "route_long_name": rlong,
        "operator_id": op_id,
        "mode": mode,
        "from_stop_id": origin_row[1],
        "from_stop_name": origin_row[2],
        "from_ir_code": extract_ir_station_code(origin_row[1]),
        "to_stop_id": dest_row[1],
        "to_stop_name": dest_row[2],
        "to_ir_code": extract_ir_station_code(dest_row[1]),
        "stops_count": len(seq_rows) - 1,
        "travel_minutes": int(travel_min),
        "avg_headway_min": float(hw_min) if hw_min is not None else None,
        "next_departures": next_deps,
        "next_departure_sec": first_next_sec,
        "next_departure_hhmm": _fmt_hhmm(first_next_sec),
        "estimated_arrival_sec": est_arr_sec,
        "estimated_arrival_hhmm": _fmt_hhmm(est_arr_sec),
        "stops": intermediate_stops,
    }


def plan_journey(
    db_path: Path | str,
    from_query: str,
    to_query: str,
    day_type: str = "weekday",
    now_sec: int | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    """Plan direct and 1-transfer multimodal journeys with live IST next departures."""
    f_clean = (from_query or "").strip()
    t_clean = (to_query or "").strip()
    ist_sec, ist_label, ist_day = get_chennai_now()
    cur_sec = int(now_sec if now_sec is not None else ist_sec)
    day = day_type if day_type in ("weekday", "saturday", "sunday") else ist_day

    resp: dict[str, Any] = {
        "from_query": f_clean,
        "to_query": t_clean,
        "day_type": day,
        "current_ist_time": ist_label,
        "current_ist_seconds": cur_sec,
        "disclosure": "Scheduled Timetable Journey Planner (IST Clock) — uses GTFS + official CMRL stop sequences & departure times; not live GPS.",
        "journeys": [],
    }
    if not f_clean or not t_clean:
        return resp
    target = Path(db_path)
    if not target.exists():
        return resp

    f_tokens, _ = _resolve_locality_aliases(f_clean)
    t_tokens, _ = _resolve_locality_aliases(t_clean)
    f_prim = f_tokens[0]
    t_prim = t_tokens[0]

    con = duckdb.connect(str(target), read_only=True)
    try:
        if not _table_exists(con, "route_stop_sequences") or not _table_exists(con, "stop_route_timetables"):
            return resp

        def find_matching_seq_rows(tok: str) -> list[tuple[str, int, str, str]]:
            compact = tok.replace(" ", "")
            like_p = f"%{tok}%"
            return con.execute(
                """
                SELECT route_id, seq_no, stop_id, stop_name
                FROM route_stop_sequences
                WHERE (
                    route_id NOT LIKE 'SRR-4%'
                    OR NOT EXISTS (SELECT 1 FROM route_stop_sequences WHERE route_id LIKE 'SRR-LINE-%')
                )
                  AND (
                    LOWER(stop_name) LIKE ?
                    OR LOWER(SPLIT_PART(REPLACE(stop_id, 'SRR-', ''), '_', 1)) = ?
                    OR LOWER(stop_id) = ?
                  )
                ORDER BY
                    CASE
                        WHEN LOWER(SPLIT_PART(REPLACE(stop_id, 'SRR-', ''), '_', 1)) = ? THEN 0
                        WHEN LOWER(TRIM(stop_name)) = ? THEN 0
                        ELSE 1
                    END,
                    CASE
                        WHEN route_id LIKE 'SRR-LINE-%' OR route_id LIKE 'CMRL-OFFICIAL-%' THEN 0
                        ELSE 1
                    END,
                    LENGTH(stop_name) ASC
                LIMIT 250
                """,
                [like_p, compact, compact, compact, tok],
            ).fetchall()

        from_rows = find_matching_seq_rows(f_prim)
        to_rows = find_matching_seq_rows(t_prim)
        if not from_rows or not to_rows:
            return resp

        from_by_route: dict[str, list[tuple[int, str, str]]] = {}
        for rid, seq_no, sid, sname in from_rows:
            from_by_route.setdefault(rid, []).append((int(seq_no), sid, sname))

        to_by_route: dict[str, list[tuple[int, str, str]]] = {}
        for rid, seq_no, sid, sname in to_rows:
            to_by_route.setdefault(rid, []).append((int(seq_no), sid, sname))

        journeys: list[dict[str, Any]] = []
        seen_signatures: set[tuple[str, ...]] = set()

        # 1. Direct journeys (0 transfers) — use best-matching origin & destination stop per route
        shared_routes = set(from_by_route.keys()) & set(to_by_route.keys())
        for rid in sorted(
            shared_routes,
            key=lambda r: (0 if (r.startswith("SRR-LINE-") or r.startswith("CMRL-OFFICIAL-")) else 1, r),
        ):
            is_bidir = rid.startswith("SRR-LINE-") or rid.startswith("CMRL-OFFICIAL-")
            seq_a, sid_a, sname_a = from_by_route[rid][0]
            seq_b, sid_b, sname_b = to_by_route[rid][0]
            if seq_a == seq_b or sid_a == sid_b or sname_a.upper() == sname_b.upper():
                continue
            if not is_bidir and seq_a > seq_b:
                continue
            leg = _build_leg_summary(con, rid, seq_a, seq_b, day, cur_sec)
            if not leg:
                continue
            sig = (leg["operator_id"], leg["route_short_name"], leg["from_stop_name"], leg["to_stop_name"])
            if sig in seen_signatures:
                continue
            seen_signatures.add(sig)
            journeys.append(
                {
                    "transfers": 0,
                    "summary_label": f"Direct · {leg['operator_id']} {leg['route_short_name']} ({leg['from_stop_name']} → {leg['to_stop_name']})",
                    "total_travel_minutes": leg["travel_minutes"],
                    "total_stops": leg["stops_count"],
                    "next_departure_ist": leg["next_departure_hhmm"],
                    "estimated_arrival_ist": leg["estimated_arrival_hhmm"],
                    "transfer_hub": None,
                    "legs": [leg],
                }
            )
            if len(journeys) >= limit:
                break

        # 2. 1-Transfer multimodal journeys via INTERCHANGE_CLUSTERS ( prioritizing major corridors )
        if len(journeys) < limit:
            corridor_from_routes = [
                r for r in from_by_route.keys()
                if r.startswith("SRR-LINE-") or r.startswith("CMRL-OFFICIAL-")
            ] or list(from_by_route.keys())[:12]
            corridor_to_routes = [
                r for r in to_by_route.keys()
                if r.startswith("SRR-LINE-") or r.startswith("CMRL-OFFICIAL-")
            ] or list(to_by_route.keys())[:12]

            for rid1 in corridor_from_routes:
                seq1_all = con.execute(
                    "SELECT seq_no, stop_id, stop_name FROM route_stop_sequences WHERE route_id = ?",
                    [rid1],
                ).fetchall()
                hubs1: list[tuple[dict[str, Any], int, str, str]] = []
                for sq, sid, sname in seq1_all:
                    cl = _match_stop_cluster(sid, sname)
                    if cl:
                        hubs1.append((cl, int(sq), sid, sname))
                if not hubs1:
                    continue

                for rid2 in corridor_to_routes:
                    if rid1 == rid2:
                        continue
                    seq2_all = con.execute(
                        "SELECT seq_no, stop_id, stop_name FROM route_stop_sequences WHERE route_id = ?",
                        [rid2],
                    ).fetchall()
                    hubs2_by_cluster: dict[str, tuple[int, str, str]] = {}
                    for sq, sid, sname in seq2_all:
                        cl = _match_stop_cluster(sid, sname)
                        if cl and cl["cluster_id"] not in hubs2_by_cluster:
                            hubs2_by_cluster[cl["cluster_id"]] = (int(sq), sid, sname)

                    for cl, sq_h1, sid_h1, sname_h1 in hubs1:
                        cid = cl["cluster_id"]
                        if cid not in hubs2_by_cluster:
                            continue
                        sq_h2, sid_h2, sname_h2 = hubs2_by_cluster[cid]
                        seq_a, sid_a, sname_a = from_by_route[rid1][0]
                        seq_b, sid_b, sname_b = to_by_route[rid2][0]
                        if seq_a == sq_h1 or sq_h2 == seq_b:
                            continue
                        is_bidir1 = rid1.startswith("SRR-LINE-") or rid1.startswith("CMRL-OFFICIAL-")
                        is_bidir2 = rid2.startswith("SRR-LINE-") or rid2.startswith("CMRL-OFFICIAL-")
                        if not is_bidir1 and seq_a > sq_h1:
                            continue
                        if not is_bidir2 and sq_h2 > seq_b:
                            continue

                        leg1 = _build_leg_summary(con, rid1, seq_a, sq_h1, day, cur_sec)
                        if not leg1:
                            continue
                        xfer_min = int(cl.get("transfer_minutes", 5))
                        leg2_start_sec = (
                            (leg1["estimated_arrival_sec"] + xfer_min * 60)
                            if leg1["estimated_arrival_sec"] is not None
                            else (cur_sec + (leg1["travel_minutes"] + xfer_min) * 60)
                        )
                        leg2 = _build_leg_summary(con, rid2, sq_h2, seq_b, day, leg2_start_sec)
                        if not leg2:
                            continue
                        sig = (
                            leg1["route_short_name"],
                            cid,
                            leg2["route_short_name"],
                        )
                        if sig in seen_signatures:
                            continue
                        seen_signatures.add(sig)
                        total_min = leg1["travel_minutes"] + xfer_min + leg2["travel_minutes"]
                        journeys.append(
                            {
                                "transfers": 1,
                                "summary_label": f"1 Transfer via {cl['hub_name']} · {leg1['route_short_name']} → {leg2['route_short_name']}",
                                "total_travel_minutes": total_min,
                                "total_stops": leg1["stops_count"] + leg2["stops_count"],
                                "next_departure_ist": leg1["next_departure_hhmm"],
                                "estimated_arrival_ist": leg2["estimated_arrival_hhmm"],
                                "transfer_hub": {
                                    "cluster_id": cid,
                                    "hub_name": cl["hub_name"],
                                    "transfer_minutes": xfer_min,
                                    "arrive_stop_name": leg1["to_stop_name"],
                                    "depart_stop_name": leg2["from_stop_name"],
                                },
                                "legs": [leg1, leg2],
                            }
                        )
                        break

        journeys.sort(key=lambda j: (j["transfers"], j["total_travel_minutes"]))
        resp["journeys"] = journeys[:limit]
    finally:
        con.close()
    return resp


def get_departing_now_board(
    db_path: Path | str,
    query: str = "",
    horizon_minutes: int = 30,
    now_sec: int | None = None,
    day_type: str | None = None,
    limit: int = 40,
) -> dict[str, Any]:
    """Return buses/trains scheduled to depart within ``horizon_minutes`` of Chennai IST now."""
    ist_sec, ist_label, ist_day = get_chennai_now()
    cur_sec = int(now_sec if now_sec is not None else ist_sec)
    day = day_type if day_type in ("weekday", "saturday", "sunday") else ist_day
    end_sec = cur_sec + max(1, int(horizon_minutes)) * 60

    resp: dict[str, Any] = {
        "mode": "scheduled_ist_clock",
        "current_ist_time": ist_label,
        "current_ist_seconds": cur_sec,
        "day_type": day,
        "horizon_minutes": int(horizon_minutes),
        "disclosure": "Scheduled Timetable (IST Clock) — shows trips scheduled to depart in the next window; not live GPS.",
        "departures": [],
    }
    target = Path(db_path)
    if not target.exists():
        return resp

    con = duckdb.connect(str(target), read_only=True)
    try:
        if not _table_exists(con, "stop_route_timetables"):
            return resp

        q_clean = (query or "").strip().lower()
        params: list[Any] = [day, cur_sec, end_sec]
        filter_sql = ""
        if q_clean:
            like_p = f"%{q_clean}%"
            filter_sql = "AND (LOWER(route_short_name) LIKE ? OR LOWER(route_long_name) LIKE ? OR LOWER(stop_name) LIKE ?)"
            params.extend([like_p, like_p, like_p])
        params.append(limit * 4)

        rows = con.execute(
            f"""
            SELECT
                stop_id, stop_name, stop_lat, stop_lon,
                route_id, route_short_name, route_long_name, operator_id, mode,
                dep_secs_list
            FROM stop_route_timetables
            WHERE day_type = ? AND last_dep_sec >= ? AND first_dep_sec <= ?
            {filter_sql}
            ORDER BY dep_count DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

        upcoming_rows: list[dict[str, Any]] = []
        for sid, sname, slat, slon, rid, rshort, rlong, op_id, mode, secs_list in rows:
            next_times = [int(t) for t in (secs_list or []) if cur_sec <= int(t) <= end_sec]
            if not next_times:
                continue
            first_next = next_times[0]
            wait_min = max(0, int(round((first_next - cur_sec) / 60.0)))
            upcoming_rows.append(
                {
                    "stop_id": sid,
                    "stop_name": sname,
                    "stop_lat": float(slat),
                    "stop_lon": float(slon),
                    "route_id": rid,
                    "route_short_name": rshort,
                    "route_long_name": rlong,
                    "operator_id": op_id,
                    "mode": mode,
                    "next_departure_time": _fmt_hhmm(first_next),
                    "wait_minutes": wait_min,
                    "upcoming_in_window": [_fmt_hhmm(t) for t in next_times[:5]],
                }
            )
        upcoming_rows.sort(key=lambda r: (r["wait_minutes"], r["route_short_name"]))
        resp["departures"] = upcoming_rows[:limit]
    finally:
        con.close()
    return resp


def main() -> None:
    parser = argparse.ArgumentParser(description="Build or query ASTER Lab transit timetables")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--qualified-dir", type=Path, default=DEFAULT_QUALIFIED_DIR)
    parser.add_argument("--build", action="store_true", help="Build timetable tables in DuckDB")
    parser.add_argument("--query", default="", help="Search query (bus/train no., name, or area)")
    parser.add_argument("--day-type", default="weekday", choices=["weekday", "saturday", "sunday"])
    args = parser.parse_args()

    if args.build:
        res = attach_timetable_tables(args.db_path, args.qualified_dir)
        print(json.dumps(res, indent=2))
    if args.query:
        res = search_timetables(args.db_path, args.query, day_type=args.day_type)
        print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
