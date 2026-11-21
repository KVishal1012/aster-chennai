"""Outer-CMA boundary derivation & qualification adapter for ASTER Chennai.

Computes the outer Chennai Metropolitan Area polygon by subtracting the 200
qualified GCC wards (``data/qualified/gcc_wards.geojson``) from the full CMA
boundary (``data/raw/boundaries/CMA.geojson``), computes ``area_km2`` in
``EPSG:32644``, validates properties against
``core.contracts.validate_source_scoped_record``, and emits
``data/qualified/cma_outer.geojson``.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

from pyproj import Transformer
from shapely.geometry import GeometryCollection, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform as shapely_transform, unary_union
from shapely.validation import make_valid

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.contracts import (
    SourceReceipt,
    load_city_config,
    sha256_file,
    validate_source_scoped_record,
)

SOURCE_KEY = "gcc_wards_200"
JURISDICTION_ID = "in-tn-cma-other"
SOURCE_RECORD_ID = "CMA-OUTER"
RECORD_KIND = "admin_outer_cma"


def _extract_polygonal(geom: BaseGeometry) -> BaseGeometry:
    """Keep only polygonal parts, dropping boundary LineString/Point slivers."""
    if geom.is_empty:
        return geom
    if geom.geom_type in {"Polygon", "MultiPolygon"}:
        return geom
    if geom.geom_type == "GeometryCollection":
        polys = [
            g
            for g in geom.geoms
            if not g.is_empty and g.geom_type in {"Polygon", "MultiPolygon"}
        ]
        if not polys:
            return GeometryCollection()
        return unary_union(polys)
    return GeometryCollection()


def _load_union_geometry(geojson_path: Path) -> tuple[BaseGeometry, int, int]:
    """Load a GeoJSON file and return ``(union_geom, feature_count, repaired_count)``."""
    doc = json.loads(geojson_path.read_text(encoding="utf-8"))
    doc_type = doc.get("type")
    if doc_type == "FeatureCollection":
        raw_geoms = [
            feat["geometry"]
            for feat in doc.get("features", [])
            if feat.get("geometry") is not None
        ]
    elif doc_type == "Feature":
        raw_geoms = [doc["geometry"]] if doc.get("geometry") is not None else []
    else:
        raw_geoms = [doc]

    if not raw_geoms:
        raise ValueError(f"No geometries found in {geojson_path}")

    geoms: list[BaseGeometry] = []
    repaired_count = 0
    for raw_geom in raw_geoms:
        g = shape(raw_geom)
        if not g.is_valid:
            g = make_valid(g)
            repaired_count += 1
        g = _extract_polygonal(g)
        if not g.is_empty:
            geoms.append(g)

    if not geoms:
        raise ValueError(f"No polygonal geometries found in {geojson_path}")

    merged = _extract_polygonal(unary_union(geoms))
    if not merged.is_valid:
        merged = _extract_polygonal(make_valid(merged))
        repaired_count += 1
    return merged, len(raw_geoms), repaired_count


def qualify_cma_outer(
    cma_geojson_path: Path,
    gcc_wards_geojson_path: Path,
    city_config_path: Path,
    sources_path: Path,
    out_dir: Path,
) -> dict[str, Any]:
    """Compute outer-CMA polygon (CMA minus GCC wards) and write qualified GeoJSON."""
    cfg = load_city_config(city_config_path)
    sources_doc = json.loads(sources_path.read_text(encoding="utf-8"))
    source_meta = next(
        s for s in sources_doc["sources"] if s["source_key"] == SOURCE_KEY
    )

    cma_geom_wgs84, cma_feature_count, cma_repaired = _load_union_geometry(
        cma_geojson_path
    )
    gcc_union_wgs84, gcc_feature_count, gcc_repaired = _load_union_geometry(
        gcc_wards_geojson_path
    )

    repaired = (cma_repaired + gcc_repaired) > 0
    outer_geom_wgs84 = _extract_polygonal(cma_geom_wgs84.difference(gcc_union_wgs84))
    if not outer_geom_wgs84.is_valid:
        outer_geom_wgs84 = _extract_polygonal(make_valid(outer_geom_wgs84))
        repaired = True

    if outer_geom_wgs84.is_empty:
        raise ValueError(
            "Outer-CMA difference geometry (CMA.geojson minus gcc_wards.geojson) is empty"
        )

    transformer = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )
    cma_metric = shapely_transform(transformer.transform, cma_geom_wgs84)
    gcc_metric = shapely_transform(transformer.transform, gcc_union_wgs84)
    outer_metric = shapely_transform(transformer.transform, outer_geom_wgs84)
    if not outer_metric.is_valid:
        outer_metric = _extract_polygonal(make_valid(outer_metric))
        repaired = True

    area_km2 = round(outer_metric.area / 1_000_000.0, 6)
    cma_total_area_km2 = round(cma_metric.area / 1_000_000.0, 6)
    gcc_union_area_km2 = round(gcc_metric.area / 1_000_000.0, 6)

    prov = (
        f"{cfg.crs.display_epsg} (CMA.geojson difference gcc_wards.geojson) -> make_valid -> {cfg.crs.metric_epsg}"
        if repaired
        else f"{cfg.crs.display_epsg} (CMA.geojson difference gcc_wards.geojson) -> {cfg.crs.metric_epsg}"
    )

    record_props: dict[str, Any] = {
        "jurisdiction_id": JURISDICTION_ID,
        "source_key": SOURCE_KEY,
        "source_record_id": SOURCE_RECORD_ID,
        "record_kind": RECORD_KIND,
        "source_scope": source_meta["scope"],
        "original_status": "derived_cma_minus_gcc_wards",
        "geometry_provenance": prov,
        "name": "Outer Chennai Metropolitan Area (CMA minus 200 GCC Wards)",
        "ward_no": None,
        "zone_no": "",
        "zone_name": "CMA Outer",
        "area_km2": area_km2,
        "cma_total_area_km2": cma_total_area_km2,
        "gcc_union_area_km2": gcc_union_area_km2,
        "disclosure": (
            "Derived non-GCC portion of Chennai Metropolitan Area "
            "(CMA.geojson minus 200 qualified GCC wards). Kept strictly "
            "separate from GCC 200-ward metrics."
        ),
    }
    validate_source_scoped_record(record_props)

    out_dir.mkdir(parents=True, exist_ok=True)
    qualified_fc = {
        "type": "FeatureCollection",
        "name": "cma_outer_qualified",
        "crs_display": cfg.crs.display_epsg,
        "crs_metric": cfg.crs.metric_epsg,
        "features": [
            {
                "type": "Feature",
                "properties": record_props,
                "geometry": mapping(outer_geom_wgs84),
            }
        ],
    }
    out_geojson = out_dir / "cma_outer.geojson"
    out_geojson.write_text(
        json.dumps(qualified_fc, ensure_ascii=False), encoding="utf-8"
    )

    cma_sha256 = sha256_file(cma_geojson_path)
    cma_size = cma_geojson_path.stat().st_size
    gcc_sha256 = sha256_file(gcc_wards_geojson_path)
    gcc_size = gcc_wards_geojson_path.stat().st_size

    cma_url = next(
        (u for u in source_meta.get("candidate_urls", []) if u.endswith("CMA.geojson")),
        source_meta["candidate_urls"][0] if source_meta.get("candidate_urls") else str(cma_geojson_path),
    )
    receipt = SourceReceipt(
        source_key=SOURCE_KEY,
        retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
        sha256=cma_sha256,
        byte_size=cma_size,
        upstream_url=cma_url,
        licence=source_meta["licence"],
        row_count_input=cma_feature_count,
        row_count_accepted=1,
        row_count_excluded=0,
    )

    report = {
        "receipt": asdict(receipt),
        "output_geojson": str(out_geojson),
        "jurisdiction_id": JURISDICTION_ID,
        "source_record_id": SOURCE_RECORD_ID,
        "record_kind": RECORD_KIND,
        "metric_epsg": cfg.crs.metric_epsg,
        "area_km2": area_km2,
        "cma_total_area_km2": cma_total_area_km2,
        "gcc_union_area_km2": gcc_union_area_km2,
        "gcc_wards_subtracted": gcc_feature_count,
        "repaired_geometries": repaired,
        "inputs": {
            "cma_geojson": {"path": str(cma_geojson_path), "sha256": cma_sha256, "byte_size": cma_size},
            "gcc_wards_geojson": {"path": str(gcc_wards_geojson_path), "sha256": gcc_sha256, "byte_size": gcc_size},
        },
    }
    (out_dir / "cma_outer_receipt.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compute and qualify outer-CMA polygon (CMA.geojson minus 200 GCC wards)"
    )
    parser.add_argument(
        "--cma-geojson",
        type=Path,
        default=ROOT / "data" / "raw" / "boundaries" / "CMA.geojson",
    )
    parser.add_argument(
        "--gcc-wards",
        type=Path,
        default=ROOT / "data" / "qualified" / "gcc_wards.geojson",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "data" / "qualified",
    )
    args = parser.parse_args()

    report = qualify_cma_outer(
        cma_geojson_path=args.cma_geojson,
        gcc_wards_geojson_path=args.gcc_wards,
        city_config_path=ROOT / "cities" / "chennai" / "city.config.json",
        sources_path=ROOT / "cities" / "chennai" / "sources.json",
        out_dir=args.out_dir,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
