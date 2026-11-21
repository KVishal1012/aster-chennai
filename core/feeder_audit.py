"""City-agnostic rapid-transit to bus feeder connectivity audit.

Projects transit stops into the city's configured ``crs.metric_epsg`` and
evaluates bus feeder availability within a configurable walking radius around
each operating rapid-transit station (``metro``, ``suburban_rail``,
``elevated_rail``) using ``shapely.strtree.STRtree``.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

from pyproj import Transformer
from shapely.geometry import Point
from shapely.strtree import STRtree

from core.contracts import CityConfig

RAPID_TRANSIT_MODES: frozenset[str] = frozenset(
    {"metro", "suburban_rail", "elevated_rail"}
)
BUS_MODE = "bus"
FEEDER_GRADES: tuple[str, ...] = ("strong", "moderate", "weak", "isolated")
_GRADE_SORT_RANK: dict[str, int] = {
    "isolated": 0,
    "weak": 1,
    "moderate": 2,
    "strong": 3,
}


def assign_feeder_grade(nearby_bus_stops: int, frequent_bus_stops: int) -> str:
    """Classify rapid-transit station bus feeder connectivity.

    Grades:
    - ``strong``: >= 3 frequent bus stops within the feeder radius.
    - ``moderate``: 1-2 frequent bus stops within the feeder radius.
    - ``weak``: >= 1 bus stop (none frequent) within the feeder radius.
    - ``isolated``: 0 bus stops within the feeder radius.
    """
    if frequent_bus_stops >= 3:
        return "strong"
    if frequent_bus_stops >= 1:
        return "moderate"
    if nearby_bus_stops >= 1:
        return "weak"
    return "isolated"


def _resolve_stop_operator(
    stop: dict[str, Any],
    stop_window_metrics: dict[str, dict[str, dict[str, Any]]],
    window_id: str,
    operating_modes: dict[str, str],
) -> str | None:
    op_id = stop.get("operator_id")
    if op_id:
        return str(op_id)
    sid = str(stop.get("stop_id", ""))
    win_ops = stop_window_metrics.get(sid, {}).get(window_id, {}).get("operators", [])
    for candidate in win_ops:
        cand_str = str(candidate)
        if cand_str in operating_modes:
            return cand_str
    return str(win_ops[0]) if win_ops else None


def run_feeder_audit(
    cfg: CityConfig,
    stops: Iterable[dict[str, Any]],
    stop_window_metrics: dict[str, dict[str, dict[str, Any]]],
    window_id: str = "weekday_am",
    feeder_radius_m: float = 250,
) -> dict[str, Any]:
    """Audit bus feeder access around operating rapid-transit stations.

    Parameters
    ----------
    cfg:
        Validated ``CityConfig`` supplying ``crs.display_epsg``,
        ``crs.metric_epsg``, and ``transit_operators``.
    stops:
        Iterable of stop dicts containing ``stop_id``, ``stop_lat``,
        ``stop_lon``, and (optionally) ``stop_name``, ``operator_id``,
        ``lifecycle``.
    stop_window_metrics:
        Output of ``compute_stop_window_departures`` mapping
        ``stop_id -> window_id -> metrics`` (including ``is_frequent``).
    window_id:
        Screening window identifier (default ``"weekday_am"``).
    feeder_radius_m:
        Metric walking radius in metres around each rapid-transit station
        (default ``250``).
    """
    radius = float(feeder_radius_m)
    if radius <= 0:
        raise ValueError(f"feeder_radius_m must be positive, got {feeder_radius_m}")

    operating_modes: dict[str, str] = {}
    non_operating_operators: set[str] = set()
    for op in cfg.transit_operators:
        op_id = str(op["operator_id"])
        lifecycle = str(op.get("lifecycle", "operating")).strip().lower()
        if lifecycle != "operating":
            non_operating_operators.add(op_id)
            continue
        operating_modes[op_id] = str(op.get("mode", "")).strip().lower()

    transformer = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )

    rapid_stations: list[dict[str, Any]] = []
    bus_stops: list[dict[str, Any]] = []

    for stop in stops:
        lifecycle = str(stop.get("lifecycle", "operating")).strip().lower()
        if lifecycle != "operating":
            continue

        sid = str(stop["stop_id"])
        op_id = _resolve_stop_operator(
            stop, stop_window_metrics, window_id, operating_modes
        )
        if not op_id or op_id in non_operating_operators:
            continue
        mode = operating_modes.get(op_id)
        if mode not in RAPID_TRANSIT_MODES and mode != BUS_MODE:
            continue

        lat = float(stop["stop_lat"])
        lon = float(stop["stop_lon"])
        xm, ym = transformer.transform(lon, lat)
        pt = Point(xm, ym)
        win_metrics = stop_window_metrics.get(sid, {}).get(window_id, {})

        if mode in RAPID_TRANSIT_MODES:
            rapid_stations.append(
                {
                    "stop_id": sid,
                    "stop_name": str(stop.get("stop_name") or sid),
                    "operator_id": op_id,
                    "mode": mode,
                    "stop_lat": lat,
                    "stop_lon": lon,
                    "x_metric": float(xm),
                    "y_metric": float(ym),
                    "point": pt,
                    "station_departures": int(win_metrics.get("departures", 0)),
                    "station_is_frequent": bool(win_metrics.get("is_frequent", False)),
                }
            )
        elif mode == BUS_MODE:
            bus_stops.append(
                {
                    "stop_id": sid,
                    "operator_id": op_id,
                    "point": pt,
                    "is_frequent": bool(win_metrics.get("is_frequent", False)),
                }
            )

    bus_points = [b["point"] for b in bus_stops]
    bus_tree = STRtree(bus_points) if bus_points else None

    grade_counts: dict[str, int] = {g: 0 for g in FEEDER_GRADES}
    by_mode: dict[str, dict[str, int]] = defaultdict(
        lambda: {"total": 0, "strong": 0, "moderate": 0, "weak": 0, "isolated": 0}
    )
    by_operator: dict[str, dict[str, Any]] = {}
    station_rows: list[dict[str, Any]] = []

    for st in rapid_stations:
        pt = st["point"]
        nearby_bus = 0
        frequent_bus = 0
        nearest_bus_m: float | None = None

        if bus_tree is not None:
            search_geom = pt.buffer(radius)
            for idx in bus_tree.query(search_geom):
                bus_idx = int(idx)
                if pt.distance(bus_points[bus_idx]) <= radius:
                    nearby_bus += 1
                    if bus_stops[bus_idx]["is_frequent"]:
                        frequent_bus += 1
            nearest_idx = int(bus_tree.nearest(pt))
            nearest_bus_m = round(float(pt.distance(bus_points[nearest_idx])), 1)

        grade = assign_feeder_grade(nearby_bus, frequent_bus)
        grade_counts[grade] += 1
        by_mode[st["mode"]]["total"] += 1
        by_mode[st["mode"]][grade] += 1

        op_bucket = by_operator.setdefault(
            st["operator_id"],
            {
                "mode": st["mode"],
                "total": 0,
                "strong": 0,
                "moderate": 0,
                "weak": 0,
                "isolated": 0,
            },
        )
        op_bucket["total"] += 1
        op_bucket[grade] += 1

        station_rows.append(
            {
                "stop_id": st["stop_id"],
                "stop_name": st["stop_name"],
                "operator_id": st["operator_id"],
                "mode": st["mode"],
                "stop_lat": st["stop_lat"],
                "stop_lon": st["stop_lon"],
                "window_id": window_id,
                "feeder_radius_m": int(radius) if radius.is_integer() else radius,
                "station_departures": st["station_departures"],
                "station_is_frequent": st["station_is_frequent"],
                "nearby_bus_stops": nearby_bus,
                "frequent_bus_stops": frequent_bus,
                "nearest_bus_m": nearest_bus_m,
                "feeder_grade": grade,
            }
        )

    station_rows.sort(
        key=lambda r: (
            _GRADE_SORT_RANK[r["feeder_grade"]],
            r["frequent_bus_stops"],
            r["nearby_bus_stops"],
            r["stop_name"],
            r["stop_id"],
        )
    )

    return {
        "city_id": cfg.city_id,
        "metric_epsg": cfg.crs.metric_epsg,
        "window_id": window_id,
        "feeder_radius_m": int(radius) if radius.is_integer() else radius,
        "summary": {
            "total_stations": len(station_rows),
            "strong": grade_counts["strong"],
            "moderate": grade_counts["moderate"],
            "weak": grade_counts["weak"],
            "isolated": grade_counts["isolated"],
            "by_mode": dict(sorted(by_mode.items())),
            "by_operator": dict(sorted(by_operator.items())),
        },
        "stations": station_rows,
    }
