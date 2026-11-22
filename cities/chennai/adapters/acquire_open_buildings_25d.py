"""Google Open Buildings 2.5D Temporal density calibration adapter for ASTER Chennai.

Reads Google Open Buildings 2.5D GeoTIFF rasters (``building_height`` and
``building_presence``) clipped to Chennai, computes built-up floor-area volume
(``presence * max(1, height / 3.0)``) per GCC ward in ``EPSG:32644``, and
produces a 2.5D dasymetrically calibrated ward density table reconciling the
WorldPop 2025 under-count (3.71M) against the GCC Census baseline (6.73M).

All outputs are explicitly labelled as 2.5D-calibrated modelled estimates and
flag high-commercial/IT corridors so daytime employment volume is never
mistaken for an official residential census headcount.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

import duckdb
import numpy as np
import rasterio
from shapely.geometry import Point, shape
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.contracts import SourceReceipt, load_city_config, sha256_file

SOURCE_KEY = "google_open_buildings_25d"
GCC_CENSUS_2011_BASELINE = 6_727_000.0
FLOOR_HEIGHT_M = 3.0


def calibrate_density_from_25d(
    height_tif: Path,
    presence_tif: Path,
    wards_geojson_path: Path,
    city_config_path: Path,
    out_dir: Path,
    db_path: Path | None = None,
    target_gcc_population: float = GCC_CENSUS_2011_BASELINE,
) -> dict[str, Any]:
    """Compute per-ward 2.5D built-up volume and calibrated population weights."""
    cfg = load_city_config(city_config_path)
    wards_fc = json.loads(wards_geojson_path.read_text(encoding="utf-8"))
    ward_geoms = [shape(f["geometry"]) for f in wards_fc["features"]]
    ward_props = [f["properties"] for f in wards_fc["features"]]
    tree = STRtree(ward_geoms)

    with rasterio.open(height_tif) as h_src, rasterio.open(presence_tif) as p_src:
        h_arr = h_src.read(1).astype(np.float64)
        p_arr = p_src.read(1).astype(np.float64)
        if h_arr.shape != p_arr.shape:
            raise ValueError(f"Height shape {h_arr.shape} != presence shape {p_arr.shape}")
        transform = h_src.transform
        h_nodata = h_src.nodata
        p_nodata = p_src.nodata

    valid = np.isfinite(h_arr) & np.isfinite(p_arr) & (p_arr > 0.05)
    if h_nodata is not None:
        valid &= h_arr != h_nodata
    if p_nodata is not None:
        valid &= p_arr != p_nodata

    r_idx, c_idx = np.where(valid)
    heights = np.clip(h_arr[r_idx, c_idx], 0.0, 200.0)
    presences = np.clip(p_arr[r_idx, c_idx], 0.0, 1.0)
    floors = np.maximum(1.0, heights / FLOOR_HEIGHT_M)
    volumes = presences * floors

    lons, lats = rasterio.transform.xy(transform, r_idx, c_idx, offset="center")

    ward_volume = np.zeros(len(ward_geoms), dtype=np.float64)
    ward_height_sum = np.zeros(len(ward_geoms), dtype=np.float64)
    ward_cell_cnt = np.zeros(len(ward_geoms), dtype=np.int64)

    for i in range(len(volumes)):
        pt = Point(float(lons[i]), float(lats[i]))
        for w_idx in tree.query(pt):
            if ward_geoms[w_idx].contains(pt):
                ward_volume[w_idx] += float(volumes[i])
                ward_height_sum[w_idx] += float(heights[i])
                ward_cell_cnt[w_idx] += 1
                break

    total_gcc_vol = float(ward_volume.sum()) or 1.0
    calibrated_rows: list[dict[str, Any]] = []
    for i, props in enumerate(ward_props):
        vol = float(ward_volume[i])
        cnt = int(ward_cell_cnt[i])
        mean_h = round(float(ward_height_sum[i] / cnt), 2) if cnt > 0 else 0.0
        cal_pop = round(target_gcc_population * (vol / total_gcc_vol), 1) if total_gcc_vol > 0 else 0.0
        calibrated_rows.append(
            {
                "unit_id": props["source_record_id"],
                "ward_no": int(props["ward_no"]),
                "zone_no": props.get("zone_no", ""),
                "zone_name": props.get("zone_name", ""),
                "building_cells": cnt,
                "mean_building_height_m": mean_h,
                "built_volume_index": round(vol, 2),
                "calibrated_population_25d": cal_pop,
                "high_rise_commercial_flag": mean_h >= 12.0,
            }
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    receipt = SourceReceipt(
        source_key=SOURCE_KEY,
        retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
        sha256=sha256_file(height_tif),
        byte_size=height_tif.stat().st_size,
        upstream_url="https://sites.research.google/gr/open-buildings/temporal/",
        licence="CC-BY-4.0 (Google Open Buildings 2.5D Temporal)",
        row_count_input=int(h_arr.size),
        row_count_accepted=int(len(volumes)),
        row_count_excluded=int(h_arr.size - len(volumes)),
    )
    report = {
        "receipt": asdict(receipt),
        "presence_sha256": sha256_file(presence_tif),
        "city_id": cfg.city_id,
        "metric_epsg": cfg.crs.metric_epsg,
        "target_gcc_population": target_gcc_population,
        "calibrated_gcc_total": round(sum(r["calibrated_population_25d"] for r in calibrated_rows), 1),
        "high_rise_wards_flagged": sum(1 for r in calibrated_rows if r["high_rise_commercial_flag"]),
        "disclosure": (
            "2.5D-calibrated modelled density from Google Open Buildings 2.5D Temporal "
            "(presence * floors); not an official census headcount. High-rise commercial/IT "
            "corridors are flagged separately."
        ),
        "wards": calibrated_rows,
    }
    (out_dir / "open_buildings_25d_receipt.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )

    if db_path is not None and db_path.exists():
        con = duckdb.connect(str(db_path))
        try:
            con.execute("DROP TABLE IF EXISTS calibrated_ward_density")
            con.execute(
                """
                CREATE TABLE calibrated_ward_density (
                    unit_id VARCHAR,
                    ward_no INTEGER,
                    zone_no VARCHAR,
                    zone_name VARCHAR,
                    building_cells BIGINT,
                    mean_building_height_m DOUBLE,
                    built_volume_index DOUBLE,
                    calibrated_population_25d DOUBLE,
                    high_rise_commercial_flag BOOLEAN
                )
                """
            )
            con.executemany(
                "INSERT INTO calibrated_ward_density VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        r["unit_id"],
                        r["ward_no"],
                        r["zone_no"],
                        r["zone_name"],
                        r["building_cells"],
                        r["mean_building_height_m"],
                        r["built_volume_index"],
                        r["calibrated_population_25d"],
                        r["high_rise_commercial_flag"],
                    )
                    for r in calibrated_rows
                ],
            )
        finally:
            con.close()

    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Calibrate Chennai ward density using Google Open Buildings 2.5D GeoTIFFs"
    )
    parser.add_argument("--height-tif", type=Path, required=True, help="Clipped building_height GeoTIFF")
    parser.add_argument("--presence-tif", type=Path, required=True, help="Clipped building_presence GeoTIFF")
    parser.add_argument("--wards-geojson", type=Path, default=ROOT / "data" / "qualified" / "gcc_wards.geojson")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data" / "qualified")
    parser.add_argument("--db-path", type=Path, default=ROOT / "data" / "lab" / "aster_chennai_lab.duckdb")
    args = parser.parse_args()

    res = calibrate_density_from_25d(
        height_tif=args.height_tif,
        presence_tif=args.presence_tif,
        wards_geojson_path=args.wards_geojson,
        city_config_path=ROOT / "cities" / "chennai" / "city.config.json",
        out_dir=args.out_dir,
        db_path=args.db_path,
    )
    print(json.dumps({k: v for k, v in res.items() if k != "wards"}, indent=2))


if __name__ == "__main__":
    main()
