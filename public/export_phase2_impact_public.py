"""Export receipt-bound CMRL Phase 2 "What-If" Projected Impact Simulator archive.

Computes exact Before vs. After scheduled walk-access coverage in EPSG:32644
across all 200 GCC wards and 11 outer metro local bodies by simulating the 34
under-construction CMRL Phase 2 stations (Corridors C3, C4, C5) as frequent
rapid transit (>=4 departures/hr).

Outputs a strictly separated, projection-only archive
(``data/public_archive/chennai_phase2_impact.json``) with
``lifecycle: "projected_simulation"`` and ``exclude_from_operating_metrics: true``
so operating baseline metrics are never modified.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.ops import transform as shapely_transform, unary_union
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.contracts import load_city_config
from core.gtfs_screening import compute_stop_window_departures

DEFAULT_OUT = ROOT / "data" / "public_archive" / "chennai_phase2_impact.json"
DEFAULT_PHASE2_PATH = ROOT / "cities" / "chennai" / "cmrl_phase2_planned.json"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _prepare_region_index(
    fc: dict[str, Any],
    id_field: str,
    pop_csv_path: Path | None,
    to_metric: Transformer,
) -> dict[str, Any]:
    """Project region polygons and index WorldPop 100m points ONCE in EPSG:32644."""
    records: list[dict[str, Any]] = []
    for feat in fc.get("features", []):
        props = feat["properties"]
        geom_m = shapely_transform(to_metric.transform, shape(feat["geometry"]))
        key = str(
            int(props.get("ward_no", props.get("Ward_No")))
            if id_field == "ward_no"
            else props[id_field]
        )
        records.append(
            {
                "key": key,
                "unit_id": props["source_record_id"],
                "geom": geom_m,
                "area_m2": geom_m.area or 1.0,
            }
        )
    unit_tree = STRtree([r["geom"] for r in records])

    pop_points: list[Point] = []
    pop_values: list[float] = []
    pop_unit_idx: list[int] = []
    unit_pop_totals: dict[str, float] = defaultdict(float)

    if pop_csv_path is not None and pop_csv_path.exists():
        with pop_csv_path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                val = float(row["population_modelled"])
                if val <= 0:
                    continue
                pt = Point(float(row["x_metric"]), float(row["y_metric"]))
                matched = -1
                for u_idx in unit_tree.query(pt, predicate="intersects"):
                    if records[u_idx]["geom"].contains(pt):
                        matched = int(u_idx)
                        unit_pop_totals[records[matched]["key"]] += val
                        break
                if matched >= 0:
                    pop_points.append(pt)
                    pop_values.append(val)
                    pop_unit_idx.append(matched)

    pop_tree = STRtree(pop_points) if pop_points else None
    return {
        "records": records,
        "pop_values": pop_values,
        "pop_unit_idx": pop_unit_idx,
        "pop_tree": pop_tree,
        "unit_pop_totals": unit_pop_totals,
        "total_area_m2": sum(r["area_m2"] for r in records) or 1.0,
        "total_pop": sum(unit_pop_totals.values()),
    }


def _screen_region_pair(
    region: dict[str, Any],
    stop_points: dict[str, Point],
    cmrl_p1_stop_ids: set[str],
    swm_by_cal: dict[str, dict[str, dict[str, dict[str, Any]]]],
    p2_buffers_by_rad: dict[int, Any],
    windows: list[dict[str, Any]],
    radii: list[int],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute paired baseline vs Phase 2 deltas using incremental geometric union."""
    records = region["records"]
    pop_tree = region["pop_tree"]
    pop_values = region["pop_values"]
    pop_unit_idx = region["pop_unit_idx"]
    unit_pop_totals = region["unit_pop_totals"]
    total_area_m2 = region["total_area_m2"]
    total_pop = region["total_pop"]

    unit_out: dict[str, Any] = {}
    summary_out: dict[str, Any] = {}

    for cal_name, swm in swm_by_cal.items():
        for w in windows:
            wid = w["window_id"]
            active_sids = [
                sid
                for sid, wmap in swm.items()
                if sid in stop_points and wmap.get(wid, {}).get("departures", 0) > 0
            ]
            freq_sids = [
                sid for sid in active_sids if swm[sid][wid]["is_frequent"]
            ]
            metro_sids = [
                sid
                for sid in active_sids
                if sid in cmrl_p1_stop_ids or "CMRL_P1" in (swm[sid][wid].get("operators") or [])
            ]

            for r in radii:
                rk = str(r)
                p2_union = p2_buffers_by_rad[r]
                freq_union = (
                    unary_union([stop_points[sid].buffer(r, quad_segs=10) for sid in freq_sids])
                    if freq_sids
                    else None
                )
                metro_union = (
                    unary_union([stop_points[sid].buffer(r, quad_segs=10) for sid in metro_sids])
                    if metro_sids
                    else None
                )
                delta_freq_geom = p2_union.difference(freq_union) if freq_union is not None else p2_union
                delta_metro_geom = p2_union.difference(metro_union) if metro_union is not None else p2_union

                u_base_freq_pop: dict[str, float] = defaultdict(float)
                u_gain_freq_pop: dict[str, float] = defaultdict(float)
                u_base_metro_pop: dict[str, float] = defaultdict(float)
                u_gain_metro_pop: dict[str, float] = defaultdict(float)
                if pop_tree is not None:
                    if freq_union is not None:
                        for p_idx in pop_tree.query(freq_union, predicate="intersects"):
                            key = records[pop_unit_idx[p_idx]]["key"]
                            u_base_freq_pop[key] += pop_values[p_idx]
                    if delta_freq_geom is not None and not delta_freq_geom.is_empty:
                        for p_idx in pop_tree.query(delta_freq_geom, predicate="intersects"):
                            key = records[pop_unit_idx[p_idx]]["key"]
                            u_gain_freq_pop[key] += pop_values[p_idx]
                    if metro_union is not None:
                        for p_idx in pop_tree.query(metro_union, predicate="intersects"):
                            key = records[pop_unit_idx[p_idx]]["key"]
                            u_base_metro_pop[key] += pop_values[p_idx]
                    if delta_metro_geom is not None and not delta_metro_geom.is_empty:
                        for p_idx in pop_tree.query(delta_metro_geom, predicate="intersects"):
                            key = records[pop_unit_idx[p_idx]]["key"]
                            u_gain_metro_pop[key] += pop_values[p_idx]

                tot_b_freq_area = 0.0
                tot_a_freq_area = 0.0
                tot_b_metro_area = 0.0
                tot_a_metro_area = 0.0
                tot_b_freq_pop = 0.0
                tot_a_freq_pop = 0.0
                tot_b_metro_pop = 0.0
                tot_a_metro_pop = 0.0

                for rec in records:
                    key = rec["key"]
                    geom = rec["geom"]
                    u_area = rec["area_m2"]
                    hits_p2 = geom.intersects(p2_union)

                    b_freq_area = geom.intersection(freq_union).area if freq_union is not None else 0.0
                    g_freq_area = geom.intersection(delta_freq_geom).area if (hits_p2 and delta_freq_geom is not None and not delta_freq_geom.is_empty) else 0.0
                    a_freq_area = min(u_area, b_freq_area + g_freq_area)
                    tot_b_freq_area += b_freq_area
                    tot_a_freq_area += a_freq_area

                    b_metro_area = geom.intersection(metro_union).area if metro_union is not None else 0.0
                    g_metro_area = geom.intersection(delta_metro_geom).area if (hits_p2 and delta_metro_geom is not None and not delta_metro_geom.is_empty) else 0.0
                    a_metro_area = min(u_area, b_metro_area + g_metro_area)
                    tot_b_metro_area += b_metro_area
                    tot_a_metro_area += a_metro_area

                    b_freq_pct = round(100.0 * b_freq_area / u_area, 2)
                    a_freq_pct = max(b_freq_pct, round(100.0 * a_freq_area / u_area, 2))
                    m_b_pct = round(100.0 * b_metro_area / u_area, 2)
                    m_a_pct = max(m_b_pct, round(100.0 * a_metro_area / u_area, 2))

                    u_pop = unit_pop_totals.get(key, 0.0)
                    if u_pop > 0:
                        b_pop_val = u_base_freq_pop[key]
                        a_pop_val = min(u_pop, b_pop_val + u_gain_freq_pop[key])
                        tot_b_freq_pop += b_pop_val
                        tot_a_freq_pop += a_pop_val
                        b_pop_pct = round(100.0 * b_pop_val / u_pop, 2)
                        a_pop_pct = max(b_pop_pct, round(100.0 * a_pop_val / u_pop, 2))
                        d_pop_pct = round(a_pop_pct - b_pop_pct, 2)
                        res_gain = int(round(max(0.0, a_pop_val - b_pop_val)))

                        mb_pop_val = u_base_metro_pop[key]
                        ma_pop_val = min(u_pop, mb_pop_val + u_gain_metro_pop[key])
                        tot_b_metro_pop += mb_pop_val
                        tot_a_metro_pop += ma_pop_val
                        m_res = int(round(max(0.0, ma_pop_val - mb_pop_val)))
                    else:
                        b_pop_pct = a_pop_pct = d_pop_pct = res_gain = m_res = None

                    unit_out.setdefault(key, {}).setdefault(cal_name, {}).setdefault(wid, {})[rk] = {
                        "b_freq": b_freq_pct,
                        "a_freq": a_freq_pct,
                        "d_freq": round(a_freq_pct - b_freq_pct, 2),
                        "b_pop": b_pop_pct,
                        "a_pop": a_pop_pct,
                        "d_pop": d_pop_pct,
                        "res_gain": res_gain,
                        "m_b": m_b_pct,
                        "m_a": m_a_pct,
                        "m_d": round(m_a_pct - m_b_pct, 2),
                        "m_res": m_res,
                    }

                sb_freq = round(100.0 * tot_b_freq_area / total_area_m2, 2)
                sa_freq = max(sb_freq, round(100.0 * tot_a_freq_area / total_area_m2, 2))
                sm_b = round(100.0 * tot_b_metro_area / total_area_m2, 2)
                sm_a = max(sm_b, round(100.0 * tot_a_metro_area / total_area_m2, 2))
                if total_pop > 0:
                    sb_pop = round(100.0 * tot_b_freq_pop / total_pop, 2)
                    sa_pop = max(sb_pop, round(100.0 * tot_a_freq_pop / total_pop, 2))
                    sd_pop = round(sa_pop - sb_pop, 2)
                    s_res_gain = int(round(max(0.0, tot_a_freq_pop - tot_b_freq_pop)))
                    sm_b_pop = round(100.0 * tot_b_metro_pop / total_pop, 2)
                    sm_a_pop = max(sm_b_pop, round(100.0 * tot_a_metro_pop / total_pop, 2))
                    sm_res_gain = int(round(max(0.0, tot_a_metro_pop - tot_b_metro_pop)))
                else:
                    sb_pop = sa_pop = sd_pop = s_res_gain = sm_b_pop = sm_a_pop = sm_res_gain = None

                summary_out.setdefault(cal_name, {}).setdefault(wid, {})[rk] = {
                    "b_freq": sb_freq,
                    "a_freq": sa_freq,
                    "d_freq": round(sa_freq - sb_freq, 2),
                    "b_pop": sb_pop,
                    "a_pop": sa_pop,
                    "d_pop": sd_pop,
                    "res_gain": s_res_gain,
                    "m_b": sm_b,
                    "m_a": sm_a,
                    "m_d": round(sm_a - sm_b, 2),
                    "m_b_pop": sm_b_pop,
                    "m_a_pop": sm_a_pop,
                    "m_res": sm_res_gain,
                    "total_area_m2": total_area_m2,
                    "total_pop": total_pop,
                }

    return unit_out, summary_out


def export_phase2_impact_public(
    qualified_dir: Path,
    city_config_path: Path,
    phase2_planned_path: Path = DEFAULT_PHASE2_PATH,
    out_path: Path = DEFAULT_OUT,
) -> dict[str, Any]:
    cfg = load_city_config(city_config_path)
    p2_raw = json.loads(phase2_planned_path.read_text(encoding="utf-8"))
    p2_stations = p2_raw.get("stations") or []
    for st in p2_stations:
        if st.get("lifecycle") != "planned_under_construction":
            raise ValueError(
                f"Phase 2 station {st.get('station_id')} must have lifecycle='planned_under_construction'"
            )

    wards_fc = json.loads((qualified_dir / "gcc_wards.geojson").read_text(encoding="utf-8"))
    bodies_fc = json.loads((qualified_dir / "metro_local_bodies.geojson").read_text(encoding="utf-8"))
    gtfs_receipt = json.loads((qualified_dir / "gtfs_receipt.json").read_text(encoding="utf-8"))
    wards_receipt = json.loads((qualified_dir / "wards_receipt.json").read_text(encoding="utf-8"))
    lb_receipt = json.loads((qualified_dir / "metro_local_bodies_receipt.json").read_text(encoding="utf-8"))

    stops = json.loads((qualified_dir / "gtfs_stops.json").read_text(encoding="utf-8"))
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

    swm_all = compute_stop_window_departures(
        cfg, calendar_rows, departures_csv, include_expired_calendars=True
    )
    swm_active = compute_stop_window_departures(
        cfg,
        active_calendar,
        departures_csv,
        include_expired_calendars=False,
        supplement_departures_paths=supplements or None,
    )

    to_metric = Transformer.from_crs(cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True)
    stop_points: dict[str, Point] = {}
    cmrl_p1_stop_ids: set[str] = set()
    for s in stops:
        sid = str(s["stop_id"])
        xm, ym = to_metric.transform(float(s["stop_lon"]), float(s["stop_lat"]))
        stop_points[sid] = Point(xm, ym)
        if s.get("operator_id") == "CMRL_P1":
            cmrl_p1_stop_ids.add(sid)

    p2_points = [Point(*to_metric.transform(float(st["lon"]), float(st["lat"]))) for st in p2_stations]
    windows = cfg.raw["screening_defaults"]["windows"]
    radii = [int(r) for r in cfg.radii_metres]
    p2_buffers_by_rad = {
        r: unary_union([pt.buffer(r, quad_segs=10) for pt in p2_points])
        for r in radii
    }

    wp_gcc_path = qualified_dir / "worldpop_chennai_100m.csv"
    wp_metro_path = qualified_dir / "worldpop_chennai_metro_100m.csv"
    gcc_region = _prepare_region_index(wards_fc, "ward_no", wp_gcc_path, to_metric)
    outer_region = _prepare_region_index(
        bodies_fc,
        "local_body_id",
        wp_metro_path if wp_metro_path.exists() else wp_gcc_path,
        to_metric,
    )

    swm_by_cal = {"all_including_expired": swm_all, "active_only": swm_active}
    wards_out, gcc_sum = _screen_region_pair(gcc_region, stop_points, cmrl_p1_stop_ids, swm_by_cal, p2_buffers_by_rad, windows, radii)
    outer_out, outer_sum = _screen_region_pair(outer_region, stop_points, cmrl_p1_stop_ids, swm_by_cal, p2_buffers_by_rad, windows, radii)

    # Combine regional summaries cleanly for metro scope
    metro_sum: dict[str, Any] = {}
    for cal_name in swm_by_cal:
        for w in windows:
            wid = w["window_id"]
            for r in radii:
                rk = str(r)
                g_blk = gcc_sum[cal_name][wid][rk]
                o_blk = outer_sum[cal_name][wid][rk]
                ga = g_blk.pop("total_area_m2")
                gp = g_blk.pop("total_pop")
                oa = o_blk.pop("total_area_m2")
                op = o_blk.pop("total_pop")
                g_blk["p2_stations"] = len(p2_stations)
                o_blk["p2_stations"] = len(p2_stations)

                ta = (ga + oa) or 1.0
                mb_freq = round((g_blk["b_freq"] * ga + o_blk["b_freq"] * oa) / ta, 2)
                ma_freq = max(mb_freq, round((g_blk["a_freq"] * ga + o_blk["a_freq"] * oa) / ta, 2))
                mm_b = round((g_blk["m_b"] * ga + o_blk["m_b"] * oa) / ta, 2)
                mm_a = max(mm_b, round((g_blk["m_a"] * ga + o_blk["m_a"] * oa) / ta, 2))
                tp = gp + op
                if gp > 0 and op > 0 and g_blk["b_pop"] is not None and o_blk["b_pop"] is not None:
                    mb_pop = round((g_blk["b_pop"] * gp + o_blk["b_pop"] * op) / tp, 2)
                    ma_pop = max(mb_pop, round((g_blk["a_pop"] * gp + o_blk["a_pop"] * op) / tp, 2))
                    md_pop = round(ma_pop - mb_pop, 2)
                    m_res = int((g_blk["res_gain"] or 0) + (o_blk["res_gain"] or 0))
                    mm_b_pop = round((g_blk["m_b_pop"] * gp + o_blk["m_b_pop"] * op) / tp, 2)
                    mm_a_pop = max(mm_b_pop, round((g_blk["m_a_pop"] * gp + o_blk["m_a_pop"] * op) / tp, 2))
                    mm_res = int((g_blk["m_res"] or 0) + (o_blk["m_res"] or 0))
                else:
                    mb_pop = ma_pop = md_pop = m_res = mm_b_pop = mm_a_pop = mm_res = None

                metro_sum.setdefault(cal_name, {}).setdefault(wid, {})[rk] = {
                    "b_freq": mb_freq,
                    "a_freq": ma_freq,
                    "d_freq": round(ma_freq - mb_freq, 2),
                    "b_pop": mb_pop,
                    "a_pop": ma_pop,
                    "d_pop": md_pop,
                    "res_gain": m_res,
                    "m_b": mm_b,
                    "m_a": mm_a,
                    "m_d": round(mm_a - mm_b, 2),
                    "m_b_pop": mm_b_pop,
                    "m_a_pop": mm_a_pop,
                    "m_res": mm_res,
                    "p2_stations": len(p2_stations),
                }

    gtfs_sha = gtfs_receipt.get("receipt", gtfs_receipt)["sha256"]
    wards_sha = wards_receipt.get("receipt", wards_receipt)["sha256"]
    osm_metro_sha = lb_receipt.get("receipt", lb_receipt)["sha256"]
    p2_sha = _sha256_file(phase2_planned_path)

    payload = {
        "schema_version": "arugil-phase2-impact-sim/v1",
        "city_id": cfg.city_id,
        "lifecycle": "projected_simulation",
        "exclude_from_operating_metrics": True,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "stations_simulated": len(p2_stations),
        "disclosure": (
            "PROJECTED SIMULATION ONLY — CMRL Phase 2 (34 stations across Corridors 3, 4, 5) "
            "is under construction and NOT currently operating. Baseline operating scores remain unchanged."
        ),
        "bound_receipts": {
            "gtfs_sha256": gtfs_sha,
            "wards_sha256": wards_sha,
            "cmrl_official_sha256": cmrl_sha,
            "cmrl_phase2_sha256": p2_sha,
            "osm_metro_sha256": osm_metro_sha,
        },
        "summary": {
            "gcc": gcc_sum,
            "outer": outer_sum,
            "metro": metro_sum,
        },
        "wards": wards_out,
        "outer_bodies": outer_out,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return {
        "out_path": str(out_path),
        "bytes": out_path.stat().st_size,
        "wards_count": len(wards_out),
        "outer_bodies_count": len(outer_out),
        "stations_simulated": len(p2_stations),
        "gcc_weekday_pm_800m": gcc_sum["all_including_expired"]["weekday_pm"]["800"],
        "outer_weekday_pm_800m": outer_sum["all_including_expired"]["weekday_pm"]["800"],
        "metro_weekday_pm_800m": metro_sum["all_including_expired"]["weekday_pm"]["800"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export receipt-bound CMRL Phase 2 Impact Simulator JSON")
    parser.add_argument("--qualified-dir", type=Path, default=ROOT / "data" / "qualified")
    parser.add_argument("--city-config", type=Path, default=ROOT / "cities" / "chennai" / "city.config.json")
    parser.add_argument("--phase2-planned", type=Path, default=DEFAULT_PHASE2_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    res = export_phase2_impact_public(
        qualified_dir=args.qualified_dir,
        city_config_path=args.city_config,
        phase2_planned_path=args.phase2_planned,
        out_path=args.out,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
