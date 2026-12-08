"""Export receipt-bound ward-level WorldPop 2025 transit equity metrics for ASTER Public.

Computes EPSG:32644 population-weighted coverage over the 200 GCC wards from
qualified local data (`data/qualified/`) and writes a compact, git-tracked
summary bundle (`data/public_archive/chennai_worldpop_ward_equity.json`) bound
by SHA-256 receipts to GTFS, GCC wards, CMRL official headways, and WorldPop.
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

DEFAULT_OUT_PATH = ROOT / "data" / "public_archive" / "chennai_worldpop_ward_equity.json"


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


def export_worldpop_ward_equity(
    qualified_dir: Path,
    city_config_path: Path,
    sources_path: Path,
    out_path: Path,
) -> dict[str, Any]:
    """Compute and write receipt-bound ward-level WorldPop equity JSON."""
    cfg = load_city_config(city_config_path)
    sources_doc = json.loads(sources_path.read_text(encoding="utf-8"))
    wp_source = next(
        (s for s in sources_doc.get("sources", []) if s["source_key"] == "worldpop_india_100m"),
        None,
    )
    if not wp_source or wp_source.get("status") != "qualified":
        raise ValueError("worldpop_india_100m is not qualified in sources.json")
    if wp_source.get("edition_target") != "public":
        raise ValueError("worldpop_india_100m must have edition_target='public' to export")

    wp_receipt_doc = json.loads((qualified_dir / "worldpop_receipt.json").read_text(encoding="utf-8"))
    wp_receipt_inner = wp_receipt_doc.get("receipt", wp_receipt_doc)
    if wp_receipt_inner.get("sha256") != wp_source.get("verified_sha256"):
        raise ValueError(
            "worldpop_receipt.json sha256 does not match sources.json verified_sha256"
        )

    gtfs_receipt = json.loads((qualified_dir / "gtfs_receipt.json").read_text(encoding="utf-8"))
    wards_receipt = json.loads((qualified_dir / "wards_receipt.json").read_text(encoding="utf-8"))
    gtfs_sha = gtfs_receipt.get("receipt", gtfs_receipt)["sha256"]
    wards_sha = wards_receipt.get("receipt", wards_receipt)["sha256"]

    cmrl_cal_path = qualified_dir / "cmrl_official_calendar.json"
    cmrl_dep_path = qualified_dir / "cmrl_official_departures.csv"
    cmrl_rcpt_path = qualified_dir / "cmrl_official_receipt.json"
    cmrl_sha: str | None = None

    stops = json.loads((qualified_dir / "gtfs_stops.json").read_text(encoding="utf-8"))
    calendar_rows = json.loads((qualified_dir / "gtfs_calendar.json").read_text(encoding="utf-8"))
    departures_csv = qualified_dir / "gtfs_stop_departures.csv"
    wards_fc = json.loads((qualified_dir / "gcc_wards.geojson").read_text(encoding="utf-8"))
    pop_cells = _load_population_cells(qualified_dir / "worldpop_chennai_100m.csv")

    active_calendar_rows = list(calendar_rows)
    active_supplements: list[Path] = []
    if cmrl_cal_path.exists() and cmrl_dep_path.exists():
        active_calendar_rows.extend(json.loads(cmrl_cal_path.read_text(encoding="utf-8")))
        active_supplements.append(cmrl_dep_path)
        if cmrl_rcpt_path.exists():
            cmrl_rcpt = json.loads(cmrl_rcpt_path.read_text(encoding="utf-8"))
            cmrl_sha = cmrl_rcpt.get("receipt", cmrl_rcpt).get("sha256")

    sw_all = compute_stop_window_departures(
        cfg, calendar_rows, departures_csv, include_expired_calendars=True
    )
    sw_active = compute_stop_window_departures(
        cfg,
        active_calendar_rows,
        departures_csv,
        include_expired_calendars=False,
        supplement_departures_paths=active_supplements or None,
    )

    scr_all = run_spatial_screening(
        cfg=cfg,
        stops=stops,
        stop_window_metrics=sw_all,
        admin_units_geojson=wards_fc,
        population_cells=pop_cells,
    )
    scr_active = run_spatial_screening(
        cfg=cfg,
        stops=stops,
        stop_window_metrics=sw_active,
        admin_units_geojson=wards_fc,
        population_cells=pop_cells,
    )

    city_summary: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
    wards_out: dict[str, dict[str, Any]] = {}

    for mode_name, res in (("all_including_expired", scr_all), ("active_only", scr_active)):
        for row in res["city_summary"]:
            city_summary.setdefault(mode_name, {}).setdefault(row["window_id"], {})[
                str(row["radius_m"])
            ] = {
                "any_service_pop_pct": row.get("population_any_pct"),
                "frequent_service_pop_pct": row.get("population_frequent_pct"),
                "total_population_modelled": wp_receipt_doc.get(
                    "gcc_200_wards_modelled_population_2025"
                ),
            }
        for row in res["unit_metrics"]:
            uid = row["unit_id"]
            w_rec = wards_out.setdefault(
                uid,
                {
                    "ward_no": row.get("ward_no"),
                    "population_modelled": row.get("population_modelled"),
                    "metrics": {},
                },
            )
            w_rec["metrics"].setdefault(mode_name, {}).setdefault(row["window_id"], {})[
                str(row["radius_m"])
            ] = {
                "any_service_pop_pct": row.get("any_service_pop_pct"),
                "frequent_service_pop_pct": row.get("frequent_service_pop_pct"),
            }

    payload = {
        "schema_version": "aster-public-worldpop-equity/v1",
        "city_id": cfg.city_id,
        "metric_epsg": cfg.crs.metric_epsg,
        "source_key": "worldpop_india_100m",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "bound_receipts": {
            "gtfs_sha256": gtfs_sha,
            "wards_sha256": wards_sha,
            "cmrl_official_sha256": cmrl_sha,
            "worldpop_sha256": wp_receipt_inner["sha256"],
        },
        "receipt": wp_receipt_inner,
        "gcc_200_wards_modelled_population_2025": wp_receipt_doc.get(
            "gcc_200_wards_modelled_population_2025"
        ),
        "gcc_census_2011_baseline": wp_receipt_doc.get("gcc_census_2011_baseline"),
        "gcc_vs_2011_delta": wp_receipt_doc.get("gcc_vs_2011_delta"),
        "disclosure": (
            "Modelled 2025 WorldPop R2025A 100 m constrained estimates (CC-BY-4.0); "
            "not an official Census of India headcount."
        ),
        "city_summary": city_summary,
        "wards": wards_out,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return {
        "out_path": str(out_path),
        "wards_count": len(wards_out),
        "byte_size": out_path.stat().st_size,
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
    parser.add_argument(
        "--sources",
        type=Path,
        default=ROOT / "cities" / "chennai" / "sources.json",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT_PATH)
    args = parser.parse_args()
    res = export_worldpop_ward_equity(
        qualified_dir=args.qualified_dir,
        city_config_path=args.city_config,
        sources_path=args.sources,
        out_path=args.output,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
