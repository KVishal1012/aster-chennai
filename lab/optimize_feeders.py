"""Optimize proposed MTC mini-bus feeder loops for isolated SRR/CMRL stations.

Reads ``feeder_audit``, ``stops``, and ``population_cells`` from
``data/lab/aster_chennai_lab.duckdb``, aggregates 100 m population cells into
500 m demand nodes, runs ``core.feeder_optimizer.optimize_feeder_network``
(OR-Tools CP-SAT + VRP), and persists ``proposed_feeder_loops`` into DuckDB.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys
from typing import Any

import duckdb
from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.contracts import load_city_config
from core.feeder_optimizer import optimize_feeder_network


def attach_optimized_feeders(
    db_path: Path,
    city_config_path: Path,
    max_hubs: int = 12,
    catchment_radius_m: float = 2000.0,
    max_loop_length_m: int = 7000,
) -> dict[str, Any]:
    cfg = load_city_config(city_config_path)
    to_wgs84 = Transformer.from_crs(cfg.crs.metric_epsg, cfg.crs.display_epsg, always_xy=True)

    con = duckdb.connect(str(db_path))
    try:
        # Deduplicate isolated/weak stations by station name (since GTFS has multiple platforms)
        rows = con.execute(
            """
            SELECT f.stop_id, f.stop_name, f.operator_id, f.feeder_grade,
                   s.stop_lat, s.stop_lon, s.x_metric, s.y_metric
            FROM feeder_audit f
            JOIN stops s ON f.stop_id = s.stop_id
            WHERE f.feeder_grade IN ('isolated', 'weak')
            ORDER BY CASE WHEN f.feeder_grade = 'isolated' THEN 0 ELSE 1 END, f.stop_name
            """
        ).fetchall()

        seen_names: set[str] = set()
        candidates: list[dict[str, Any]] = []
        for sid, sname, op_id, grade, lat, lon, xm, ym in rows:
            key = (sname or sid).strip().upper()
            if key in seen_names:
                continue
            seen_names.add(key)
            candidates.append(
                {
                    "stop_id": sid,
                    "stop_name": sname,
                    "operator_id": op_id,
                    "feeder_grade": grade,
                    "lat": float(lat),
                    "lon": float(lon),
                    "x_metric": float(xm),
                    "y_metric": float(ym),
                }
            )

        # Aggregate 100 m population cells into 500 m demand clusters for fast OR-Tools VRP
        pop_rows = con.execute(
            "SELECT x_metric, y_metric, population_modelled FROM population_cells WHERE population_modelled > 0"
        ).fetchall()

        buckets: dict[tuple[int, int], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
        for xm, ym, pop in pop_rows:
            bx = int(float(xm) // 500)
            by = int(float(ym) // 500)
            b = buckets[(bx, by)]
            b[0] += float(xm) * float(pop)
            b[1] += float(ym) * float(pop)
            b[2] += float(pop)

        demand_nodes: list[dict[str, Any]] = []
        for (bx, by), (wx, wy, total_pop) in buckets.items():
            if total_pop < 50.0:
                continue
            cx, cy = wx / total_pop, wy / total_pop
            lon, lat = to_wgs84.transform(cx, cy)
            demand_nodes.append(
                {
                    "id": f"DEM-{bx}_{by}",
                    "label": f"Cluster {bx},{by}",
                    "x_metric": cx,
                    "y_metric": cy,
                    "lon": float(lon),
                    "lat": float(lat),
                    "demand": total_pop,
                }
            )

        result = optimize_feeder_network(
            cfg=cfg,
            candidate_stations=candidates,
            demand_nodes=demand_nodes,
            max_hubs=max_hubs,
            catchment_radius_m=catchment_radius_m,
            max_loop_length_m=max_loop_length_m,
        )

        con.execute("DROP TABLE IF EXISTS proposed_feeder_loops")
        con.execute(
            """
            CREATE TABLE proposed_feeder_loops (
                scenario VARCHAR,
                hub_stop_id VARCHAR,
                hub_stop_name VARCHAR,
                hub_operator_id VARCHAR,
                feeder_grade_before VARCHAR,
                stops_visited INTEGER,
                estimated_road_length_km DOUBLE,
                estimated_cycle_minutes DOUBLE,
                demand_served_modelled DOUBLE,
                geometry_json VARCHAR
            )
            """
        )
        con.executemany(
            "INSERT INTO proposed_feeder_loops VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    l["scenario"],
                    l["hub_stop_id"],
                    l["hub_stop_name"],
                    l["hub_operator_id"],
                    l["feeder_grade_before"],
                    l["stops_visited"],
                    l["estimated_road_length_km"],
                    l["estimated_cycle_minutes"],
                    l["demand_served_modelled"],
                    json.dumps(l["geometry"]),
                )
                for l in result["loops"]
            ],
        )
    finally:
        con.close()

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Optimize MTC feeder loops with OR-Tools")
    parser.add_argument("--db-path", type=Path, default=ROOT / "data" / "lab" / "aster_chennai_lab.duckdb")
    parser.add_argument("--max-hubs", type=int, default=12)
    parser.add_argument("--max-loop-m", type=int, default=7000)
    args = parser.parse_args()
    res = attach_optimized_feeders(
        args.db_path,
        ROOT / "cities" / "chennai" / "city.config.json",
        max_hubs=args.max_hubs,
        max_loop_length_m=args.max_loop_m,
    )
    print(json.dumps({k: v for k, v in res.items() if k != "loops"}, indent=2))
    for l in res["loops"][:5]:
        print(
            f"  Loop @ {l['hub_stop_name']} ({l['hub_operator_id']}, {l['feeder_grade_before']}): "
            f"{l['estimated_road_length_km']} km, {l['estimated_cycle_minutes']} min, "
            f"~{int(l['demand_served_modelled']):,} residents"
        )


if __name__ == "__main__":
    main()
