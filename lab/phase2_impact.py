"""CMRL Phase 2 before-vs-after Metro access simulator & Lab intel table attacher.

Compares current operating ``CMRL_P1`` Metro stations against a simulated
``CMRL_P1 + CMRL_P2`` network (``data/qualified/cmrl_phase2_planned.json``) in
``EPSG:32644`` over ``gcc_wards.geojson`` and optional
``worldpop_chennai_100m.csv``.

Every output row is strictly tagged
``scenario="planned_under_construction_simulation"`` and is never merged into
operating service metrics.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import sys
from typing import Any, Iterable

import duckdb
from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.ops import transform as shapely_transform, unary_union
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.contracts import load_city_config
from core.feeder_audit import run_feeder_audit
from core.gtfs_screening import compute_stop_window_departures

METRIC_EPSG = "EPSG:32644"
SIMULATION_SCENARIO = "planned_under_construction_simulation"
SIMULATION_DISCLOSURE = (
    "SIMULATION ONLY (planned_under_construction_simulation): CMRL Phase 2 "
    "stations are planned or under construction. Incremental Metro area and "
    "modelled 2025 population gains are a before-vs-after planning simulation "
    "and must NEVER be merged into operating service coverage."
)


def _load_population_cells(
    wp_csv: Path,
    transformer: Transformer,
    unit_records: list[dict[str, Any]],
    unit_tree: STRtree | None,
) -> tuple[list[Point], list[float], list[int], dict[str, float], float]:
    pop_points: list[Point] = []
    pop_values: list[float] = []
    pop_unit_idx: list[int] = []
    unit_pop_totals: dict[str, float] = defaultdict(float)
    total_pop = 0.0

    if not wp_csv.exists() or unit_tree is None:
        return pop_points, pop_values, pop_unit_idx, unit_pop_totals, total_pop

    with wp_csv.open("r", encoding="utf-8") as handle:
        for cell in csv.DictReader(handle):
            pop_val = float(cell["population_modelled"])
            if cell.get("x_metric") and cell.get("y_metric"):
                xm = float(cell["x_metric"])
                ym = float(cell["y_metric"])
            else:
                xm, ym = transformer.transform(float(cell["lon"]), float(cell["lat"]))
            pt = Point(xm, ym)
            matched_unit = -1
            for idx in unit_tree.query(pt):
                u_idx = int(idx)
                if unit_records[u_idx]["geom"].contains(pt):
                    matched_unit = u_idx
                    unit_pop_totals[unit_records[u_idx]["unit_id"]] += pop_val
                    break
            pop_points.append(pt)
            pop_values.append(pop_val)
            pop_unit_idx.append(matched_unit)
            total_pop += pop_val

    return pop_points, pop_values, pop_unit_idx, unit_pop_totals, total_pop


def compute_phase2_impact(
    city_config_path: Path | str,
    qualified_dir: Path | str,
    radii: Iterable[int] = (400, 800, 1600),
) -> dict[str, Any]:
    """Simulate CMRL_P1 vs CMRL_P1 + CMRL_P2 Metro access in EPSG:32644.

    Computes incremental ward area and modelled 2025 population newly gaining
    Metro access per radius and per ward, strictly tagged
    ``scenario="planned_under_construction_simulation"``.
    """
    cfg_path = Path(city_config_path)
    q_dir = Path(qualified_dir)
    radii_tuple = tuple(int(r) for r in radii)
    if not radii_tuple or any(r <= 0 for r in radii_tuple):
        raise ValueError(f"Invalid radii: {radii_tuple}")

    cfg = load_city_config(cfg_path)
    if cfg.crs.metric_epsg != METRIC_EPSG:
        raise ValueError(
            f"compute_phase2_impact requires {METRIC_EPSG}, got {cfg.crs.metric_epsg}"
        )

    stops_path = q_dir / "gtfs_stops.json"
    phase2_path = q_dir / "cmrl_phase2_planned.json"
    wards_path = q_dir / "gcc_wards.geojson"
    wp_csv = q_dir / "worldpop_chennai_100m.csv"

    stops = json.loads(stops_path.read_text(encoding="utf-8"))
    phase2_doc = json.loads(phase2_path.read_text(encoding="utf-8"))
    wards_fc = json.loads(wards_path.read_text(encoding="utf-8"))

    transformer = Transformer.from_crs(
        cfg.crs.display_epsg, METRIC_EPSG, always_xy=True
    )

    p1_points: list[Point] = []
    for s in stops:
        if s.get("operator_id") != "CMRL_P1":
            continue
        if str(s.get("lifecycle", "operating")).strip().lower() != "operating":
            continue
        xm, ym = transformer.transform(float(s["stop_lon"]), float(s["stop_lat"]))
        p1_points.append(Point(xm, ym))

    p2_points: list[Point] = []
    for st in phase2_doc.get("stations", []):
        lifecycle = str(st.get("lifecycle", "")).strip().lower()
        if lifecycle != "planned_under_construction":
            raise ValueError(
                f"CMRL Phase 2 station {st.get('station_id')} must be tagged "
                f"lifecycle='planned_under_construction', got {lifecycle!r}"
            )
        xm, ym = transformer.transform(float(st["lon"]), float(st["lat"]))
        p2_points.append(Point(xm, ym))

    unit_records: list[dict[str, Any]] = []
    for feat in wards_fc.get("features", []):
        props = feat["properties"]
        geom_m = shapely_transform(transformer.transform, shape(feat["geometry"]))
        unit_records.append(
            {
                "unit_id": str(props["source_record_id"]),
                "ward_no": int(props["ward_no"]) if props.get("ward_no") is not None else None,
                "zone_no": str(props.get("zone_no", "")),
                "zone_name": str(props.get("zone_name", "")),
                "geom": geom_m,
                "area_m2": float(geom_m.area),
            }
        )

    unit_tree = STRtree([u["geom"] for u in unit_records]) if unit_records else None
    (
        pop_points,
        pop_values,
        pop_unit_idx,
        unit_pop_totals,
        total_pop,
    ) = _load_population_cells(wp_csv, transformer, unit_records, unit_tree)

    has_pop = bool(pop_points) and total_pop > 0.0
    pop_tree = STRtree(pop_points) if pop_points else None
    total_unit_area = sum(u["area_m2"] for u in unit_records) or 1.0

    summary_rows: list[dict[str, Any]] = []
    ward_rows: list[dict[str, Any]] = []
    top_benefiting_wards: dict[str, list[dict[str, Any]]] = {}

    combined_points = p1_points + p2_points

    for radius_m in radii_tuple:
        p1_union = (
            unary_union([pt.buffer(radius_m, quad_segs=12) for pt in p1_points])
            if p1_points
            else None
        )
        combined_union = (
            unary_union([pt.buffer(radius_m, quad_segs=12) for pt in combined_points])
            if combined_points
            else None
        )

        city_base_pop = 0.0
        city_comb_pop = 0.0
        ward_base_pop: dict[str, float] = defaultdict(float)
        ward_comb_pop: dict[str, float] = defaultdict(float)

        if pop_tree is not None:
            if p1_union is not None:
                for p_idx in pop_tree.query(p1_union, predicate="intersects"):
                    idx = int(p_idx)
                    val = pop_values[idx]
                    city_base_pop += val
                    u_idx = pop_unit_idx[idx]
                    if u_idx >= 0:
                        ward_base_pop[unit_records[u_idx]["unit_id"]] += val
            if combined_union is not None:
                for p_idx in pop_tree.query(combined_union, predicate="intersects"):
                    idx = int(p_idx)
                    val = pop_values[idx]
                    city_comb_pop += val
                    u_idx = pop_unit_idx[idx]
                    if u_idx >= 0:
                        ward_comb_pop[unit_records[u_idx]["unit_id"]] += val

        city_base_area = 0.0
        city_comb_area = 0.0
        wards_gaining = 0
        radius_ward_rows: list[dict[str, Any]] = []

        for u in unit_records:
            uid = u["unit_id"]
            u_area = u["area_m2"] or 1.0
            base_area = (
                float(u["geom"].intersection(p1_union).area)
                if p1_union is not None
                else 0.0
            )
            comb_area = (
                float(u["geom"].intersection(combined_union).area)
                if combined_union is not None
                else 0.0
            )
            inc_area = comb_area - base_area
            if inc_area < 1e-3:
                inc_area = 0.0

            city_base_area += base_area
            city_comb_area += comb_area
            if inc_area > 0.0:
                wards_gaining += 1

            u_pop = unit_pop_totals.get(uid, 0.0)
            if has_pop:
                w_base_pop = ward_base_pop.get(uid, 0.0)
                w_comb_pop = ward_comb_pop.get(uid, 0.0)
                w_inc_pop = max(0.0, w_comb_pop - w_base_pop)
                pop_modelled_out: float | None = round(u_pop, 1)
                base_pop_out: float | None = round(w_base_pop, 1)
                comb_pop_out: float | None = round(w_comb_pop, 1)
                inc_pop_out: float | None = round(w_inc_pop, 1)
                base_pop_pct: float | None = (
                    round(100.0 * w_base_pop / u_pop, 2) if u_pop > 0 else None
                )
                comb_pop_pct: float | None = (
                    round(100.0 * w_comb_pop / u_pop, 2) if u_pop > 0 else None
                )
                inc_pop_pct: float | None = (
                    round(100.0 * w_inc_pop / u_pop, 2) if u_pop > 0 else None
                )
            else:
                pop_modelled_out = None
                base_pop_out = None
                comb_pop_out = None
                inc_pop_out = None
                base_pop_pct = None
                comb_pop_pct = None
                inc_pop_pct = None

            row = {
                "scenario": SIMULATION_SCENARIO,
                "unit_id": uid,
                "ward_no": u["ward_no"],
                "zone_no": u["zone_no"],
                "zone_name": u["zone_name"],
                "radius_m": radius_m,
                "area_km2": round(u["area_m2"] / 1_000_000.0, 4),
                "baseline_area_km2": round(base_area / 1_000_000.0, 4),
                "combined_area_km2": round(comb_area / 1_000_000.0, 4),
                "incremental_area_km2": round(inc_area / 1_000_000.0, 4),
                "baseline_area_pct": round(100.0 * base_area / u_area, 2),
                "combined_area_pct": round(100.0 * comb_area / u_area, 2),
                "incremental_area_pct": round(100.0 * inc_area / u_area, 2),
                "population_modelled": pop_modelled_out,
                "baseline_population": base_pop_out,
                "combined_population": comb_pop_out,
                "incremental_population": inc_pop_out,
                "baseline_pop_pct": base_pop_pct,
                "combined_pop_pct": comb_pop_pct,
                "incremental_pop_pct": inc_pop_pct,
            }
            radius_ward_rows.append(row)

        radius_ward_rows.sort(
            key=lambda r: (
                -(r["incremental_population"] or 0.0),
                -r["incremental_area_km2"],
                -r["incremental_area_pct"],
                r["ward_no"] if r["ward_no"] is not None else 999999,
            )
        )
        ward_rows.extend(radius_ward_rows)
        top_benefiting_wards[str(radius_m)] = [
            r for r in radius_ward_rows if r["incremental_area_km2"] > 0.0
        ][:10]

        city_inc_area = max(0.0, city_comb_area - city_base_area)
        city_inc_pop = max(0.0, city_comb_pop - city_base_pop)

        summary_rows.append(
            {
                "scenario": SIMULATION_SCENARIO,
                "city_id": cfg.city_id,
                "metric_epsg": METRIC_EPSG,
                "radius_m": radius_m,
                "baseline_stations_count": len(p1_points),
                "phase2_stations_count": len(p2_points),
                "combined_stations_count": len(combined_points),
                "total_area_km2": round(total_unit_area / 1_000_000.0, 4),
                "baseline_area_km2": round(city_base_area / 1_000_000.0, 4),
                "combined_area_km2": round(city_comb_area / 1_000_000.0, 4),
                "incremental_area_km2": round(city_inc_area / 1_000_000.0, 4),
                "baseline_area_pct": round(100.0 * city_base_area / total_unit_area, 2),
                "combined_area_pct": round(100.0 * city_comb_area / total_unit_area, 2),
                "incremental_area_pct": round(100.0 * city_inc_area / total_unit_area, 2),
                "total_population_modelled": round(total_pop, 1) if has_pop else None,
                "baseline_population": round(city_base_pop, 1) if has_pop else None,
                "combined_population": round(city_comb_pop, 1) if has_pop else None,
                "incremental_population": round(city_inc_pop, 1) if has_pop else None,
                "baseline_pop_pct": round(100.0 * city_base_pop / total_pop, 2) if has_pop else None,
                "combined_pop_pct": round(100.0 * city_comb_pop / total_pop, 2) if has_pop else None,
                "incremental_pop_pct": round(100.0 * city_inc_pop / total_pop, 2) if has_pop else None,
                "wards_gaining_access_count": wards_gaining,
            }
        )

    return {
        "scenario": SIMULATION_SCENARIO,
        "disclosure": SIMULATION_DISCLOSURE,
        "city_id": cfg.city_id,
        "metric_epsg": METRIC_EPSG,
        "worldpop_attached": has_pop,
        "baseline_stations_count": len(p1_points),
        "phase2_stations_count": len(p2_points),
        "combined_stations_count": len(combined_points),
        "radii_metres": list(radii_tuple),
        "summary": summary_rows,
        "wards": ward_rows,
        "top_benefiting_wards": top_benefiting_wards,
    }


def attach_intel_tables(
    db_path: Path | str,
    city_config_path: Path | str,
    qualified_dir: Path | str,
    window_id: str = "weekday_am",
    feeder_radius_m: float = 250,
    radii: Iterable[int] = (400, 800, 1600),
) -> dict[str, Any]:
    """Run feeder audit + Phase 2 impact simulator and persist into DuckDB."""
    db_file = Path(db_path)
    cfg_path = Path(city_config_path)
    q_dir = Path(qualified_dir)

    cfg = load_city_config(cfg_path)
    stops = json.loads((q_dir / "gtfs_stops.json").read_text(encoding="utf-8"))
    calendar_rows = json.loads((q_dir / "gtfs_calendar.json").read_text(encoding="utf-8"))
    departures_csv = q_dir / "gtfs_stop_departures.csv"

    stop_window_metrics = compute_stop_window_departures(
        cfg=cfg,
        calendar_rows=calendar_rows,
        departures_csv_path=departures_csv,
        include_expired_calendars=True,
    )
    feeder_result = run_feeder_audit(
        cfg=cfg,
        stops=stops,
        stop_window_metrics=stop_window_metrics,
        window_id=window_id,
        feeder_radius_m=feeder_radius_m,
    )
    phase2_result = compute_phase2_impact(
        city_config_path=cfg_path,
        qualified_dir=q_dir,
        radii=radii,
    )

    db_file.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_file))
    try:
        con.execute("DROP TABLE IF EXISTS feeder_audit")
        con.execute(
            """
            CREATE TABLE feeder_audit (
                stop_id VARCHAR,
                stop_name VARCHAR,
                operator_id VARCHAR,
                mode VARCHAR,
                stop_lat DOUBLE,
                stop_lon DOUBLE,
                window_id VARCHAR,
                feeder_radius_m INTEGER,
                station_departures INTEGER,
                station_is_frequent BOOLEAN,
                nearby_bus_stops INTEGER,
                frequent_bus_stops INTEGER,
                nearest_bus_m DOUBLE,
                feeder_grade VARCHAR
            )
            """
        )
        if feeder_result["stations"]:
            con.executemany(
                "INSERT INTO feeder_audit VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        r["stop_id"],
                        r["stop_name"],
                        r["operator_id"],
                        r["mode"],
                        r["stop_lat"],
                        r["stop_lon"],
                        r["window_id"],
                        int(r["feeder_radius_m"]),
                        r["station_departures"],
                        r["station_is_frequent"],
                        r["nearby_bus_stops"],
                        r["frequent_bus_stops"],
                        r["nearest_bus_m"],
                        r["feeder_grade"],
                    )
                    for r in feeder_result["stations"]
                ],
            )

        con.execute("DROP TABLE IF EXISTS phase2_impact_summary")
        con.execute(
            """
            CREATE TABLE phase2_impact_summary (
                scenario VARCHAR,
                city_id VARCHAR,
                metric_epsg VARCHAR,
                radius_m INTEGER,
                baseline_stations_count INTEGER,
                phase2_stations_count INTEGER,
                combined_stations_count INTEGER,
                total_area_km2 DOUBLE,
                baseline_area_km2 DOUBLE,
                combined_area_km2 DOUBLE,
                incremental_area_km2 DOUBLE,
                baseline_area_pct DOUBLE,
                combined_area_pct DOUBLE,
                incremental_area_pct DOUBLE,
                total_population_modelled DOUBLE,
                baseline_population DOUBLE,
                combined_population DOUBLE,
                incremental_population DOUBLE,
                baseline_pop_pct DOUBLE,
                combined_pop_pct DOUBLE,
                incremental_pop_pct DOUBLE,
                wards_gaining_access_count INTEGER
            )
            """
        )
        if phase2_result["summary"]:
            con.executemany(
                "INSERT INTO phase2_impact_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        r["scenario"],
                        r["city_id"],
                        r["metric_epsg"],
                        r["radius_m"],
                        r["baseline_stations_count"],
                        r["phase2_stations_count"],
                        r["combined_stations_count"],
                        r["total_area_km2"],
                        r["baseline_area_km2"],
                        r["combined_area_km2"],
                        r["incremental_area_km2"],
                        r["baseline_area_pct"],
                        r["combined_area_pct"],
                        r["incremental_area_pct"],
                        r["total_population_modelled"],
                        r["baseline_population"],
                        r["combined_population"],
                        r["incremental_population"],
                        r["baseline_pop_pct"],
                        r["combined_pop_pct"],
                        r["incremental_pop_pct"],
                        r["wards_gaining_access_count"],
                    )
                    for r in phase2_result["summary"]
                ],
            )

        con.execute("DROP TABLE IF EXISTS phase2_impact_wards")
        con.execute(
            """
            CREATE TABLE phase2_impact_wards (
                scenario VARCHAR,
                unit_id VARCHAR,
                ward_no INTEGER,
                zone_no VARCHAR,
                zone_name VARCHAR,
                radius_m INTEGER,
                area_km2 DOUBLE,
                baseline_area_km2 DOUBLE,
                combined_area_km2 DOUBLE,
                incremental_area_km2 DOUBLE,
                baseline_area_pct DOUBLE,
                combined_area_pct DOUBLE,
                incremental_area_pct DOUBLE,
                population_modelled DOUBLE,
                baseline_population DOUBLE,
                combined_population DOUBLE,
                incremental_population DOUBLE,
                baseline_pop_pct DOUBLE,
                combined_pop_pct DOUBLE,
                incremental_pop_pct DOUBLE
            )
            """
        )
        if phase2_result["wards"]:
            con.executemany(
                "INSERT INTO phase2_impact_wards VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        r["scenario"],
                        r["unit_id"],
                        r["ward_no"],
                        r["zone_no"],
                        r["zone_name"],
                        r["radius_m"],
                        r["area_km2"],
                        r["baseline_area_km2"],
                        r["combined_area_km2"],
                        r["incremental_area_km2"],
                        r["baseline_area_pct"],
                        r["combined_area_pct"],
                        r["incremental_area_pct"],
                        r["population_modelled"],
                        r["baseline_population"],
                        r["combined_population"],
                        r["incremental_population"],
                        r["baseline_pop_pct"],
                        r["combined_pop_pct"],
                        r["incremental_pop_pct"],
                    )
                    for r in phase2_result["wards"]
                ],
            )
    finally:
        con.close()

    return {
        "db_path": str(db_file),
        "feeder_audit_summary": feeder_result["summary"],
        "feeder_audit_rows": len(feeder_result["stations"]),
        "phase2_scenario": phase2_result["scenario"],
        "phase2_summary": phase2_result["summary"],
        "phase2_wards_rows": len(phase2_result["wards"]),
        "worldpop_attached": phase2_result["worldpop_attached"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run feeder audit & CMRL Phase 2 impact simulator and persist to Lab DuckDB"
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=ROOT / "data" / "lab" / "aster_chennai_lab.duckdb",
    )
    parser.add_argument(
        "--city-config",
        type=Path,
        default=ROOT / "cities" / "chennai" / "city.config.json",
    )
    parser.add_argument(
        "--qualified-dir",
        type=Path,
        default=ROOT / "data" / "qualified",
    )
    parser.add_argument("--window-id", type=str, default="weekday_am")
    parser.add_argument("--feeder-radius-m", type=float, default=250.0)
    args = parser.parse_args()

    result = attach_intel_tables(
        db_path=args.db_path,
        city_config_path=args.city_config,
        qualified_dir=args.qualified_dir,
        window_id=args.window_id,
        feeder_radius_m=args.feeder_radius_m,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
