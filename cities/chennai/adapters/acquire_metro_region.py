"""Acquire & qualify Chennai Metro Region outer local bodies, WorldPop clip, and 1 km^2 grid.

Expands ASTER/Arugil screening beyond the 200 GCC wards across 12 OSM
``admin_level=6`` sub-districts/corporations (Tambaram, Pallavaram, Vandalur, Avadi,
Poonamallee, Kundrathur, Thiruporur, Chengalpattu, Sriperumbudur, Thiruvallur,
Ponneri, Gummidipoondi) plus a gap-free 1 km^2 metric grid covering Outer CMA
and extended MTC/Suburban Rail corridors.

Strict isolation guarantees:
- All outer polygons have the 200 GCC wards subtracted in ``EPSG:32644`` (0 overlap).
- Never modifies ``gcc_wards.geojson``, ``worldpop_chennai_2025_100m.tif``, or
  ``worldpop_chennai_100m.csv`` so existing GCC receipts remain untouched.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import asdict
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys
import time
from typing import Any
import urllib.parse
import urllib.request

import numpy as np
from pyproj import Transformer
import rasterio
from rasterio.windows import from_bounds
from shapely.geometry import GeometryCollection, MultiPolygon, Point, Polygon, box, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform as shapely_transform, unary_union
from shapely.validation import make_valid

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cities.chennai.adapters.acquire_cma_grid import classify_outer_cma_subregion
from core.contracts import (
    SourceReceipt,
    load_city_config,
    sha256_file,
    validate_source_scoped_record,
)

SOURCE_KEY = "osm_chennai_metro_boundaries"
WORLDPOP_SOURCE_KEY = "worldpop_india_100m"
NOMINATIM_LOOKUP_URL = "https://nominatim.openstreetmap.org/lookup"

OUTER_LOCAL_BODY_SPECS: tuple[dict[str, Any], ...] = (
    # Outer CMA Ring
    {
        "id": "tambaram",
        "osm_id": 10326121,
        "name": "Tambaram",
        "name_local": "தாம்பரம்",
        "ring": "outer_cma",
        "jurisdiction_id": "in-tn-tambaram",
        "localities": ["Tambaram", "East Tambaram", "West Tambaram", "Perungalathur", "Medavakkam"],
        "localities_local": ["தாம்பரம்", "பெருங்களத்தூர்", "மேடவாக்கம்"],
    },
    {
        "id": "vandalur",
        "osm_id": 21568767,
        "name": "Vandalur · Kilambakkam",
        "name_local": "வண்டலூர் · கிளாம்பாக்கம்",
        "ring": "outer_cma",
        "jurisdiction_id": "in-tn-cma-other",
        "localities": ["Vandalur", "Kilambakkam KCBT", "Urapakkam", "Guduvanchery", "Kolapakkam", "Kandigai"],
        "localities_local": ["வண்டலூர்", "கிளாம்பாக்கம்", "ஊரப்பாக்கம்", "கூடுவாஞ்சேரி", "கொளப்பாக்கம்"],
    },
    {
        "id": "pallavaram",
        "osm_id": 10326417,
        "name": "Pallavaram",
        "name_local": "பல்லாவரம்",
        "ring": "outer_cma",
        "jurisdiction_id": "in-tn-tambaram",
        "localities": ["Pallavaram", "Chromepet", "Pammal", "Anakaputhur", "Pozhichalur"],
        "localities_local": ["பல்லாவரம்", "குரோம்பேட்டை", "பம்மல்", "அனகாபுத்தூர்"],
    },
    {
        "id": "avadi",
        "osm_id": 21492307,
        "name": "Avadi",
        "name_local": "ஆவடி",
        "ring": "outer_cma",
        "jurisdiction_id": "in-tn-avadi",
        "localities": ["Avadi", "Pattabiram", "Thirumullaivoyal", "Muthapudupet"],
        "localities_local": ["ஆவடி", "பட்டாபிராம்", "திருமுல்லைவாயல்"],
    },
    {
        "id": "poonamallee",
        "osm_id": 10302483,
        "name": "Poonamallee",
        "name_local": "பூந்தமல்லி",
        "ring": "outer_cma",
        "jurisdiction_id": "in-tn-cma-other",
        "localities": ["Poonamallee", "Thiruverkadu", "Karayanchavadi", "Kattupakkam"],
        "localities_local": ["பூந்தமல்லி", "திருவேற்காடு", "காட்டுப்பாக்கம்"],
    },
    {
        "id": "kundrathur",
        "osm_id": 21497291,
        "name": "Kundrathur",
        "name_local": "குன்றத்தூர்",
        "ring": "outer_cma",
        "jurisdiction_id": "in-tn-cma-other",
        "localities": ["Kundrathur", "Mangadu", "Iyyappanthangal", "Gerugambakkam"],
        "localities_local": ["குன்றத்தூர்", "மாங்காடு", "அய்யப்பன்தாங்கல்"],
    },
    # Extended Metro Ring
    {
        "id": "thiruporur",
        "osm_id": 10326415,
        "name": "Thiruporur · OMR South",
        "name_local": "திருப்போரூர் · OMR தெற்கு",
        "ring": "extended_metro",
        "jurisdiction_id": "in-tn-metro-outer",
        "localities": ["Navalur", "Siruseri SIPCOT", "Kelambakkam", "Kovalam", "Thiruporur", "Mamallapuram"],
        "localities_local": ["நாவலூர்", "சிறுசேரி", "கேளம்பாக்கம்", "கோவளம்", "திருப்போரூர்", "மாமல்லபுரம்"],
    },
    {
        "id": "chengalpattu",
        "osm_id": 10326124,
        "name": "Chengalpattu · GST Corridor",
        "name_local": "செங்கல்பட்டு · GST",
        "ring": "extended_metro",
        "jurisdiction_id": "in-tn-metro-outer",
        "localities": ["Maraimalai Nagar", "Singaperumal Koil", "Chengalpattu", "Mahindra World City"],
        "localities_local": ["மறைமலை நகர்", "சிங்கப்பெருமாள் கோவில்", "செங்கல்பட்டு"],
    },
    {
        "id": "sriperumbudur",
        "osm_id": 10326122,
        "name": "Sriperumbudur · NH48",
        "name_local": "ஸ்ரீபெரும்புதூர்",
        "ring": "extended_metro",
        "jurisdiction_id": "in-tn-metro-outer",
        "localities": ["Sriperumbudur", "Oragadam", "Sunguvarchatram", "Irungattukottai"],
        "localities_local": ["ஸ்ரீபெரும்புதூர்", "ஒரகடம்", "இருங்காட்டுக்கோட்டை"],
    },
    {
        "id": "thiruvallur",
        "osm_id": 6286168,
        "name": "Thiruvallur · West Rail",
        "name_local": "திருவள்ளூர்",
        "ring": "extended_metro",
        "jurisdiction_id": "in-tn-metro-outer",
        "localities": ["Thiruvallur", "Tiruninravur", "Veppampattu", "Sevvapet", "Kadambathur"],
        "localities_local": ["திருவள்ளூர்", "திருநின்றவூர்", "வேப்பம்பட்டு", "செவ்வாப்பேட்டை"],
    },
    {
        "id": "ponneri",
        "osm_id": 10302478,
        "name": "Ponneri · Red Hills–Minjur",
        "name_local": "பொன்னேரி · செங்குன்றம்–மீஞ்சூர்",
        "ring": "extended_metro",
        "jurisdiction_id": "in-tn-metro-outer",
        "localities": ["Red Hills", "Ennore", "Athipattu", "Minjur", "Ponneri", "Pulicat"],
        "localities_local": ["செங்குன்றம்", "எண்ணூர்", "மீஞ்சூர்", "பொன்னேரி"],
    },
    {
        "id": "gummidipoondi",
        "osm_id": 10302479,
        "name": "Gummidipoondi · North Rail",
        "name_local": "கும்மிடிப்பூண்டி",
        "ring": "extended_metro",
        "jurisdiction_id": "in-tn-metro-outer",
        "localities": ["Gummidipoondi", "Kavarapettai", "Elavur", "Arambakkam"],
        "localities_local": ["கும்மிடிப்பூண்டி", "கவரப்பேட்டை", "ஆரம்பாக்கம்"],
    },
)


def _extract_polygonal(geom: BaseGeometry, min_part_area_m2: float = 0.0) -> BaseGeometry:
    """Keep polygonal parts (optionally dropping tiny sliver components)."""
    if geom.is_empty:
        return GeometryCollection()
    parts: list[Polygon] = []
    if geom.geom_type == "Polygon":
        parts = [geom]
    elif geom.geom_type == "MultiPolygon":
        parts = list(geom.geoms)
    elif geom.geom_type == "GeometryCollection":
        for g in geom.geoms:
            if g.geom_type == "Polygon":
                parts.append(g)
            elif g.geom_type == "MultiPolygon":
                parts.extend(g.geoms)
    kept = [p for p in parts if not p.is_empty and p.area >= min_part_area_m2]
    if not kept:
        return GeometryCollection()
    if len(kept) == 1:
        return kept[0]
    return MultiPolygon(kept)


def _repair_polygonal(geom: BaseGeometry, min_part_area_m2: float = 0.0) -> BaseGeometry:
    if geom.is_empty:
        return GeometryCollection()
    g = geom
    if not g.is_valid:
        g = make_valid(g)
    g = g.buffer(0)
    return _extract_polygonal(g, min_part_area_m2=min_part_area_m2)


def fetch_osm_metro_boundaries(raw_out_path: Path, force: bool = False) -> Path:
    """Fetch the 12 OSM admin_level=6 boundary polygons via Nominatim /lookup."""
    if raw_out_path.exists() and not force:
        return raw_out_path

    osm_ids = ",".join(f"R{spec['osm_id']}" for spec in OUTER_LOCAL_BODY_SPECS)
    params = urllib.parse.urlencode(
        {
            "osm_ids": osm_ids,
            "format": "geojson",
            "polygon_geojson": 1,
        }
    )
    url = f"{NOMINATIM_LOOKUP_URL}?{params}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "arugil-chennai/2.0 (https://arugil-chennai.vercel.app)"
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        payload = resp.read()
    doc = json.loads(payload.decode("utf-8"))
    if doc.get("type") != "FeatureCollection" or len(doc.get("features", [])) < len(OUTER_LOCAL_BODY_SPECS):
        raise RuntimeError(
            f"Nominatim lookup returned unexpected feature count: {len(doc.get('features', []))}"
        )
    raw_out_path.parent.mkdir(parents=True, exist_ok=True)
    raw_out_path.write_text(
        json.dumps(doc, ensure_ascii=False), encoding="utf-8"
    )
    return raw_out_path


def qualify_metro_local_bodies(
    raw_geojson_path: Path,
    gcc_wards_path: Path,
    city_config_path: Path,
    out_geojson_path: Path,
    out_receipt_path: Path,
) -> dict[str, Any]:
    """Subtract GCC 200 wards and sequential overlaps in EPSG:32644 and validate."""
    cfg = load_city_config(city_config_path)
    raw_doc = json.loads(raw_geojson_path.read_text(encoding="utf-8"))
    gcc_doc = json.loads(gcc_wards_path.read_text(encoding="utf-8"))

    to_metric = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )
    to_wgs84 = Transformer.from_crs(
        cfg.crs.metric_epsg, cfg.crs.display_epsg, always_xy=True
    )

    gcc_geoms_m = [
        _repair_polygonal(shapely_transform(to_metric.transform, shape(feat["geometry"])))
        for feat in gcc_doc.get("features", [])
        if feat.get("geometry") is not None
    ]
    occupied_m = _repair_polygonal(unary_union(gcc_geoms_m))

    raw_by_osm_id: dict[int, dict[str, Any]] = {}
    for feat in raw_doc.get("features", []):
        props = feat.get("properties") or {}
        oid = props.get("osm_id")
        if oid is not None:
            raw_by_osm_id[int(oid)] = feat

    min_area_m2 = 250_000.0  # 0.25 km^2
    features_out: list[dict[str, Any]] = []
    excluded_ids: list[str] = []

    for spec in OUTER_LOCAL_BODY_SPECS:
        osm_id = int(spec["osm_id"])
        raw_feat = raw_by_osm_id.get(osm_id)
        if not raw_feat or not raw_feat.get("geometry"):
            excluded_ids.append(spec["id"])
            continue

        geom_m = _repair_polygonal(
            shapely_transform(to_metric.transform, shape(raw_feat["geometry"]))
        )
        # Subtract 200 GCC wards and any previously claimed outer local body (zero overlap)
        diff_m = _repair_polygonal(geom_m.difference(occupied_m), min_part_area_m2=min_area_m2)
        if diff_m.is_empty or diff_m.area < min_area_m2:
            excluded_ids.append(spec["id"])
            continue

        occupied_m = _repair_polygonal(unary_union([occupied_m, diff_m]))
        diff_wgs = _repair_polygonal(shapely_transform(to_wgs84.transform, diff_m))
        area_km2 = round(diff_m.area / 1_000_000.0, 4)
        cent_wgs = diff_wgs.centroid

        unit_id = f"METRO-LB-{spec['id'].upper()}"
        props_out = {
            "jurisdiction_id": spec["jurisdiction_id"],
            "source_key": SOURCE_KEY,
            "source_record_id": unit_id,
            "record_kind": "admin_metro_local_body",
            "source_scope": f"OSM admin_level=6 sub-district ({spec['name']}) excluding 200 GCC wards",
            "original_status": "osm_admin_level_6_subdistrict",
            "geometry_provenance": f"OSM relation/{osm_id} EPSG:4326 -> {cfg.crs.metric_epsg} difference -> EPSG:4326",
            "local_body_id": spec["id"],
            "name": spec["name"],
            "name_local": spec["name_local"],
            "ring": spec["ring"],
            "osm_relation_id": osm_id,
            "zone_no": "OUTER" if spec["ring"] == "outer_cma" else "EXT",
            "zone_name": spec["name"],
            "ward_no": spec["id"],
            "area_km2": area_km2,
            "centroid_wgs84": [round(float(cent_wgs.x), 5), round(float(cent_wgs.y), 5)],
            "localities": list(spec["localities"]),
            "localities_local": list(spec["localities_local"]),
        }
        validate_source_scoped_record(props_out)
        features_out.append(
            {
                "type": "Feature",
                "properties": props_out,
                "geometry": mapping(diff_wgs),
            }
        )

    out_geojson_path.parent.mkdir(parents=True, exist_ok=True)
    fc_out = {
        "type": "FeatureCollection",
        "name": "metro_local_bodies",
        "crs_display": cfg.crs.display_epsg,
        "crs_metric": cfg.crs.metric_epsg,
        "features": features_out,
    }
    out_geojson_path.write_text(
        json.dumps(fc_out, ensure_ascii=False), encoding="utf-8"
    )

    raw_sha = sha256_file(raw_geojson_path)
    receipt = SourceReceipt(
        source_key=SOURCE_KEY,
        retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
        sha256=raw_sha,
        byte_size=raw_geojson_path.stat().st_size,
        upstream_url=NOMINATIM_LOOKUP_URL,
        licence="ODbL-1.0 (© OpenStreetMap contributors)",
        row_count_input=len(OUTER_LOCAL_BODY_SPECS),
        row_count_accepted=len(features_out),
        row_count_excluded=len(excluded_ids),
    )
    receipt_doc = {
        "receipt": asdict(receipt),
        "city_id": cfg.city_id,
        "metric_epsg": cfg.crs.metric_epsg,
        "qualified_geojson": str(out_geojson_path),
        "accepted_ids": [f["properties"]["local_body_id"] for f in features_out],
        "excluded_ids": excluded_ids,
        "total_outer_area_km2": round(
            sum(float(f["properties"]["area_km2"]) for f in features_out), 2
        ),
    }
    out_receipt_path.write_text(
        json.dumps(receipt_doc, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return receipt_doc


def clip_and_qualify_metro_worldpop(
    national_tif_path: Path,
    clipped_metro_tif_path: Path,
    city_config_path: Path,
    out_csv_path: Path,
    force: bool = False,
) -> dict[str, Any]:
    """Clip WorldPop 100m India raster to metro_region_bbox_wgs84 (leaving CMA clip intact)."""
    if not national_tif_path.exists():
        raise FileNotFoundError(
            f"National WorldPop raster missing at {national_tif_path}; cannot clip Metro region."
        )
    cfg = load_city_config(city_config_path)
    bbox = tuple(float(v) for v in cfg.raw["extent"]["metro_region_bbox_wgs84"])
    minx, miny, maxx, maxy = bbox

    if force or not clipped_metro_tif_path.exists():
        with rasterio.open(national_tif_path) as src:
            win = from_bounds(minx, miny, maxx, maxy, src.transform).round_offsets().round_lengths()
            data = src.read(1, window=win)
            transform = src.window_transform(win)
            profile = src.profile.copy()
            profile.update(
                driver="GTiff",
                height=data.shape[0],
                width=data.shape[1],
                transform=transform,
                compress="lzw",
            )
            clipped_metro_tif_path.parent.mkdir(parents=True, exist_ok=True)
            with rasterio.open(clipped_metro_tif_path, "w", **profile) as dst:
                dst.write(data, 1)

    with rasterio.open(clipped_metro_tif_path) as src:
        data = src.read(1)
        transform = src.transform
        nodata = src.nodata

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

    out_csv_path.parent.mkdir(parents=True, exist_ok=True)
    with out_csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "cell_id",
                "lon",
                "lat",
                "x_metric",
                "y_metric",
                "population_modelled",
                "source_key",
            ]
        )
        for i in range(len(pops)):
            writer.writerow(
                [
                    f"WPM-{int(row_idx[i])}_{int(col_idx[i])}",
                    f"{lons_arr[i]:.6f}",
                    f"{lats_arr[i]:.6f}",
                    f"{xs_m[i]:.2f}",
                    f"{ys_m[i]:.2f}",
                    f"{pops[i]:.4f}",
                    WORLDPOP_SOURCE_KEY,
                ]
            )

    return {
        "clipped_tif": str(clipped_metro_tif_path),
        "clipped_tif_sha256": sha256_file(clipped_metro_tif_path),
        "out_csv": str(out_csv_path),
        "shape": [int(rows_n), int(cols_n)],
        "populated_cells": int(len(pops)),
        "total_population_modelled": round(float(pops.sum()), 1),
    }


def build_metro_region_grid(
    cma_outer_path: Path,
    cma_raw_path: Path,
    gcc_wards_path: Path,
    local_bodies_path: Path,
    stops_json_path: Path,
    city_config_path: Path,
    out_path: Path,
    cell_size_m: int = 1000,
    corridor_buffer_m: int = 1600,
    min_area_km2: float = 0.05,
) -> dict[str, Any]:
    """Generate 1 km^2 metric grid covering Outer CMA + GTFS corridor buffers inside outer local bodies."""
    cfg = load_city_config(city_config_path)
    to_metric = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )
    to_wgs84 = Transformer.from_crs(
        cfg.crs.metric_epsg, cfg.crs.display_epsg, always_xy=True
    )

    cma_outer_fc = json.loads(cma_outer_path.read_text(encoding="utf-8"))
    cma_raw_fc = json.loads(cma_raw_path.read_text(encoding="utf-8"))
    gcc_fc = json.loads(gcc_wards_path.read_text(encoding="utf-8"))
    lb_fc = json.loads(local_bodies_path.read_text(encoding="utf-8"))
    stops = json.loads(stops_json_path.read_text(encoding="utf-8"))

    gcc_union_m = _repair_polygonal(
        unary_union(
            [shapely_transform(to_metric.transform, shape(f["geometry"])) for f in gcc_fc["features"]]
        )
    )
    cma_union_m = _repair_polygonal(
        unary_union(
            [shapely_transform(to_metric.transform, shape(f["geometry"])) for f in cma_raw_fc["features"]]
        )
    )
    cma_outer_union_m = _repair_polygonal(
        unary_union(
            [shapely_transform(to_metric.transform, shape(f["geometry"])) for f in cma_outer_fc["features"]]
        )
    )

    lb_records: list[dict[str, Any]] = []
    for f in lb_fc["features"]:
        p = f["properties"]
        gm = _repair_polygonal(shapely_transform(to_metric.transform, shape(f["geometry"])))
        lb_records.append(
            {
                "id": p["local_body_id"],
                "name": p["name"],
                "ring": p["ring"],
                "geom_m": gm,
            }
        )
    lb_union_m = _repair_polygonal(unary_union([r["geom_m"] for r in lb_records]))

    stop_buffers_m = []
    for s in stops:
        lon = s.get("stop_lon")
        lat = s.get("stop_lat")
        if lon is None or lat is None:
            continue
        xm, ym = to_metric.transform(float(lon), float(lat))
        stop_buffers_m.append(Point(xm, ym).buffer(corridor_buffer_m))
    corridors_m = _repair_polygonal(unary_union(stop_buffers_m)).intersection(lb_union_m)

    target_union_m = _repair_polygonal(
        unary_union([cma_outer_union_m, corridors_m]).difference(gcc_union_m)
    )

    minx, miny, maxx, maxy = target_union_m.bounds
    x0 = math.floor(minx / cell_size_m) * cell_size_m
    y0 = math.floor(miny / cell_size_m) * cell_size_m

    features: list[dict[str, Any]] = []
    idx = 0
    x = x0
    while x < maxx:
        y = y0
        while y < maxy:
            cell_m = box(x, y, x + cell_size_m, y + cell_size_m)
            if cell_m.intersects(target_union_m):
                clipped_m = _repair_polygonal(cell_m.intersection(target_union_m))
                area_km2 = round(clipped_m.area / 1_000_000.0, 4)
                if area_km2 >= min_area_km2:
                    idx += 1
                    cent_m = clipped_m.centroid
                    clipped_wgs = shapely_transform(to_wgs84.transform, clipped_m)
                    cx, cy = clipped_wgs.centroid.x, clipped_wgs.centroid.y
                    in_cma = bool(cma_union_m.contains(cent_m) or cma_outer_union_m.intersects(cent_m))

                    matched_lb = None
                    best_overlap = 0.0
                    for r in lb_records:
                        if r["geom_m"].contains(cent_m):
                            matched_lb = r
                            break
                        if r["geom_m"].intersects(clipped_m):
                            ov = r["geom_m"].intersection(clipped_m).area
                            if ov > best_overlap:
                                best_overlap = ov
                                matched_lb = r

                    ring = "outer_cma" if in_cma else "extended_metro"
                    subregion = (
                        classify_outer_cma_subregion(cx, cy)
                        if in_cma
                        else (matched_lb["name"] if matched_lb else "Extended Metro Corridor")
                    )
                    unit_id = f"CMA-GRID-{idx:04d}"
                    props = {
                        "jurisdiction_id": "in-tn-cma-other" if in_cma else "in-tn-metro-outer",
                        "source_key": SOURCE_KEY,
                        "source_record_id": unit_id,
                        "record_kind": "admin_outer_cma_grid",
                        "source_scope": f"Metro Region {cell_size_m}m metric grid outside 200 GCC wards",
                        "original_status": "interim_metric_grid",
                        "geometry_provenance": f"{cfg.crs.metric_epsg} {cell_size_m}m grid -> {cfg.crs.display_epsg}",
                        "ward_no": idx,
                        "zone_no": "CMA" if in_cma else "EXT",
                        "zone_name": subregion,
                        "local_body_id": matched_lb["id"] if matched_lb else None,
                        "local_body_name": matched_lb["name"] if matched_lb else None,
                        "ring": ring,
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
        "name": f"metro_region_grid_{cell_size_m}m",
        "crs_display": cfg.crs.display_epsg,
        "crs_metric": cfg.crs.metric_epsg,
        "features": features,
    }
    out_path.write_text(json.dumps(out_fc, ensure_ascii=False), encoding="utf-8")
    return {
        "output_geojson": str(out_path),
        "cells_count": len(features),
        "outer_cma_cells": sum(1 for f in features if f["properties"]["ring"] == "outer_cma"),
        "extended_metro_cells": sum(1 for f in features if f["properties"]["ring"] == "extended_metro"),
        "total_area_km2": round(sum(float(f["properties"]["area_km2"]) for f in features), 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force-download", action="store_true")
    parser.add_argument("--skip-worldpop", action="store_true")
    parser.add_argument("--cell-size-m", type=int, default=1000)
    parser.add_argument("--corridor-buffer-m", type=int, default=1600)
    args = parser.parse_args()

    cfg_path = ROOT / "cities" / "chennai" / "city.config.json"
    raw_osm_path = ROOT / "data" / "raw" / "boundaries" / "osm_metro_local_bodies.geojson"
    gcc_wards_path = ROOT / "data" / "qualified" / "gcc_wards.geojson"
    cma_outer_path = ROOT / "data" / "qualified" / "cma_outer.geojson"
    cma_raw_path = ROOT / "data" / "raw" / "boundaries" / "CMA.geojson"
    stops_path = ROOT / "data" / "qualified" / "gtfs_stops.json"

    qual_lb_path = ROOT / "data" / "qualified" / "metro_local_bodies.geojson"
    qual_lb_rcpt_path = ROOT / "data" / "qualified" / "metro_local_bodies_receipt.json"
    grid_out_path = ROOT / "data" / "qualified" / "metro_region_grid_1km.geojson"

    nat_tif = ROOT / "data" / "raw" / "worldpop" / "ind_pop_2025_CN_100m_R2025A_v1.tif"
    metro_tif = ROOT / "data" / "raw" / "worldpop" / "worldpop_chennai_metro_2025_100m.tif"
    metro_wp_csv = ROOT / "data" / "qualified" / "worldpop_chennai_metro_100m.csv"

    fetch_osm_metro_boundaries(raw_osm_path, force=args.force_download)
    lb_res = qualify_metro_local_bodies(
        raw_geojson_path=raw_osm_path,
        gcc_wards_path=gcc_wards_path,
        city_config_path=cfg_path,
        out_geojson_path=qual_lb_path,
        out_receipt_path=qual_lb_rcpt_path,
    )
    wp_res = None
    if not args.skip_worldpop:
        wp_res = clip_and_qualify_metro_worldpop(
            national_tif_path=nat_tif,
            clipped_metro_tif_path=metro_tif,
            city_config_path=cfg_path,
            out_csv_path=metro_wp_csv,
            force=args.force_download,
        )
    grid_res = build_metro_region_grid(
        cma_outer_path=cma_outer_path,
        cma_raw_path=cma_raw_path,
        gcc_wards_path=gcc_wards_path,
        local_bodies_path=qual_lb_path,
        stops_json_path=stops_path,
        city_config_path=cfg_path,
        out_path=grid_out_path,
        cell_size_m=args.cell_size_m,
        corridor_buffer_m=args.corridor_buffer_m,
    )
    print(
        json.dumps(
            {
                "local_bodies": lb_res,
                "worldpop_metro": wp_res,
                "metro_grid": grid_res,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
