"""Export receipt-bound Chennai Metro Region outer local bodies and extended 1 km^2 grid.

Computes scheduled GTFS walk-access metrics (all calendars + active only) and
modelled WorldPop 2025 population coverage across the 11 OSM admin_level=6
outer local bodies and the extended 1 km^2 metric grid covering Outer CMA and
extended MTC / Suburban Rail corridors.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.ops import transform as shapely_transform
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.contracts import load_city_config
from core.gtfs_screening import compute_stop_window_departures, run_spatial_screening

DEFAULT_BODIES_OUT = ROOT / "data" / "public_archive" / "chennai_metro_local_bodies.json"
DEFAULT_GRID_OUT = ROOT / "data" / "public_archive" / "chennai_outer_cma_grid.json"


def _round_coords(obj: Any, digits: int = 4) -> Any:
    if isinstance(obj, list):
        if obj and isinstance(obj[0], (int, float)):
            return [round(float(v), digits) for v in obj]
        return [_round_coords(item, digits) for item in obj]
    return obj


def _simplify_geom(geom_dict: dict[str, Any], tolerance: float = 0.0006, digits: int = 4) -> dict[str, Any]:
    g = shape(geom_dict).simplify(tolerance, preserve_topology=True)
    if g.is_empty:
        return {"type": geom_dict["type"], "coordinates": _round_coords(geom_dict["coordinates"], digits)}
    from shapely.geometry import mapping
    m = mapping(g)
    return {
        "type": m["type"],
        "coordinates": _round_coords(m["coordinates"], digits),
    }


def _load_population_cells(csv_path: Path) -> list[dict[str, Any]]:
    cells: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            cells.append(
                {
                    "x_metric": float(row["x_metric"]),
                    "y_metric": float(row["y_metric"]),
                    "population_modelled": float(row["population_modelled"]),
                }
            )
    return cells


def _index_stops_to_bodies(
    stops: list[dict[str, Any]],
    bodies_fc: dict[str, Any],
    display_epsg: str,
    metric_epsg: str,
) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Map each GTFS stop_id to its containing outer local body unit_id."""
    to_metric = Transformer.from_crs(display_epsg, metric_epsg, always_xy=True)
    body_geoms = []
    body_uids = []
    for feat in bodies_fc.get("features", []):
        body_geoms.append(shapely_transform(to_metric.transform, shape(feat["geometry"])))
        body_uids.append(feat["properties"]["source_record_id"])
    tree = STRtree(body_geoms) if body_geoms else None
    stops_by_uid: dict[str, list[str]] = defaultdict(list)
    uid_by_stop: dict[str, str] = {}
    if tree is None:
        return stops_by_uid, uid_by_stop

    for s in stops:
        lon, lat = s.get("stop_lon"), s.get("stop_lat")
        if lon is None or lat is None:
            continue
        xm, ym = to_metric.transform(float(lon), float(lat))
        pt = Point(xm, ym)
        for cand_idx in tree.query(pt):
            if body_geoms[cand_idx].contains(pt):
                uid = body_uids[cand_idx]
                sid = str(s["stop_id"])
                stops_by_uid[uid].append(sid)
                uid_by_stop[sid] = uid
                break
    return stops_by_uid, uid_by_stop


def _aggregate_ring_summary(
    bodies_rows: list[dict[str, Any]],
    stops_by_uid: dict[str, list[str]],
    swm_by_cal: dict[str, dict[str, dict[str, dict[str, Any]]]],
    windows: list[dict[str, Any]],
    radii: list[int],
) -> dict[str, dict[str, dict[str, dict[str, Any]]]]:
    """Compute area-weighted & population-weighted summaries per ring & calendar/window/radius."""
    ring_groups = {
        "outer_cma": [b for b in bodies_rows if b["ring"] == "outer_cma"],
        "extended_metro": [b for b in bodies_rows if b["ring"] == "extended_metro"],
        "outer_all": list(bodies_rows),
    }
    out: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
    for ring_key, group in ring_groups.items():
        if not group:
            continue
        ring_sids = [sid for b in group for sid in stops_by_uid.get(b["unit_id"], [])]
        total_area = sum(float(b.get("area_km2") or 0.0) for b in group) or 1.0
        total_pop = sum(float(b.get("population_modelled") or 0.0) for b in group)
        ring_node: dict[str, Any] = {
            "bodies_count": len(group),
            "total_area_km2": round(total_area, 2),
            "total_population_modelled": round(total_pop, 1) if total_pop > 0 else None,
        }
        for cal_mode, swm in swm_by_cal.items():
            cal_map: dict[str, dict[str, dict[str, Any]]] = {}
            for w in windows:
                wid = w["window_id"]
                active_stops = 0
                freq_stops = 0
                for sid in ring_sids:
                    sm = swm.get(sid, {}).get(wid)
                    if sm and sm.get("departures", 0) > 0:
                        active_stops += 1
                        if sm.get("is_frequent"):
                            freq_stops += 1
                rad_map: dict[str, dict[str, Any]] = {}
                for r in radii:
                    r_key = str(r)
                    any_area_sum = 0.0
                    freq_area_sum = 0.0
                    any_pop_sum = 0.0
                    freq_pop_sum = 0.0
                    pop_denom = 0.0
                    for b in group:
                        a = float(b.get("area_km2") or 0.0)
                        p = float(b.get("population_modelled") or 0.0)
                        m = b["metrics"].get(cal_mode, {}).get(wid, {}).get(r_key, {})
                        any_area_sum += a * float(m.get("any_service_area_pct") or 0.0)
                        freq_area_sum += a * float(m.get("frequent_service_area_pct") or 0.0)
                        if p > 0 and m.get("any_service_pop_pct") is not None:
                            pop_denom += p
                            any_pop_sum += p * float(m.get("any_service_pop_pct") or 0.0)
                            freq_pop_sum += p * float(m.get("frequent_service_pop_pct") or 0.0)
                    rad_map[r_key] = {
                        "area_any_pct": round(any_area_sum / total_area, 2),
                        "area_freq_pct": round(freq_area_sum / total_area, 2),
                        "pop_any_pct": round(any_pop_sum / pop_denom, 2) if pop_denom > 0 else None,
                        "pop_freq_pct": round(freq_pop_sum / pop_denom, 2) if pop_denom > 0 else None,
                        "active_stops_count": active_stops,
                        "frequent_stops_count": freq_stops,
                    }
                cal_map[wid] = rad_map
            ring_node[cal_mode] = cal_map
        out[ring_key] = ring_node
    return out


def export_metro_region_public(
    qualified_dir: Path,
    city_config_path: Path,
    bodies_out_path: Path = DEFAULT_BODIES_OUT,
    grid_out_path: Path = DEFAULT_GRID_OUT,
) -> dict[str, Any]:
    """Screen 11 outer local bodies + extended 1 km^2 grid and write compact public JSON."""
    cfg = load_city_config(city_config_path)
    bodies_fc = json.loads((qualified_dir / "metro_local_bodies.geojson").read_text(encoding="utf-8"))
    lb_receipt = json.loads((qualified_dir / "metro_local_bodies_receipt.json").read_text(encoding="utf-8"))
    gtfs_receipt = json.loads((qualified_dir / "gtfs_receipt.json").read_text(encoding="utf-8"))
    wards_receipt = json.loads((qualified_dir / "wards_receipt.json").read_text(encoding="utf-8"))
    cma_receipt = json.loads((qualified_dir / "cma_outer_receipt.json").read_text(encoding="utf-8"))

    grid_path = qualified_dir / "metro_region_grid_1km.geojson"
    if not grid_path.exists():
        grid_path = qualified_dir / "cma_outer_grid_1km.geojson"
    grid_fc = json.loads(grid_path.read_text(encoding="utf-8"))

    stops = json.loads((qualified_dir / "gtfs_stops.json").read_text(encoding="utf-8"))
    stop_by_id = {str(s["stop_id"]): s for s in stops}
    calendar_rows = json.loads((qualified_dir / "gtfs_calendar.json").read_text(encoding="utf-8"))
    departures_csv = qualified_dir / "gtfs_stop_departures.csv"

    cmrl_cal_path = qualified_dir / "cmrl_official_calendar.json"
    cmrl_dep_path = qualified_dir / "cmrl_official_departures.csv"
    cmrl_rcpt_path = qualified_dir / "cmrl_official_receipt.json"
    cmrl_sha: str | None = None
    active_calendar = list(calendar_rows)
    supplements: list[Path] = []
    if cmrl_cal_path.exists() and cmrl_dep_path.exists():
        active_calendar.extend(json.loads(cmrl_cal_path.read_text(encoding="utf-8")))
        supplements.append(cmrl_dep_path)
        if cmrl_rcpt_path.exists():
            cmrl_rcpt = json.loads(cmrl_rcpt_path.read_text(encoding="utf-8"))
            cmrl_sha = cmrl_rcpt.get("receipt", cmrl_rcpt).get("sha256")

    wp_metro_csv = qualified_dir / "worldpop_chennai_metro_100m.csv"
    wp_fallback_csv = qualified_dir / "worldpop_chennai_100m.csv"
    wp_path = wp_metro_csv if wp_metro_csv.exists() else wp_fallback_csv
    pop_cells = _load_population_cells(wp_path) if wp_path.exists() else None

    swm_all = compute_stop_window_departures(
        cfg,
        active_calendar,
        departures_csv,
        include_expired_calendars=True,
        supplement_departures_paths=supplements or None,
    )
    swm_active = compute_stop_window_departures(
        cfg,
        active_calendar,
        departures_csv,
        include_expired_calendars=False,
        supplement_departures_paths=supplements or None,
    )

    # 1. Screen 11 outer local bodies
    lb_screen_all = run_spatial_screening(
        cfg=cfg,
        stops=stops,
        stop_window_metrics=swm_all,
        admin_units_geojson=bodies_fc,
        population_cells=pop_cells,
    )
    lb_screen_active = run_spatial_screening(
        cfg=cfg,
        stops=stops,
        stop_window_metrics=swm_active,
        admin_units_geojson=bodies_fc,
        population_cells=pop_cells,
    )

    stops_by_uid, _ = _index_stops_to_bodies(
        stops, bodies_fc, cfg.crs.display_epsg, cfg.crs.metric_epsg
    )

    lb_metrics: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
    lb_pop: dict[str, float | None] = {}
    for cal_name, scr in (("all_including_expired", lb_screen_all), ("active_only", lb_screen_active)):
        for row in scr["unit_metrics"]:
            uid = row["unit_id"]
            if uid not in lb_pop or (row.get("population_modelled") or 0) > (lb_pop.get(uid) or 0):
                lb_pop[uid] = row.get("population_modelled")
            lb_metrics.setdefault(uid, {}).setdefault(cal_name, {}).setdefault(row["window_id"], {})[
                str(row["radius_m"])
            ] = {
                "any_service_area_pct": row["any_service_area_pct"],
                "frequent_service_area_pct": row["frequent_service_area_pct"],
                "any_service_pop_pct": row.get("any_service_pop_pct"),
                "frequent_service_pop_pct": row.get("frequent_service_pop_pct"),
            }

    windows = cfg.raw["screening_defaults"]["windows"]
    radii = [int(r) for r in cfg.radii_metres]
    bodies_out: list[dict[str, Any]] = []

    for feat in bodies_fc.get("features", []):
        props = feat["properties"]
        uid = props["source_record_id"]
        sids = stops_by_uid.get(uid, [])
        # Top 6 highest-departure stops inside this outer local body + operating modes
        scored_stops: list[tuple[int, str]] = []
        ops_set: set[str] = set()
        for sid in sids:
            st = stop_by_id.get(sid)
            if st and st.get("operator_id"):
                ops_set.add(str(st["operator_id"]))
            win_map = swm_all.get(sid, {})
            total_dep = sum(int(v.get("departures") or 0) for v in win_map.values())
            for wid, v in win_map.items():
                for op in v.get("operators") or []:
                    ops_set.add(str(op))
            if st and st.get("stop_name"):
                scored_stops.append((total_dep, str(st["stop_name"]).strip()))
        scored_stops.sort(key=lambda x: (-x[0], x[1]))
        key_stops: list[str] = []
        seen_names: set[str] = set()
        for _, sname in scored_stops:
            norm = sname.lower()
            if norm not in seen_names:
                seen_names.add(norm)
                key_stops.append(sname)
            if len(key_stops) >= 6:
                break

        stop_counts: dict[str, dict[str, dict[str, int]]] = {}
        for cal_name, swm in (("all_including_expired", swm_all), ("active_only", swm_active)):
            cal_counts: dict[str, dict[str, int]] = {}
            for w in windows:
                wid = w["window_id"]
                act = 0
                frq = 0
                for sid in sids:
                    sm = swm.get(sid, {}).get(wid)
                    if sm and sm.get("departures", 0) > 0:
                        act += 1
                        if sm.get("is_frequent"):
                            frq += 1
                cal_counts[wid] = {"active_stops_count": act, "frequent_stops_count": frq}
            stop_counts[cal_name] = cal_counts

        locs_en = list(props.get("localities") or [])
        locs_ta = list(props.get("localities_local") or [])
        search_tokens = [
            props["local_body_id"],
            props["name"],
            props.get("name_local", ""),
            *locs_en,
            *locs_ta,
            *key_stops,
        ]
        bodies_out.append(
            {
                "id": props["local_body_id"],
                "unit_id": uid,
                "name": props["name"],
                "name_local": props.get("name_local", ""),
                "ring": props["ring"],
                "jurisdiction_id": props["jurisdiction_id"],
                "osm_relation_id": props.get("osm_relation_id"),
                "area_km2": round(float(props.get("area_km2") or 0.0), 2),
                "population_modelled": lb_pop.get(uid),
                "centroid_wgs84": props.get("centroid_wgs84"),
                "localities": locs_en,
                "localities_local": locs_ta,
                "localities_search": " ".join(t for t in search_tokens if t),
                "key_stops": key_stops,
                "operating_modes": sorted(ops_set),
                "stop_counts": stop_counts,
                "metrics": lb_metrics.get(uid, {}),
                "geometry": _simplify_geom(feat["geometry"], tolerance=0.0006, digits=4),
            }
        )

    regional_summary = _aggregate_ring_summary(
        bodies_out,
        stops_by_uid,
        {"all_including_expired": swm_all, "active_only": swm_active},
        windows,
        radii,
    )

    gtfs_sha = gtfs_receipt.get("receipt", gtfs_receipt)["sha256"]
    wards_sha = wards_receipt.get("receipt", wards_receipt)["sha256"]
    cma_sha = cma_receipt.get("receipt", cma_receipt)["sha256"]
    osm_metro_sha = lb_receipt.get("receipt", lb_receipt)["sha256"]

    bodies_payload = {
        "schema_version": "aster-public-metro-bodies/v1",
        "city_id": cfg.city_id,
        "source_key": "osm_chennai_metro_boundaries",
        "licence": "ODbL-1.0 (© OpenStreetMap contributors)",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "disclosure": (
            "Outer Chennai Metro Region sub-district boundaries (OSM admin_level=6, ODbL-1.0) "
            "outside the 200 GCC wards, plus scheduled GTFS walk-access coverage and modelled "
            "2025 WorldPop estimates (CC-BY-4.0, not official census counts)."
        ),
        "bound_receipts": {
            "gtfs_sha256": gtfs_sha,
            "wards_sha256": wards_sha,
            "cmrl_official_sha256": cmrl_sha,
            "osm_metro_sha256": osm_metro_sha,
        },
        "regional_summary": regional_summary,
        "bodies": bodies_out,
    }
    bodies_out_path.parent.mkdir(parents=True, exist_ok=True)
    bodies_out_path.write_text(
        json.dumps(bodies_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    # 2. Screen extended 1 km^2 metric grid (keeping all_including_expired compact structure)
    grid_screen = run_spatial_screening(
        cfg=cfg,
        stops=stops,
        stop_window_metrics=swm_all,
        admin_units_geojson=grid_fc,
        population_cells=pop_cells,
    )
    g_metrics: dict[str, dict[str, dict[str, list[Any]]]] = {}
    g_pop: dict[str, float | None] = {}
    for row in grid_screen["unit_metrics"]:
        uid = row["unit_id"]
        if uid not in g_pop:
            g_pop[uid] = row.get("population_modelled")
        g_metrics.setdefault(uid, {}).setdefault(row["window_id"], {})[
            str(row["radius_m"])
        ] = [
            row["any_service_area_pct"],
            row["frequent_service_area_pct"],
            row.get("frequent_service_pop_pct"),
        ]

    by_window_radius: dict[str, dict[str, dict[str, Any]]] = {}
    for srow in grid_screen["city_summary"]:
        by_window_radius.setdefault(srow["window_id"], {})[str(srow["radius_m"])] = {
            "any_area_pct": srow["admin_area_any_pct"],
            "freq_area_pct": srow["admin_area_frequent_pct"],
            "any_pop_pct": srow.get("population_any_pct"),
            "freq_pop_pct": srow.get("population_frequent_pct"),
        }

    window_order = [w["window_id"] for w in windows]
    radius_order = [str(r) for r in radii]
    subregions_sorted = sorted(
        {str(feat["properties"].get("zone_name") or "Outer Metro") for feat in grid_fc.get("features", [])}
    )
    subregion_idx_map = {name: i for i, name in enumerate(subregions_sorted)}

    def _round_opt(val: Any, digits: int = 1) -> float | None:
        return round(float(val), digits) if val is not None else None

    cells_out: list[dict[str, Any]] = []
    total_grid_area = 0.0
    total_grid_pop = 0.0
    for feat in grid_fc.get("features", []):
        props = feat["properties"]
        uid = props["source_record_id"]
        subregion = str(props.get("zone_name") or "Outer Metro")
        area_km2 = round(float(props.get("area_km2") or 0.0), 2)
        total_grid_area += area_km2
        upop = g_pop.get(uid)
        if upop is not None:
            total_grid_pop += float(upop)
        geom = feat["geometry"]
        uid_metrics = g_metrics.get(uid, {})
        flat_m: list[list[Any]] = []
        for wid in window_order:
            wmap = uid_metrics.get(wid, {})
            for r_str in radius_order:
                vals = wmap.get(r_str) or [0.0, 0.0, None]
                flat_m.append(
                    [
                        round(float(vals[0] or 0.0), 1),
                        round(float(vals[1] or 0.0), 1),
                        _round_opt(vals[2], 1),
                    ]
                )
        cell_obj: dict[str, Any] = {
            "id": uid,
            "s": subregion_idx_map[subregion],
            "area_km2": area_km2,
            "pop": round(float(upop)) if upop is not None else None,
            "m": flat_m,
            "g": _simplify_geom(geom, tolerance=0.0004, digits=4),
        }
        if props.get("local_body_id"):
            cell_obj["lb"] = props["local_body_id"]
        if props.get("ring"):
            cell_obj["r"] = props["ring"]
        cells_out.append(cell_obj)

    grid_payload = {
        "schema_version": "aster-public-outer-cma-grid/v1",
        "city_id": cfg.city_id,
        "jurisdiction_id": "in-tn-metro-outer",
        "source_key": "osm_chennai_metro_boundaries",
        "licence": "ODbL-1.0 (© OpenStreetMap contributors)",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "disclosure": (
            "Chennai Metro Region 1 km² metric grid across Outer CMA (Tambaram, Avadi, Pallavaram, "
            "Poonamallee, outer OMR) and extended MTC/Suburban Rail corridors outside the 200 GCC wards. "
            "Scheduled GTFS coverage only; population figures are modelled 2025 WorldPop estimates (CC-BY-4.0)."
        ),
        "window_order": window_order,
        "radius_order": radius_order,
        "subregions": subregions_sorted,
        "bound_receipts": {
            "gtfs_sha256": gtfs_sha,
            "wards_sha256": wards_sha,
            "cma_sha256": cma_sha,
            "cmrl_official_sha256": cmrl_sha,
            "osm_metro_sha256": osm_metro_sha,
        },
        "summary": {
            "cells_count": len(cells_out),
            "total_area_km2": round(total_grid_area, 2),
            "total_population_modelled": round(total_grid_pop, 1) if pop_cells is not None else None,
            "subregions": subregions_sorted,
            "by_window_radius": by_window_radius,
        },
        "cells": cells_out,
    }
    grid_out_path.parent.mkdir(parents=True, exist_ok=True)
    grid_out_path.write_text(
        json.dumps(grid_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    return {
        "bodies_out_path": str(bodies_out_path),
        "bodies_count": len(bodies_out),
        "bodies_byte_size": bodies_out_path.stat().st_size,
        "regional_summary_area_km2": {
            k: v["total_area_km2"] for k, v in regional_summary.items()
        },
        "regional_summary_pop": {
            k: v["total_population_modelled"] for k, v in regional_summary.items()
        },
        "grid_out_path": str(grid_out_path),
        "grid_cells_count": len(cells_out),
        "grid_byte_size": grid_out_path.stat().st_size,
        "bound_receipts": bodies_payload["bound_receipts"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qualified-dir", type=Path, default=ROOT / "data" / "qualified")
    parser.add_argument(
        "--city-config",
        type=Path,
        default=ROOT / "cities" / "chennai" / "city.config.json",
    )
    parser.add_argument("--bodies-out", type=Path, default=DEFAULT_BODIES_OUT)
    parser.add_argument("--grid-out", type=Path, default=DEFAULT_GRID_OUT)
    args = parser.parse_args()
    res = export_metro_region_public(
        qualified_dir=args.qualified_dir,
        city_config_path=args.city_config,
        bodies_out_path=args.bodies_out,
        grid_out_path=args.grid_out,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
