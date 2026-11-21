"""Lab-only congestion & scheduled-vs-observed headway/speed analytics.

Reads observed GTFS-RT snapshots from DuckDB ``gtfs_rt_observations``
(``source_key="chennai_gtfs_rt_snapshots"``) and computes:
  - Overall observed speed (km/h), delay (median/p90 seconds), and congestion level
  - Per-route delay, speed, and observed inter-arrival headway (minutes)
  - Spatial vehicle speed/delay points for the ASTER Lab Leaflet overlay

Strictly Lab-only (``ASTER_LAB_PRIVATE``): never fabricates live observations
and never enters ``dist-public/``.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path
import statistics
import sys
from typing import Any

import duckdb

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lab.gtfs_rt_poller import (
    COMPARISON_BASELINE,
    LATE_THRESHOLD_SECONDS,
    OBSERVATION_KIND,
    SOURCE_KEY,
    _table_exists,
)


def classify_congestion_level(
    median_speed_kmh: float | None,
    p90_delay_seconds: float | None,
) -> str:
    """Classify corridor/network congestion from observed speed & delay."""
    if median_speed_kmh is None and p90_delay_seconds is None:
        return "no_data"
    if (median_speed_kmh is not None and median_speed_kmh < 12.0) or (
        p90_delay_seconds is not None and p90_delay_seconds > 600.0
    ):
        return "severe"
    if (median_speed_kmh is not None and median_speed_kmh < 20.0) or (
        p90_delay_seconds is not None and p90_delay_seconds > 300.0
    ):
        return "moderate"
    return "free_flow"


def _parse_iso_epoch(ts: str | None) -> float | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _quantile(sorted_vals: list[float], q: float) -> float | None:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 2)
    idx = q * (len(sorted_vals) - 1)
    lo = int(idx)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = idx - lo
    return round(sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo]), 2)


def summarize_congestion(
    db_path: Path | str,
    late_threshold_seconds: float = LATE_THRESHOLD_SECONDS,
) -> dict[str, Any]:
    """Compute Lab-only observed speed, delay, and headway congestion metrics."""
    empty: dict[str, Any] = {
        "edition": "ASTER_LAB_PRIVATE",
        "source_key": SOURCE_KEY,
        "observation_kind": OBSERVATION_KIND,
        "comparison_baseline": COMPARISON_BASELINE,
        "status": "awaiting_authorized_feed",
        "disclosure": (
            "LAB-ONLY OBSERVED FEED (observed_lab_snapshot): Observed vehicle speeds, "
            "delays, and headways are kept strictly separate from static GTFS schedules "
            "and excluded from Public builds."
        ),
        "ingest_command": (
            ".venv/bin/python lab/gtfs_rt_poller.py --url <AUTHORIZED_GTFS_RT_JSON_URL>"
        ),
        "observed_count": 0,
        "speed_sample_count": 0,
        "delay_sample_count": 0,
        "median_speed_kmh": None,
        "p10_speed_kmh": None,
        "median_delay_seconds": None,
        "p90_delay_seconds": None,
        "late_share_pct": None,
        "congestion_level": "no_data",
        "by_route": [],
        "vehicle_points": [],
    }

    target = Path(db_path)
    if not target.exists():
        return empty

    con = duckdb.connect(str(target), read_only=True)
    try:
        if not _table_exists(con, "gtfs_rt_observations"):
            return empty

        cols = {
            c[0]
            for c in con.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'gtfs_rt_observations'"
            ).fetchall()
        }
        has_speed = "speed_mps" in cols
        speed_expr = "speed_mps" if has_speed else "NULL AS speed_mps"
        bearing_expr = "bearing" if "bearing" in cols else "NULL AS bearing"

        rows = con.execute(
            f"""
            SELECT
                record_type, feed_timestamp_utc, trip_id, route_id, stop_id,
                vehicle_id, delay_seconds, latitude, longitude,
                {speed_expr}, {bearing_expr}
            FROM gtfs_rt_observations
            WHERE source_key = ?
            ORDER BY feed_timestamp_utc NULLS LAST
            """,
            [SOURCE_KEY],
        ).fetchall()
    finally:
        con.close()

    if not rows:
        return empty

    all_speeds_kmh: list[float] = []
    all_delays: list[float] = []
    route_speeds: dict[str, list[float]] = defaultdict(list)
    route_delays: dict[str, list[float]] = defaultdict(list)
    route_stop_epochs: dict[tuple[str, str], list[float]] = defaultdict(list)
    route_counts: dict[str, int] = defaultdict(int)
    vehicle_points: list[dict[str, Any]] = []

    for (
        record_type,
        feed_ts,
        trip_id,
        route_id,
        stop_id,
        vehicle_id,
        delay_sec,
        lat,
        lon,
        speed_mps,
        bearing,
    ) in rows:
        rkey = route_id or "UNASSIGNED"
        route_counts[rkey] += 1

        speed_kmh = round(float(speed_mps) * 3.6, 2) if speed_mps is not None else None
        if speed_kmh is not None and speed_kmh >= 0.0:
            all_speeds_kmh.append(speed_kmh)
            route_speeds[rkey].append(speed_kmh)

        if delay_sec is not None:
            dval = float(delay_sec)
            all_delays.append(dval)
            route_delays[rkey].append(dval)

        epoch = _parse_iso_epoch(feed_ts)
        if epoch is not None and route_id and stop_id:
            route_stop_epochs[(route_id, stop_id)].append(epoch)

        if lat is not None and lon is not None:
            vehicle_points.append(
                {
                    "vehicle_id": vehicle_id or "",
                    "route_id": route_id or "",
                    "trip_id": trip_id or "",
                    "latitude": float(lat),
                    "longitude": float(lon),
                    "speed_kmh": speed_kmh,
                    "delay_seconds": round(float(delay_sec), 1) if delay_sec is not None else None,
                    "bearing": float(bearing) if bearing is not None else None,
                    "feed_timestamp_utc": feed_ts,
                }
            )

    all_speeds_kmh.sort()
    all_delays.sort()
    med_speed = _quantile(all_speeds_kmh, 0.5)
    p10_speed = _quantile(all_speeds_kmh, 0.1)
    med_delay = _quantile(all_delays, 0.5)
    p90_delay = _quantile(all_delays, 0.9)
    late_cnt = sum(1 for d in all_delays if d > late_threshold_seconds)
    late_share_pct = round(100.0 * late_cnt / len(all_delays), 2) if all_delays else None

    # Compute observed inter-arrival headway per route (minutes)
    route_headways: dict[str, list[float]] = defaultdict(list)
    for (rid, _sid), epochs in route_stop_epochs.items():
        epochs_sorted = sorted(set(epochs))
        for a, b in zip(epochs_sorted, epochs_sorted[1:]):
            gap_min = (b - a) / 60.0
            if 0.5 <= gap_min <= 180.0:
                route_headways[rid].append(gap_min)

    by_route: list[dict[str, Any]] = []
    for rkey, cnt in sorted(route_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        rs = sorted(route_speeds.get(rkey, []))
        rd = sorted(route_delays.get(rkey, []))
        rh = route_headways.get(rkey, [])
        r_med_speed = _quantile(rs, 0.5)
        r_med_delay = _quantile(rd, 0.5)
        r_p90_delay = _quantile(rd, 0.9)
        r_obs_hw = round(statistics.median(rh), 2) if rh else None
        by_route.append(
            {
                "route_id": rkey,
                "observed_count": cnt,
                "median_speed_kmh": r_med_speed,
                "median_delay_seconds": r_med_delay,
                "p90_delay_seconds": r_p90_delay,
                "observed_headway_min": r_obs_hw,
                "congestion_level": classify_congestion_level(r_med_speed, r_p90_delay),
            }
        )

    return {
        "edition": "ASTER_LAB_PRIVATE",
        "source_key": SOURCE_KEY,
        "observation_kind": OBSERVATION_KIND,
        "comparison_baseline": COMPARISON_BASELINE,
        "status": "active_lab_observations",
        "disclosure": empty["disclosure"],
        "ingest_command": empty["ingest_command"],
        "observed_count": len(rows),
        "speed_sample_count": len(all_speeds_kmh),
        "delay_sample_count": len(all_delays),
        "median_speed_kmh": med_speed,
        "p10_speed_kmh": p10_speed,
        "median_delay_seconds": med_delay,
        "p90_delay_seconds": p90_delay,
        "late_share_pct": late_share_pct,
        "congestion_level": classify_congestion_level(med_speed, p90_delay),
        "by_route": by_route[:50],
        "vehicle_points": vehicle_points[:500],
    }
