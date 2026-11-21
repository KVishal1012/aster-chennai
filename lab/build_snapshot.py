"""Build the local ASTER Lab DuckDB snapshot for Chennai.

Ingests qualified GTFS, GCC 200-ward boundaries, and optional WorldPop 100 m
cells, runs ``core.gtfs_screening`` in ``EPSG:32644``, and writes the local
Lab DuckDB ledger at ``data/lab/aster_chennai_lab.duckdb``.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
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
from core.gtfs_screening import compute_stop_window_departures, run_spatial_screening


def build_lab_snapshot(
    qualified_dir: Path,
    db_path: Path,
    city_config_path: Path,
) -> dict[str, Any]:
    cfg = load_city_config(city_config_path)

    gtfs_receipt = json.loads((qualified_dir / "gtfs_receipt.json").read_text(encoding="utf-8"))
    gtfs_exclusions = json.loads((qualified_dir / "gtfs_exclusions.json").read_text(encoding="utf-8"))
    stops = json.loads((qualified_dir / "gtfs_stops.json").read_text(encoding="utf-8"))
    calendar_rows = json.loads((qualified_dir / "gtfs_calendar.json").read_text(encoding="utf-8"))
    departures_csv = qualified_dir / "gtfs_stop_departures.csv"

    wards_receipt = json.loads((qualified_dir / "wards_receipt.json").read_text(encoding="utf-8"))
    wards_exclusions = json.loads((qualified_dir / "wards_exclusions.json").read_text(encoding="utf-8"))
    wards_fc = json.loads((qualified_dir / "gcc_wards.geojson").read_text(encoding="utf-8"))

    pop_cells: list[dict[str, Any]] | None = None
    worldpop_receipt: dict[str, Any] | None = None
    wp_csv = qualified_dir / "worldpop_chennai_100m.csv"
    wp_rcpt = qualified_dir / "worldpop_receipt.json"
    if wp_csv.exists() and wp_rcpt.exists():
        worldpop_receipt = json.loads(wp_rcpt.read_text(encoding="utf-8"))
        with wp_csv.open("r", encoding="utf-8") as f:
            pop_cells = list(csv.DictReader(f))

    cma_outer_fc: dict[str, Any] | None = None
    cma_outer_path = qualified_dir / "cma_outer.geojson"
    if cma_outer_path.exists():
        cma_outer_fc = json.loads(cma_outer_path.read_text(encoding="utf-8"))

    cmrl_official_cal_path = qualified_dir / "cmrl_official_calendar.json"
    cmrl_official_dep_path = qualified_dir / "cmrl_official_departures.csv"
    cmrl_official_rcpt_path = qualified_dir / "cmrl_official_receipt.json"
    cmrl_official_receipt: dict[str, Any] | None = None
    active_calendar_rows = list(calendar_rows)
    active_supplements: list[Path] = []
    if cmrl_official_cal_path.exists() and cmrl_official_dep_path.exists():
        active_calendar_rows.extend(
            json.loads(cmrl_official_cal_path.read_text(encoding="utf-8"))
        )
        active_supplements.append(cmrl_official_dep_path)
        if cmrl_official_rcpt_path.exists():
            cmrl_official_receipt = json.loads(
                cmrl_official_rcpt_path.read_text(encoding="utf-8")
            )

    stop_window_all = compute_stop_window_departures(
        cfg, calendar_rows, departures_csv, include_expired_calendars=True
    )
    stop_window_active = compute_stop_window_departures(
        cfg,
        active_calendar_rows,
        departures_csv,
        include_expired_calendars=False,
        supplement_departures_paths=active_supplements or None,
    )
    screening_modes = {
        "all_including_expired": run_spatial_screening(
            cfg=cfg,
            stops=stops,
            stop_window_metrics=stop_window_all,
            admin_units_geojson=wards_fc,
            population_cells=pop_cells,
        ),
        "active_only": run_spatial_screening(
            cfg=cfg,
            stops=stops,
            stop_window_metrics=stop_window_active,
            admin_units_geojson=wards_fc,
            population_cells=pop_cells,
        ),
    }

    outer_cma_screening_modes: dict[str, dict[str, Any]] | None = None
    if cma_outer_fc is not None:
        outer_cma_screening_modes = {
            "all_including_expired": run_spatial_screening(
                cfg=cfg,
                stops=stops,
                stop_window_metrics=stop_window_all,
                admin_units_geojson=cma_outer_fc,
                population_cells=pop_cells,
            ),
            "active_only": run_spatial_screening(
                cfg=cfg,
                stops=stops,
                stop_window_metrics=stop_window_active,
                admin_units_geojson=cma_outer_fc,
                population_cells=pop_cells,
            ),
        }

    stop_window_metrics = stop_window_all
    screening = screening_modes["all_including_expired"]

    transformer = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )

    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    con = duckdb.connect(str(db_path))
    try:
        con.execute(
            """
            CREATE TABLE snapshot_meta (
                city_id VARCHAR,
                metric_epsg VARCHAR,
                built_at_utc VARCHAR,
                edition VARCHAR,
                worldpop_attached BOOLEAN
            )
            """
        )
        con.execute(
            "INSERT INTO snapshot_meta VALUES (?, ?, ?, ?, ?)",
            [
                cfg.city_id,
                cfg.crs.metric_epsg,
                datetime.now(timezone.utc).isoformat(),
                "ASTER_LAB_PRIVATE",
                pop_cells is not None,
            ],
        )

        con.execute(
            """
            CREATE TABLE source_receipts (
                source_key VARCHAR,
                retrieved_at_utc VARCHAR,
                sha256 VARCHAR,
                byte_size BIGINT,
                upstream_url VARCHAR,
                licence VARCHAR,
                row_count_input BIGINT,
                row_count_accepted BIGINT,
                row_count_excluded BIGINT
            )
            """
        )
        receipts_list = [gtfs_receipt["receipt"], wards_receipt["receipt"]]
        if worldpop_receipt:
            receipts_list.append(worldpop_receipt["receipt"])
        if cmrl_official_receipt:
            receipts_list.append(cmrl_official_receipt["receipt"])
        con.executemany(
            "INSERT INTO source_receipts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    r["source_key"],
                    r["retrieved_at_utc"],
                    r["sha256"],
                    r["byte_size"],
                    r["upstream_url"],
                    r["licence"],
                    r["row_count_input"],
                    r["row_count_accepted"],
                    r["row_count_excluded"],
                )
                for r in receipts_list
            ],
        )

        con.execute(
            """
            CREATE TABLE exclusions_ledger (
                source_key VARCHAR,
                source_record_id VARCHAR,
                reason_code VARCHAR,
                detail VARCHAR
            )
            """
        )
        all_exclusions = gtfs_exclusions + wards_exclusions
        con.executemany(
            "INSERT INTO exclusions_ledger VALUES (?, ?, ?, ?)",
            [
                (e["source_key"], e["source_record_id"], e["reason_code"], e["detail"])
                for e in all_exclusions
            ],
        )

        con.execute(
            """
            CREATE TABLE wards (
                unit_id VARCHAR,
                ward_no INTEGER,
                zone_no VARCHAR,
                zone_name VARCHAR,
                area_km2 DOUBLE,
                geometry_provenance VARCHAR,
                geometry_json VARCHAR
            )
            """
        )
        con.executemany(
            "INSERT INTO wards VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    f["properties"]["source_record_id"],
                    f["properties"]["ward_no"],
                    f["properties"]["zone_no"],
                    f["properties"]["zone_name"],
                    f["properties"]["area_km2"],
                    f["properties"]["geometry_provenance"],
                    json.dumps(f["geometry"]),
                )
                for f in wards_fc["features"]
            ],
        )

        con.execute(
            """
            CREATE TABLE stops (
                stop_id VARCHAR,
                stop_name VARCHAR,
                operator_id VARCHAR,
                stop_lat DOUBLE,
                stop_lon DOUBLE,
                x_metric DOUBLE,
                y_metric DOUBLE,
                weekday_am_dep INTEGER,
                weekday_pm_dep INTEGER,
                saturday_midday_dep INTEGER,
                late_evening_dep INTEGER,
                weekday_am_frequent BOOLEAN
            )
            """
        )
        stop_rows = []
        for s in stops:
            sid = s["stop_id"]
            xm, ym = transformer.transform(float(s["stop_lon"]), float(s["stop_lat"]))
            wmap = stop_window_metrics.get(sid, {})
            stop_rows.append(
                (
                    sid,
                    s["stop_name"],
                    s["operator_id"],
                    float(s["stop_lat"]),
                    float(s["stop_lon"]),
                    float(xm),
                    float(ym),
                    wmap.get("weekday_am", {}).get("departures", 0),
                    wmap.get("weekday_pm", {}).get("departures", 0),
                    wmap.get("saturday_midday", {}).get("departures", 0),
                    wmap.get("late_evening", {}).get("departures", 0),
                    bool(wmap.get("weekday_am", {}).get("is_frequent", False)),
                )
            )
        con.executemany(
            "INSERT INTO stops VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            stop_rows,
        )

        con.execute(
            """
            CREATE TABLE expired_calendars (
                service_id VARCHAR,
                start_date VARCHAR,
                end_date VARCHAR
            )
            """
        )
        con.executemany(
            "INSERT INTO expired_calendars VALUES (?, ?, ?)",
            [
                (c["service_id"], c["start_date"], c["end_date"])
                for c in gtfs_receipt.get("expired_calendars", [])
            ],
        )

        con.execute(
            """
            CREATE TABLE screening_city_summary (
                calendar_mode VARCHAR,
                city_id VARCHAR,
                metric_epsg VARCHAR,
                window_id VARCHAR,
                window_label VARCHAR,
                radius_m INTEGER,
                active_stops_count INTEGER,
                frequent_stops_count INTEGER,
                admin_area_any_pct DOUBLE,
                admin_area_frequent_pct DOUBLE,
                population_any_pct DOUBLE,
                population_frequent_pct DOUBLE
            )
            """
        )
        for mode_key, scr in screening_modes.items():
            con.executemany(
                "INSERT INTO screening_city_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        mode_key,
                        r["city_id"],
                        r["metric_epsg"],
                        r["window_id"],
                        r["window_label"],
                        r["radius_m"],
                        r["active_stops_count"],
                        r["frequent_stops_count"],
                        r["admin_area_any_pct"],
                        r["admin_area_frequent_pct"],
                        r["population_any_pct"],
                        r["population_frequent_pct"],
                    )
                    for r in scr["city_summary"]
                ],
            )

        con.execute(
            """
            CREATE TABLE screening_operator_summary (
                calendar_mode VARCHAR,
                city_id VARCHAR,
                metric_epsg VARCHAR,
                operator_id VARCHAR,
                window_id VARCHAR,
                window_label VARCHAR,
                radius_m INTEGER,
                active_stops_count INTEGER,
                frequent_stops_count INTEGER,
                admin_area_any_pct DOUBLE,
                admin_area_frequent_pct DOUBLE,
                population_any_pct DOUBLE,
                population_frequent_pct DOUBLE
            )
            """
        )
        for mode_key, scr in screening_modes.items():
            con.executemany(
                "INSERT INTO screening_operator_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        mode_key,
                        r["city_id"],
                        r["metric_epsg"],
                        r["operator_id"],
                        r["window_id"],
                        r["window_label"],
                        r["radius_m"],
                        r["active_stops_count"],
                        r["frequent_stops_count"],
                        r["admin_area_any_pct"],
                        r["admin_area_frequent_pct"],
                        r["population_any_pct"],
                        r["population_frequent_pct"],
                    )
                    for r in scr.get("operator_summary", [])
                ],
            )

        con.execute(
            """
            CREATE TABLE screening_ward_metrics (
                calendar_mode VARCHAR,
                unit_id VARCHAR,
                ward_no INTEGER,
                zone_no VARCHAR,
                zone_name VARCHAR,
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
        for mode_key, scr in screening_modes.items():
            con.executemany(
                "INSERT INTO screening_ward_metrics VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        mode_key,
                        r["unit_id"],
                        r["ward_no"],
                        r["zone_no"],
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
                    for r in scr["unit_metrics"]
                ],
            )

        outer_cma_summary_all: list[dict[str, Any]] = []
        if outer_cma_screening_modes is not None and cma_outer_fc is not None:
            outer_features = cma_outer_fc.get("features", [])
            outer_jurisdiction_id = (
                outer_features[0]["properties"].get("jurisdiction_id", "in-tn-cma-other")
                if outer_features
                else "in-tn-cma-other"
            )
            con.execute(
                """
                CREATE TABLE screening_outer_cma_summary (
                    calendar_mode VARCHAR,
                    jurisdiction_id VARCHAR,
                    unit_id VARCHAR,
                    city_id VARCHAR,
                    metric_epsg VARCHAR,
                    window_id VARCHAR,
                    window_label VARCHAR,
                    radius_m INTEGER,
                    area_km2 DOUBLE,
                    population_modelled DOUBLE,
                    active_stops_count INTEGER,
                    frequent_stops_count INTEGER,
                    admin_area_any_pct DOUBLE,
                    admin_area_frequent_pct DOUBLE,
                    population_any_pct DOUBLE,
                    population_frequent_pct DOUBLE
                )
                """
            )
            for mode_key, scr in outer_cma_screening_modes.items():
                unit_by_key = {
                    (u["window_id"], u["radius_m"]): u
                    for u in scr["unit_metrics"]
                }
                rows_to_insert = []
                for r in scr["city_summary"]:
                    u = unit_by_key.get((r["window_id"], r["radius_m"]))
                    if u is None:
                        continue
                    row_dict = {
                        "calendar_mode": mode_key,
                        "jurisdiction_id": outer_jurisdiction_id,
                        "unit_id": u["unit_id"],
                        "city_id": r["city_id"],
                        "metric_epsg": r["metric_epsg"],
                        "window_id": r["window_id"],
                        "window_label": r["window_label"],
                        "radius_m": r["radius_m"],
                        "area_km2": u["area_km2"],
                        "population_modelled": u["population_modelled"],
                        "active_stops_count": r["active_stops_count"],
                        "frequent_stops_count": r["frequent_stops_count"],
                        "admin_area_any_pct": u["any_service_area_pct"],
                        "admin_area_frequent_pct": u["frequent_service_area_pct"],
                        "population_any_pct": u["any_service_pop_pct"],
                        "population_frequent_pct": u["frequent_service_pop_pct"],
                    }
                    if mode_key == "all_including_expired":
                        outer_cma_summary_all.append(row_dict)
                    rows_to_insert.append(
                        (
                            row_dict["calendar_mode"],
                            row_dict["jurisdiction_id"],
                            row_dict["unit_id"],
                            row_dict["city_id"],
                            row_dict["metric_epsg"],
                            row_dict["window_id"],
                            row_dict["window_label"],
                            row_dict["radius_m"],
                            row_dict["area_km2"],
                            row_dict["population_modelled"],
                            row_dict["active_stops_count"],
                            row_dict["frequent_stops_count"],
                            row_dict["admin_area_any_pct"],
                            row_dict["admin_area_frequent_pct"],
                            row_dict["population_any_pct"],
                            row_dict["population_frequent_pct"],
                        )
                    )
                con.executemany(
                    "INSERT INTO screening_outer_cma_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    rows_to_insert,
                )

        if pop_cells:
            con.execute(
                """
                CREATE TABLE population_cells (
                    cell_id VARCHAR,
                    lon DOUBLE,
                    lat DOUBLE,
                    x_metric DOUBLE,
                    y_metric DOUBLE,
                    population_modelled DOUBLE,
                    ward_no VARCHAR
                )
                """
            )
            con.executemany(
                "INSERT INTO population_cells VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        c["cell_id"],
                        float(c["lon"]),
                        float(c["lat"]),
                        float(c["x_metric"]),
                        float(c["y_metric"]),
                        float(c["population_modelled"]),
                        c["ward_no"],
                    )
                    for c in pop_cells
                ],
            )
    finally:
        con.close()

    return {
        "db_path": str(db_path),
        "city_summary": screening["city_summary"],
        "operator_summary": screening.get("operator_summary", []),
        "outer_cma_summary": outer_cma_summary_all,
        "stops_count": len(stops),
        "wards_count": len(wards_fc["features"]),
        "exclusions_count": len(all_exclusions),
        "worldpop_attached": pop_cells is not None,
        "outer_cma_attached": cma_outer_fc is not None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build ASTER Lab DuckDB snapshot for Chennai")
    parser.add_argument("--qualified-dir", type=Path, default=ROOT / "data" / "qualified")
    parser.add_argument("--db-path", type=Path, default=ROOT / "data" / "lab" / "aster_chennai_lab.duckdb")
    args = parser.parse_args()

    result = build_lab_snapshot(
        args.qualified_dir,
        args.db_path,
        ROOT / "cities" / "chennai" / "city.config.json",
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
