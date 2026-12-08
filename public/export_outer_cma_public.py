"""Export receipt-bound Outer-CMA 1 km^2 metric grid screening for ASTER Public.

Reads qualified local data (`cma_outer_grid_1km.geojson`, GTFS, optional CMRL
official headways, and optional WorldPop 100 m cells) and writes a compact,
git-tracked JSON bundle (`data/public_archive/chennai_outer_cma_grid.json`)
kept strictly separate from the 200 GCC wards.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.contracts import load_city_config
from core.gtfs_screening import compute_stop_window_departures, run_spatial_screening

DEFAULT_OUT_PATH = ROOT / "data" / "public_archive" / "chennai_outer_cma_grid.json"


def _round_coords(obj: Any, digits: int = 4) -> Any:
    if isinstance(obj, list):
        if obj and isinstance(obj[0], (int, float)):
            return [round(float(v), digits) for v in obj]
        return [_round_coords(item, digits) for item in obj]
    return obj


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


def export_outer_cma_public_grid(
    qualified_dir: Path,
    city_config_path: Path,
    out_path: Path,
) -> dict[str, Any]:
    """Screen the 1 km^2 Outer-CMA grid in EPSG:32644 and emit compact public JSON."""
    cfg = load_city_config(city_config_path)
    grid_fc = json.loads((qualified_dir / "cma_outer_grid_1km.geojson").read_text(encoding="utf-8"))
    cma_receipt = json.loads((qualified_dir / "cma_outer_receipt.json").read_text(encoding="utf-8"))
    gtfs_receipt = json.loads((qualified_dir / "gtfs_receipt.json").read_text(encoding="utf-8"))
    wards_receipt = json.loads((qualified_dir / "wards_receipt.json").read_text(encoding="utf-8"))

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

    wp_csv = qualified_dir / "worldpop_chennai_100m.csv"
    pop_cells = _load_population_cells(wp_csv) if wp_csv.exists() else None

    swm = compute_stop_window_departures(
        cfg,
        active_calendar,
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

    metrics_by_uid: dict[str, dict[str, dict[str, list[Any]]]] = {}
    pop_by_uid: dict[str, float | None] = {}
    for row in screening["unit_metrics"]:
        uid = row["unit_id"]
        if uid not in pop_by_uid:
            pop_by_uid[uid] = row.get("population_modelled")
        metrics_by_uid.setdefault(uid, {}).setdefault(row["window_id"], {})[
            str(row["radius_m"])
        ] = [
            row["any_service_area_pct"],
            row["frequent_service_area_pct"],
            row.get("frequent_service_pop_pct"),
        ]

    by_window_radius: dict[str, dict[str, dict[str, Any]]] = {}
    for srow in screening["city_summary"]:
        by_window_radius.setdefault(srow["window_id"], {})[str(srow["radius_m"])] = {
            "any_area_pct": srow["admin_area_any_pct"],
            "freq_area_pct": srow["admin_area_frequent_pct"],
            "any_pop_pct": srow.get("population_any_pct"),
            "freq_pop_pct": srow.get("population_frequent_pct"),
        }

    cells_out: list[dict[str, Any]] = []
    subregions: set[str] = set()
    total_area = 0.0
    total_pop = 0.0
    for feat in grid_fc.get("features", []):
        props = feat["properties"]
        uid = props["source_record_id"]
        subregion = str(props.get("zone_name") or "Outer CMA")
        subregions.add(subregion)
        area_km2 = round(float(props.get("area_km2") or 0.0), 3)
        total_area += area_km2
        upop = pop_by_uid.get(uid)
        if upop is not None:
            total_pop += float(upop)
        geom = feat["geometry"]
        compact_geom = {
            "type": geom["type"],
            "coordinates": _round_coords(geom["coordinates"], 4),
        }
        cells_out.append(
            {
                "id": uid,
                "subregion": subregion,
                "area_km2": area_km2,
                "pop": round(float(upop), 1) if upop is not None else None,
                "m": metrics_by_uid.get(uid, {}),
                "g": compact_geom,
            }
        )

    payload = {
        "schema_version": "aster-public-outer-cma-grid/v1",
        "city_id": cfg.city_id,
        "jurisdiction_id": "in-tn-cma-other",
        "source_key": "gcc_wards_200",
        "licence": "CC-BY-SA-2.5-IN (Transparent Chennai / DataMeet)",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "disclosure": (
            "Outer CMA 1 km² interim metric grid (Tambaram, Avadi, Pallavaram, outer OMR) "
            "outside the 200 GCC wards. Scheduled GTFS coverage only; population figures are "
            "modelled 2025 WorldPop estimates (CC-BY-4.0), not official census counts."
        ),
        "bound_receipts": {
            "gtfs_sha256": gtfs_receipt.get("receipt", gtfs_receipt)["sha256"],
            "wards_sha256": wards_receipt.get("receipt", wards_receipt)["sha256"],
            "cma_sha256": cma_receipt.get("receipt", cma_receipt)["sha256"],
            "cmrl_official_sha256": cmrl_sha,
        },
        "summary": {
            "cells_count": len(cells_out),
            "total_area_km2": round(total_area, 2),
            "total_population_modelled": round(total_pop, 1) if pop_cells is not None else None,
            "subregions": sorted(subregions),
            "by_window_radius": by_window_radius,
        },
        "cells": cells_out,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return {
        "out_path": str(out_path),
        "cells_count": len(cells_out),
        "byte_size": out_path.stat().st_size,
        "total_area_km2": payload["summary"]["total_area_km2"],
        "total_population_modelled": payload["summary"]["total_population_modelled"],
        "bound_receipts": payload["bound_receipts"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qualified-dir", type=Path, default=ROOT / "data" / "qualified")
    parser.add_argument(
        "--city-config",
        type=Path,
        default=ROOT / "cities" / "chennai" / "city.config.json",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT_PATH)
    args = parser.parse_args()
    res = export_outer_cma_public_grid(
        qualified_dir=args.qualified_dir,
        city_config_path=args.city_config,
        out_path=args.output,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
