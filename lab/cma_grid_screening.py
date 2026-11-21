"""Screen the 1 km^2 Outer-CMA metric grid and attach results to ASTER Lab DuckDB.

Persists ``outer_cma_grid_cells`` and ``screening_outer_cma_grid`` into
``data/lab/aster_chennai_lab.duckdb`` strictly separate from the 200 GCC wards.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys
from typing import Any

import duckdb

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.contracts import load_city_config
from core.gtfs_screening import compute_stop_window_departures, run_spatial_screening


def attach_cma_grid_tables(
    db_path: Path,
    city_config_path: Path,
    qualified_dir: Path,
) -> dict[str, Any]:
    """Run EPSG:32644 screening on ``cma_outer_grid_1km.geojson`` and persist to DuckDB."""
    cfg = load_city_config(city_config_path)
    grid_path = qualified_dir / "cma_outer_grid_1km.geojson"
    grid_fc = json.loads(grid_path.read_text(encoding="utf-8"))
    stops = json.loads((qualified_dir / "gtfs_stops.json").read_text(encoding="utf-8"))
    calendar_rows = json.loads((qualified_dir / "gtfs_calendar.json").read_text(encoding="utf-8"))
    departures_csv = qualified_dir / "gtfs_stop_departures.csv"

    # Use active CMRL official headway supplement if available
    sup_cal = qualified_dir / "cmrl_official_calendar.json"
    sup_dep = qualified_dir / "cmrl_official_departures.csv"
    supplements: list[Path] = []
    if sup_cal.exists() and sup_dep.exists():
        calendar_rows = list(calendar_rows) + json.loads(sup_cal.read_text(encoding="utf-8"))
        supplements.append(sup_dep)

    pop_cells: list[dict[str, Any]] | None = None
    wp_csv = qualified_dir / "worldpop_chennai_100m.csv"
    if wp_csv.exists():
        with wp_csv.open("r", encoding="utf-8") as f:
            pop_cells = list(csv.DictReader(f))

    swm = compute_stop_window_departures(
        cfg,
        calendar_rows,
        departures_csv,
        include_expired_calendars=not bool(supplements),
        supplement_departures_paths=supplements or None,
    )
    screening = run_spatial_screening(
        cfg=cfg,
        stops=stops,
        stop_window_metrics=swm,
        admin_units_geojson=grid_fc,
        population_cells=pop_cells,
    )

    con = duckdb.connect(str(db_path))
    try:
        con.execute("DROP TABLE IF EXISTS outer_cma_grid_cells")
        con.execute("DROP TABLE IF EXISTS screening_outer_cma_grid")

        con.execute(
            """
            CREATE TABLE outer_cma_grid_cells (
                unit_id VARCHAR,
                subregion VARCHAR,
                area_km2 DOUBLE,
                geometry_json VARCHAR
            )
            """
        )
        con.executemany(
            "INSERT INTO outer_cma_grid_cells VALUES (?, ?, ?, ?)",
            [
                (
                    f["properties"]["source_record_id"],
                    f["properties"]["zone_name"],
                    f["properties"]["area_km2"],
                    json.dumps(f["geometry"]),
                )
                for f in grid_fc["features"]
            ],
        )

        con.execute(
            """
            CREATE TABLE screening_outer_cma_grid (
                unit_id VARCHAR,
                subregion VARCHAR,
                window_id VARCHAR,
                radius_m INTEGER,
                area_km2 DOUBLE,
                any_service_area_pct DOUBLE,
                frequent_service_area_pct DOUBLE,
                population_modelled DOUBLE,
                any_service_pop_pct DOUBLE,
                frequent_service_pop_pct DOUBLE
            )
            """
        )
        con.executemany(
            "INSERT INTO screening_outer_cma_grid VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    r["unit_id"],
                    r["zone_name"],
                    r["window_id"],
                    r["radius_m"],
                    r["area_km2"],
                    r["any_service_area_pct"],
                    r["frequent_service_area_pct"],
                    r["population_modelled"],
                    r["any_service_pop_pct"],
                    r["frequent_service_pop_pct"],
                )
                for r in screening["unit_metrics"]
            ],
        )
    finally:
        con.close()

    return {
        "db_path": str(db_path),
        "grid_cells_count": len(grid_fc["features"]),
        "metrics_rows": len(screening["unit_metrics"]),
        "worldpop_attached": pop_cells is not None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Screen Outer-CMA 1 km^2 grid and attach to DuckDB")
    parser.add_argument("--db-path", type=Path, default=ROOT / "data" / "lab" / "aster_chennai_lab.duckdb")
    parser.add_argument("--qualified-dir", type=Path, default=ROOT / "data" / "qualified")
    args = parser.parse_args()
    res = attach_cma_grid_tables(
        args.db_path,
        ROOT / "cities" / "chennai" / "city.config.json",
        args.qualified_dir,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
