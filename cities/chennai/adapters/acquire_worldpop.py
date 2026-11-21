"""Phase 1 WorldPop 2025 100 m population raster acquisition & window-clip adapter.

Window-clips the 2025 India 100 m constrained WorldPop GeoTIFF to Chennai's
CMA extent (``cma_bbox_wgs84`` in ``city.config.json``), pins the clipped
GeoTIFF SHA-256 receipt, projects cell centroids to ``EPSG:32644``, and
exports ``data/qualified/worldpop_chennai_100m.csv`` labelled explicitly as
modelled population estimates.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import urllib.request
from typing import Any

import numpy as np
from pyproj import Transformer
import rasterio
from rasterio.errors import RasterioIOError
from rasterio.windows import from_bounds
from shapely.geometry import Point, shape
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.contracts import SourceReceipt, load_city_config, sha256_file

SOURCE_KEY = "worldpop_india_100m"
# Census 2011 expanded Greater Chennai Corporation (200 wards, 426 km^2) baseline
GCC_CENSUS_2011_BASELINE = 6_727_000


def _download_national_tif(url: str, dest: Path, force: bool = False) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not force:
        return dest
    req = urllib.request.Request(url, headers={"User-Agent": "aster-chennai/0.1"})
    with urllib.request.urlopen(req, timeout=300) as resp, dest.open("wb") as out:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
    return dest


def _clip_raster_to_bbox(
    src_path_or_url: str,
    bbox_wgs84: tuple[float, float, float, float],
    clipped_tif_path: Path,
) -> tuple[np.ndarray, rasterio.Affine, float | None, str]:
    """Read and write the window-clipped GeoTIFF for ``bbox_wgs84``."""
    minx, miny, maxx, maxy = bbox_wgs84
    env_opts = {
        "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
        "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
        "CPL_VSIL_CURL_USE_HEAD": "NO",
        "GDAL_HTTP_MULTIRANGE": "NO",
    }
    with rasterio.Env(**env_opts):
        with rasterio.open(src_path_or_url) as src:
            win = from_bounds(minx, miny, maxx, maxy, src.transform).round_offsets().round_lengths()
            data = src.read(1, window=win)
            transform = src.window_transform(win)
            nodata = src.nodata
            crs_str = str(src.crs)
            profile = src.profile.copy()
            profile.update(
                driver="GTiff",
                height=data.shape[0],
                width=data.shape[1],
                transform=transform,
                compress="lzw",
            )
            clipped_tif_path.parent.mkdir(parents=True, exist_ok=True)
            with rasterio.open(clipped_tif_path, "w", **profile) as dst:
                dst.write(data, 1)
            return data, transform, nodata, crs_str


def qualify_worldpop(
    clipped_tif_path: Path,
    city_config_path: Path,
    sources_path: Path,
    out_dir: Path,
    wards_geojson_path: Path | None = None,
    upstream_url: str | None = None,
) -> dict[str, Any]:
    """Export clipped GeoTIFF cells to EPSG:32644 CSV and record SHA-256 receipt."""
    cfg = load_city_config(city_config_path)
    sources_doc = json.loads(sources_path.read_text(encoding="utf-8"))
    source_meta = next(s for s in sources_doc["sources"] if s["source_key"] == SOURCE_KEY)
    url = upstream_url or source_meta["candidate_urls"][0]

    with rasterio.open(clipped_tif_path) as src:
        data = src.read(1)
        transform = src.transform
        nodata = src.nodata
        src_crs = str(src.crs)

    rows_n, cols_n = data.shape
    valid_mask = np.isfinite(data) & (data > 0)
    if nodata is not None:
        valid_mask &= data != nodata

    row_idx, col_idx = np.where(valid_mask)
    pops = data[row_idx, col_idx].astype(float)
    lons, lats = rasterio.transform.xy(transform, row_idx, col_idx, offset="center")
    lons_arr = np.asarray(lons, dtype=float)
    lats_arr = np.asarray(lats, dtype=float)

    transformer = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )
    xs_m, ys_m = transformer.transform(lons_arr, lats_arr)

    # Optional spatial join to GCC 200 wards for baseline reconciliation
    ward_nos_out: list[str] = [""] * len(pops)
    gcc_pop_total = 0.0
    if wards_geojson_path and wards_geojson_path.exists():
        wards_fc = json.loads(wards_geojson_path.read_text(encoding="utf-8"))
        ward_geoms = []
        ward_ids = []
        for feat in wards_fc["features"]:
            ward_geoms.append(shape(feat["geometry"]))
            ward_ids.append(str(feat["properties"]["ward_no"]))
        tree = STRtree(ward_geoms)
        for i, (lon, lat) in enumerate(zip(lons_arr, lats_arr)):
            pt = Point(float(lon), float(lat))
            matched = ""
            for cand_idx in tree.query(pt):
                if ward_geoms[cand_idx].contains(pt):
                    matched = ward_ids[cand_idx]
                    gcc_pop_total += float(pops[i])
                    break
            ward_nos_out[i] = matched

    out_dir.mkdir(parents=True, exist_ok=True)
    cells_csv = out_dir / "worldpop_chennai_100m.csv"
    with cells_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "cell_id",
                "lon",
                "lat",
                "x_metric",
                "y_metric",
                "population_modelled",
                "ward_no",
                "source_key",
                "estimate_label",
            ]
        )
        for i in range(len(pops)):
            writer.writerow(
                [
                    f"WP2025-{int(row_idx[i])}_{int(col_idx[i])}",
                    f"{lons_arr[i]:.6f}",
                    f"{lats_arr[i]:.6f}",
                    f"{xs_m[i]:.2f}",
                    f"{ys_m[i]:.2f}",
                    f"{pops[i]:.4f}",
                    ward_nos_out[i],
                    SOURCE_KEY,
                    "modelled_population_estimate_2025",
                ]
            )

    cma_pop_total = float(pops.sum())
    receipt = SourceReceipt(
        source_key=SOURCE_KEY,
        retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
        sha256=sha256_file(clipped_tif_path),
        byte_size=clipped_tif_path.stat().st_size,
        upstream_url=url,
        licence=source_meta["licence"],
        row_count_input=int(rows_n * cols_n),
        row_count_accepted=int(len(pops)),
        row_count_excluded=int(rows_n * cols_n - len(pops)),
    )
    audit_report = {
        "receipt": asdict(receipt),
        "city_id": cfg.city_id,
        "source_crs": src_crs,
        "metric_crs": cfg.crs.metric_epsg,
        "clipped_shape": [int(rows_n), int(cols_n)],
        "cma_bbox_wgs84": cfg.raw["extent"]["cma_bbox_wgs84"],
        "cma_modelled_population_2025": round(cma_pop_total, 1),
        "gcc_200_wards_modelled_population_2025": round(gcc_pop_total, 1),
        "gcc_census_2011_baseline": GCC_CENSUS_2011_BASELINE,
        "gcc_vs_2011_delta": round(gcc_pop_total - GCC_CENSUS_2011_BASELINE, 1),
        "disclosure": "Modelled 2025 WorldPop R2025A 100 m constrained estimates; not an official census headcount.",
    }
    (out_dir / "worldpop_receipt.json").write_text(
        json.dumps(audit_report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return audit_report


def main() -> None:
    parser = argparse.ArgumentParser(description="Acquire & window-clip WorldPop 2025 100m raster")
    parser.add_argument("--input-tif", type=Path, default=None, help="Optional local GeoTIFF to clip")
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "data" / "raw" / "worldpop")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data" / "qualified")
    parser.add_argument("--force-download", action="store_true")
    parser.add_argument("--skip-remote-clip", action="store_true")
    args = parser.parse_args()

    sources_path = ROOT / "cities" / "chennai" / "sources.json"
    city_config_path = ROOT / "cities" / "chennai" / "city.config.json"
    cfg = load_city_config(city_config_path)
    sources_doc = json.loads(sources_path.read_text(encoding="utf-8"))
    source_meta = next(s for s in sources_doc["sources"] if s["source_key"] == SOURCE_KEY)
    url = source_meta["candidate_urls"][0]
    bbox = tuple(float(v) for v in cfg.raw["extent"]["cma_bbox_wgs84"])
    clipped_path = args.raw_dir / "worldpop_chennai_2025_100m.tif"

    if args.input_tif:
        _clip_raster_to_bbox(str(args.input_tif), bbox, clipped_path)
    elif not (clipped_path.exists() and not args.force_download):
        if not args.skip_remote_clip:
            try:
                _clip_raster_to_bbox(f"/vsicurl/{url}", bbox, clipped_path)
            except RasterioIOError:
                national_tif = args.raw_dir / url.rsplit("/", 1)[-1]
                _download_national_tif(url, national_tif, force=args.force_download)
                _clip_raster_to_bbox(str(national_tif), bbox, clipped_path)

    wards_geojson = args.out_dir / "gcc_wards.geojson"
    report = qualify_worldpop(
        clipped_path,
        city_config_path,
        sources_path,
        args.out_dir,
        wards_geojson_path=wards_geojson,
        upstream_url=url,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
