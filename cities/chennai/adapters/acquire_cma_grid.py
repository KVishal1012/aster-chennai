"""Generate a 1 km^2 metric grid over Outer CMA (CMA minus 200 GCC wards).

Provides neighbourhood-level screening resolution across Tambaram, Avadi,
Pallavaram, and outer OMR in ``EPSG:32644`` while waiting for official
municipal ward polygons, strictly tagged ``jurisdiction_id="in-tn-cma-other"``.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Any

from pyproj import Transformer
from shapely.geometry import box, mapping, shape
from shapely.ops import transform as shapely_transform, unary_union

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.contracts import load_city_config, validate_source_scoped_record

SOURCE_KEY = "gcc_wards_200"


def classify_outer_cma_subregion(lon: float, lat: float) -> str:
    """Assign a coarse geographic sub-region label for outer-CMA grid cells."""
    if lat >= 13.15:
        return "North Outer CMA (Redhills–Minjur)"
    if lat < 12.96 and lon >= 80.18:
        return "South-East Outer CMA (OMR–Medavakkam)"
    if lat < 12.98 and lon < 80.18:
        return "South Outer CMA (Tambaram–Pallavaram)"
    if lon < 80.12 and lat >= 13.06:
        return "North-West Outer CMA (Avadi–Pattabiram)"
    if lon < 80.15:
        return "West Outer CMA (Poonamallee–Kundrathur)"
    return "Outer CMA Fringe"


def build_outer_cma_grid(
    cma_outer_path: Path,
    city_config_path: Path,
    out_path: Path,
    cell_size_m: int = 1000,
    min_area_km2: float = 0.05,
) -> dict[str, Any]:
    """Partition ``cma_outer.geojson`` into a metric grid in ``cfg.crs.metric_epsg``."""
    cfg = load_city_config(city_config_path)
    fc = json.loads(cma_outer_path.read_text(encoding="utf-8"))

    to_metric = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )
    to_wgs84 = Transformer.from_crs(
        cfg.crs.metric_epsg, cfg.crs.display_epsg, always_xy=True
    )

    outer_union_m = unary_union(
        [shapely_transform(to_metric.transform, shape(f["geometry"])) for f in fc["features"]]
    )
    minx, miny, maxx, maxy = outer_union_m.bounds
    x0 = math.floor(minx / cell_size_m) * cell_size_m
    y0 = math.floor(miny / cell_size_m) * cell_size_m

    features: list[dict[str, Any]] = []
    idx = 0
    x = x0
    while x < maxx:
        y = y0
        while y < maxy:
            cell_m = box(x, y, x + cell_size_m, y + cell_size_m)
            clipped_m = cell_m.intersection(outer_union_m)
            if not clipped_m.is_empty:
                area_km2 = round(clipped_m.area / 1_000_000.0, 4)
                if area_km2 >= min_area_km2:
                    idx += 1
                    clipped_wgs = shapely_transform(to_wgs84.transform, clipped_m)
                    cx, cy = clipped_wgs.centroid.x, clipped_wgs.centroid.y
                    subregion = classify_outer_cma_subregion(cx, cy)
                    unit_id = f"CMA-GRID-{idx:04d}"
                    props = {
                        "jurisdiction_id": "in-tn-cma-other",
                        "source_key": SOURCE_KEY,
                        "source_record_id": unit_id,
                        "record_kind": "admin_outer_cma_grid",
                        "source_scope": f"Outer CMA {cell_size_m}m metric grid (interim until official municipal ward polygons)",
                        "original_status": "interim_metric_grid",
                        "geometry_provenance": f"{cfg.crs.metric_epsg} {cell_size_m}m grid -> {cfg.crs.display_epsg}",
                        "ward_no": idx,
                        "zone_no": "CMA",
                        "zone_name": subregion,
                        "area_km2": area_km2,
                    }
                    validate_source_scoped_record(props)
                    features.append(
                        {
                            "type": "Feature",
                            "properties": props,
                            "geometry": mapping(clipped_wgs),
                        }
                    )
            y += cell_size_m
        x += cell_size_m

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_fc = {
        "type": "FeatureCollection",
        "name": f"cma_outer_grid_{cell_size_m}m",
        "crs_display": cfg.crs.display_epsg,
        "crs_metric": cfg.crs.metric_epsg,
        "features": features,
    }
    out_path.write_text(json.dumps(out_fc, ensure_ascii=False), encoding="utf-8")
    return {
        "output_geojson": str(out_path),
        "cell_size_m": cell_size_m,
        "grid_cells_count": len(features),
        "total_grid_area_km2": round(sum(f["properties"]["area_km2"] for f in features), 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build 1 km^2 metric grid over Outer CMA")
    parser.add_argument("--cma-outer", type=Path, default=ROOT / "data" / "qualified" / "cma_outer.geojson")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "qualified" / "cma_outer_grid_1km.geojson")
    parser.add_argument("--cell-size-m", type=int, default=1000)
    args = parser.parse_args()
    res = build_outer_cma_grid(
        args.cma_outer,
        ROOT / "cities" / "chennai" / "city.config.json",
        args.out,
        cell_size_m=args.cell_size_m,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
