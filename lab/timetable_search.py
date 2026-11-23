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

    # Add synthetic official CMRL route rows so CMRL-OFFICIAL-C1/C2/IC have human names
    existing_rids = {r["route_id"] for r in routes}
    official_cmrl_routes = [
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
    ]
    for orow in official_cmrl_routes:
        if orow["route_id"] not in existing_rids:
            routes.append(orow)

    con = duckdb.connect(str(db_path))
    try:
        con.execute("DROP TABLE IF EXISTS _tmp_routes")
        con.execute("DROP TABLE IF EXISTS _tmp_stops")
        con.execute("DROP TABLE IF EXISTS _tmp_cals")
        con.execute("DROP TABLE IF EXISTS routes_catalog")
        con.execute("DROP TABLE IF EXISTS stop_route_timetables")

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
                route_id,
                service_id,
                operator_id,
                mode,
                CAST(departure_seconds AS INTEGER) AS dep_sec
            FROM read_csv_auto([{csv_sql}])
            WHERE lifecycle = 'operating'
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

        routes_cnt = con.execute("SELECT COUNT(*) FROM routes_catalog").fetchone()[0]
        timetables_cnt = con.execute("SELECT COUNT(*) FROM stop_route_timetables").fetchone()[0]
    finally:
        con.close()

    return {
        "db_path": str(db_path),
        "routes_catalog_rows": int(routes_cnt),
        "stop_route_timetables_rows": int(timetables_cnt),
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
                        }
                        for s in stop_samples
                    ],
                }
            )

        # 2. Search matching stops / area (by stop_name, route_short_name, or proximity to Tamil/English locality center)
        where_clauses = ["LOWER(stop_name) LIKE ?", "LOWER(REPLACE(route_short_name, ' ', '')) = ?"]
        params: list[Any] = [day, like_pat, compact]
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
            ORDER BY dep_count DESC, stop_name, route_short_name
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
                stops_grouped[sid] = {
                    "stop_id": sid,
                    "stop_name": sname,
                    "stop_lat": float(slat),
                    "stop_lon": float(slon),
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
