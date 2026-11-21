"""City-agnostic GTFS frequency & metric spatial ring screening engine.

All spatial buffers, areas, and population-weighted coverage joins execute in
the city's configured ``crs.metric_epsg`` (never ``EPSG:4326`` or ``EPSG:3857``).
Planned/under-construction operators are strictly excluded from operating
service metrics.
"""

from __future__ import annotations

from collections import defaultdict
import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.ops import transform as shapely_transform, unary_union
from shapely.strtree import STRtree

from core.contracts import CityConfig


@dataclass(frozen=True)
class ScreeningWindow:
    window_id: str
    label: str
    day_type: str
    start_hour: int
    end_hour: int

    @property
    def duration_hours(self) -> float:
        return max(float(self.end_hour - self.start_hour), 1.0)


def parse_screening_windows(cfg: CityConfig) -> tuple[ScreeningWindow, ...]:
    """Extract ScreeningWindow definitions from a validated CityConfig."""
    raw_windows = cfg.raw.get("screening_defaults", {}).get("windows", [])
    if not raw_windows:
        raise ValueError(f"CityConfig {cfg.city_id} defines no screening_defaults.windows")
    return tuple(
        ScreeningWindow(
            window_id=w["window_id"],
            label=w.get("label", w["window_id"]),
            day_type=w["day_type"],
            start_hour=int(w["start_hour"]),
            end_hour=int(w["end_hour"]),
        )
        for w in raw_windows
    )


def _service_active_for_day_type(cal: dict[str, Any], day_type: str) -> bool:
    if day_type == "weekday":
        return int(cal.get("wednesday", 0)) == 1
    if day_type == "saturday":
        return int(cal.get("saturday", 0)) == 1
    if day_type == "sunday":
        return int(cal.get("sunday", 0)) == 1
    raise ValueError(f"Unsupported screening day_type: {day_type}")


def compute_stop_window_departures(
    cfg: CityConfig,
    calendar_rows: Iterable[dict[str, Any]],
    departures_csv_path: Path,
    include_expired_calendars: bool = True,
    supplement_departures_paths: list[Path] | None = None,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Count scheduled operating departures per stop and screening window.

    Returns ``{stop_id: {window_id: {"departures": int, "departures_per_hour": float,
    "is_frequent": bool, "operators": list[str], "uses_expired_calendar": bool}}}``.
    """
    windows = parse_screening_windows(cfg)
    frequent_min = float(
        cfg.raw.get("screening_defaults", {}).get("frequent_departures_per_hour_min", 4)
    )

    active_services_by_window: dict[str, set[str]] = {}
    cal_list = list(calendar_rows)
    expired_sids = {
        c["service_id"] for c in cal_list if c.get("is_expired_against_utc_today")
    }
    for w in windows:
        active_services_by_window[w.window_id] = {
            c["service_id"]
            for c in cal_list
            if _service_active_for_day_type(c, w.day_type)
            and (include_expired_calendars or c["service_id"] not in expired_sids)
        }

    window_bounds = [
        (w.window_id, w.start_hour * 3600, w.end_hour * 3600, w.duration_hours, active_services_by_window[w.window_id])
        for w in windows
    ]

    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    ops: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    expired_hits: dict[str, dict[str, bool]] = defaultdict(lambda: defaultdict(bool))

    csv_paths = [departures_csv_path]
    if supplement_departures_paths:
        csv_paths.extend(p for p in supplement_departures_paths if p.exists())

    for csv_path in csv_paths:
        with csv_path.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if row.get("lifecycle", "operating") != "operating":
                    continue
                stop_id = row["stop_id"]
                sid = row["service_id"]
                op_id = row.get("operator_id", "UNKNOWN")
                dep_sec = int(row["departure_seconds"])
                is_exp = sid in expired_sids
                for win_id, start_s, end_s, _, active_sids in window_bounds:
                    if sid in active_sids and start_s <= dep_sec < end_s:
                        counts[stop_id][win_id] += 1
                        ops[stop_id][win_id].add(op_id)
                        if is_exp:
                            expired_hits[stop_id][win_id] = True

    result: dict[str, dict[str, dict[str, Any]]] = {}
    for stop_id, win_counts in counts.items():
        result[stop_id] = {}
        for w in windows:
            dep_count = win_counts.get(w.window_id, 0)
            dph = round(dep_count / w.duration_hours, 2)
            result[stop_id][w.window_id] = {
                "departures": dep_count,
                "departures_per_hour": dph,
                "is_frequent": dph >= frequent_min,
                "operators": sorted(ops[stop_id].get(w.window_id, set())),
                "uses_expired_calendar": expired_hits[stop_id].get(w.window_id, False),
            }
    return result


def run_spatial_screening(
    cfg: CityConfig,
    stops: list[dict[str, Any]],
    stop_window_metrics: dict[str, dict[str, dict[str, Any]]],
    admin_units_geojson: dict[str, Any],
    population_cells: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run metric-CRS ring screening (400m/800m/1600m) across windows & admin units."""
    windows = parse_screening_windows(cfg)
    transformer = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )

    # Project stops to metric CRS
    stop_points_metric: dict[str, Point] = {}
    stop_operator_fallback: dict[str, str] = {}
    for s in stops:
        sid = s["stop_id"]
        xm, ym = transformer.transform(float(s["stop_lon"]), float(s["stop_lat"]))
        stop_points_metric[sid] = Point(xm, ym)
        if s.get("operator_id"):
            stop_operator_fallback[sid] = str(s["operator_id"])

    # Project admin units (wards) to metric CRS
    unit_records = []
    for feat in admin_units_geojson.get("features", []):
        props = feat["properties"]
        geom_m = shapely_transform(transformer.transform, shape(feat["geometry"]))
        unit_records.append(
            {
                "unit_id": props["source_record_id"],
                "ward_no": props.get("ward_no"),
                "zone_no": props.get("zone_no", ""),
                "zone_name": props.get("zone_name", ""),
                "geom": geom_m,
                "area_m2": geom_m.area,
            }
        )

    unit_tree = STRtree([u["geom"] for u in unit_records]) if unit_records else None

    # Build population STRtree in metric CRS if provided
    pop_points = []
    pop_values = []
    pop_unit_idx: list[int] = []
    unit_pop_totals: dict[str, float] = defaultdict(float)
    total_pop = 0.0

    if population_cells and unit_tree is not None:
        for cell in population_cells:
            xm = float(cell["x_metric"])
            ym = float(cell["y_metric"])
            pop = float(cell["population_modelled"])
            pt = Point(xm, ym)
            matched_unit = -1
            for idx in unit_tree.query(pt):
                if unit_records[idx]["geom"].contains(pt):
                    matched_unit = idx
                    unit_pop_totals[unit_records[idx]["unit_id"]] += pop
                    break
            pop_points.append(pt)
            pop_values.append(pop)
            pop_unit_idx.append(matched_unit)
            total_pop += pop

    # Discover all operators dynamically from stop_window_metrics and stops
    all_operators = sorted(
        {
            op_id
            for wmap in stop_window_metrics.values()
            for m in wmap.values()
            for op_id in m.get("operators", [])
        }
        | set(stop_operator_fallback.values())
    )

    pop_tree = STRtree(pop_points) if pop_points else None
    unit_metrics_out: list[dict[str, Any]] = []
    city_summary_out: list[dict[str, Any]] = []
    operator_summary_out: list[dict[str, Any]] = []

    for w in windows:
        active_sids = [
            sid
            for sid, wmap in stop_window_metrics.items()
            if sid in stop_points_metric and wmap.get(w.window_id, {}).get("departures", 0) > 0
        ]
        frequent_sids = [
            sid
            for sid in active_sids
            if stop_window_metrics[sid][w.window_id]["is_frequent"]
        ]
        frequent_sid_set = set(frequent_sids)

        op_active_sids: dict[str, list[str]] = defaultdict(list)
        op_frequent_sids: dict[str, list[str]] = defaultdict(list)
        for sid in active_sids:
            ops = stop_window_metrics[sid][w.window_id].get("operators") or [
                stop_operator_fallback.get(sid, "UNKNOWN")
            ]
            for op_id in ops:
                op_active_sids[op_id].append(sid)
                if sid in frequent_sid_set:
                    op_frequent_sids[op_id].append(sid)

        for radius_m in cfg.radii_metres:
            buffers_by_sid = {
                sid: stop_points_metric[sid].buffer(radius_m, quad_segs=12)
                for sid in active_sids
            }
            any_buffers = [buffers_by_sid[sid] for sid in active_sids]
            freq_buffers = [buffers_by_sid[sid] for sid in frequent_sids]

            any_union = unary_union(any_buffers) if any_buffers else None
            freq_union = unary_union(freq_buffers) if freq_buffers else None

            # Population coverage via STRtree over buffer unions
            any_pop_covered = 0.0
            freq_pop_covered = 0.0
            unit_any_pop: dict[str, float] = defaultdict(float)
            unit_freq_pop: dict[str, float] = defaultdict(float)

            if pop_tree is not None:
                if any_union is not None:
                    for p_idx in pop_tree.query(any_union, predicate="intersects"):
                        p_val = pop_values[p_idx]
                        any_pop_covered += p_val
                        u_idx = pop_unit_idx[p_idx]
                        if u_idx >= 0:
                            unit_any_pop[unit_records[u_idx]["unit_id"]] += p_val
                if freq_union is not None:
                    for p_idx in pop_tree.query(freq_union, predicate="intersects"):
                        p_val = pop_values[p_idx]
                        freq_pop_covered += p_val
                        u_idx = pop_unit_idx[p_idx]
                        if u_idx >= 0:
                            unit_freq_pop[unit_records[u_idx]["unit_id"]] += p_val

            total_unit_area = sum(u["area_m2"] for u in unit_records) or 1.0
            total_any_area = 0.0
            total_freq_area = 0.0

            for u in unit_records:
                uid = u["unit_id"]
                u_area = u["area_m2"] or 1.0
                any_area = u["geom"].intersection(any_union).area if any_union is not None else 0.0
                freq_area = u["geom"].intersection(freq_union).area if freq_union is not None else 0.0
                total_any_area += any_area
                total_freq_area += freq_area
                u_pop = unit_pop_totals.get(uid, 0.0)

                unit_metrics_out.append(
                    {
                        "unit_id": uid,
                        "ward_no": u["ward_no"],
                        "zone_no": u["zone_no"],
                        "zone_name": u["zone_name"],
                        "window_id": w.window_id,
                        "radius_m": radius_m,
                        "area_km2": round(u["area_m2"] / 1_000_000.0, 4),
                        "any_service_area_pct": round(100.0 * any_area / u_area, 2),
                        "frequent_service_area_pct": round(100.0 * freq_area / u_area, 2),
                        "population_modelled": round(u_pop, 1),
                        "any_service_pop_pct": round(100.0 * unit_any_pop[uid] / u_pop, 2) if u_pop > 0 else None,
                        "frequent_service_pop_pct": round(100.0 * unit_freq_pop[uid] / u_pop, 2) if u_pop > 0 else None,
                    }
                )

            city_summary_out.append(
                {
                    "city_id": cfg.city_id,
                    "metric_epsg": cfg.crs.metric_epsg,
                    "window_id": w.window_id,
                    "window_label": w.label,
                    "radius_m": radius_m,
                    "active_stops_count": len(active_sids),
                    "frequent_stops_count": len(frequent_sids),
                    "admin_area_any_pct": round(100.0 * total_any_area / total_unit_area, 2),
                    "admin_area_frequent_pct": round(100.0 * total_freq_area / total_unit_area, 2),
                    "population_any_pct": round(100.0 * any_pop_covered / total_pop, 2) if total_pop > 0 else None,
                    "population_frequent_pct": round(100.0 * freq_pop_covered / total_pop, 2) if total_pop > 0 else None,
                }
            )

            # Per-operator breakdown for this window & radius
            for op_id in all_operators:
                o_active = op_active_sids.get(op_id, [])
                o_freq = op_frequent_sids.get(op_id, [])
                op_any_union = (
                    unary_union([buffers_by_sid[sid] for sid in o_active])
                    if o_active
                    else None
                )
                op_freq_union = (
                    unary_union([buffers_by_sid[sid] for sid in o_freq])
                    if o_freq
                    else None
                )

                op_any_area = 0.0
                op_freq_area = 0.0
                if unit_tree is not None:
                    if op_any_union is not None:
                        for u_idx in unit_tree.query(op_any_union, predicate="intersects"):
                            op_any_area += unit_records[u_idx]["geom"].intersection(op_any_union).area
                    if op_freq_union is not None:
                        for u_idx in unit_tree.query(op_freq_union, predicate="intersects"):
                            op_freq_area += unit_records[u_idx]["geom"].intersection(op_freq_union).area

                op_any_pop = 0.0
                op_freq_pop = 0.0
                if pop_tree is not None:
                    if op_any_union is not None:
                        for p_idx in pop_tree.query(op_any_union, predicate="intersects"):
                            op_any_pop += pop_values[p_idx]
                    if op_freq_union is not None:
                        for p_idx in pop_tree.query(op_freq_union, predicate="intersects"):
                            op_freq_pop += pop_values[p_idx]

                operator_summary_out.append(
                    {
                        "city_id": cfg.city_id,
                        "metric_epsg": cfg.crs.metric_epsg,
                        "operator_id": op_id,
                        "window_id": w.window_id,
                        "window_label": w.label,
                        "radius_m": radius_m,
                        "active_stops_count": len(o_active),
                        "frequent_stops_count": len(o_freq),
                        "admin_area_any_pct": round(100.0 * op_any_area / total_unit_area, 2),
                        "admin_area_frequent_pct": round(100.0 * op_freq_area / total_unit_area, 2),
                        "population_any_pct": round(100.0 * op_any_pop / total_pop, 2) if total_pop > 0 else None,
                        "population_frequent_pct": round(100.0 * op_freq_pop / total_pop, 2) if total_pop > 0 else None,
                    }
                )

    return {
        "city_id": cfg.city_id,
        "metric_epsg": cfg.crs.metric_epsg,
        "radii_metres": list(cfg.radii_metres),
        "city_summary": city_summary_out,
        "operator_summary": operator_summary_out,
        "unit_metrics": unit_metrics_out,
    }
