"""OpenStreetMap Chennai street/walk-network context adapter.

Qualifies ``osm_chennai_context`` from a local street GeoJSON file
(``--input-geojson``) or an optional Overpass API bounding-box query
(``--overpass-bbox``), records a SHA-256 ``SourceReceipt`` and mandatory
``ODbL-1.0`` attribution into ``data/qualified/osm_context_receipt.json``,
and strictly labels all outputs as cartographic / walk-network context only
(never an official municipal asset registry).
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from shapely.geometry import mapping, shape

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.contracts import (
    ExclusionEntry,
    SourceReceipt,
    load_city_config,
    sha256_file,
    validate_source_scoped_record,
)

SOURCE_KEY = "osm_chennai_context"
REQUIRED_LICENCE = "ODbL-1.0"
ODBL_ATTRIBUTION = (
    "© OpenStreetMap contributors (ODbL-1.0). "
    "Data available under the Open Database License: "
    "https://www.openstreetmap.org/copyright"
)
CONTEXT_ONLY_LABEL = (
    "CARTOGRAPHIC & WALK-NETWORK CONTEXT ONLY: OpenStreetMap street/rail/waterway "
    "data is used strictly as pedestrian walk-network and cartographic context, "
    "NOT as an official municipal asset registry or legal road boundary."
)
OVERPASS_DEFAULT_URL = "https://overpass-api.de/api/interpreter"
ALLOWED_GEOM_TYPES: frozenset[str] = frozenset({"LineString", "MultiLineString"})


def parse_bbox_arg(bbox_str: str) -> tuple[float, float, float, float]:
    """Parse ``min_lon,min_lat,max_lon,max_lat`` into a validated 4-tuple."""
    parts = [p.strip() for p in bbox_str.split(",") if p.strip()]
    if len(parts) != 4:
        raise ValueError(
            f"Expected 4 comma-separated floats 'min_lon,min_lat,max_lon,max_lat', got {bbox_str!r}"
        )
    min_lon, min_lat, max_lon, max_lat = (float(p) for p in parts)
    if min_lon >= max_lon or min_lat >= max_lat:
        raise ValueError(
            f"Invalid bbox ordering (min must be < max): {(min_lon, min_lat, max_lon, max_lat)}"
        )
    return (min_lon, min_lat, max_lon, max_lat)


def build_overpass_walk_network_query(
    bbox_wgs84: tuple[float, float, float, float],
    timeout_s: int = 60,
) -> str:
    """Build an Overpass QL query for walkable highway ways in ``(min_lon, min_lat, max_lon, max_lat)``."""
    min_lon, min_lat, max_lon, max_lat = bbox_wgs84
    return (
        f"[out:json][timeout:{int(timeout_s)}];\n"
        f'(\n'
        f'  way["highway"]["highway"!~"^(motorway|motorway_link)$"]["foot"!="no"]'
        f"({min_lat},{min_lon},{max_lat},{max_lon});\n"
        f");\n"
        f"out geom;\n"
    )


def overpass_json_to_geojson(overpass_payload: dict[str, Any]) -> dict[str, Any]:
    """Convert an Overpass JSON ``out geom`` response into a GeoJSON FeatureCollection."""
    features: list[dict[str, Any]] = []
    for element in overpass_payload.get("elements", []):
        if element.get("type") != "way":
            continue
        geom_pts = element.get("geometry") or []
        coords = [
            [float(pt["lon"]), float(pt["lat"])]
            for pt in geom_pts
            if "lon" in pt and "lat" in pt
        ]
        if len(coords) < 2:
            continue
        tags = element.get("tags") or {}
        props: dict[str, Any] = {
            "osm_id": element.get("id"),
            "highway": tags.get("highway", ""),
            "name": tags.get("name", ""),
        }
        if "foot" in tags:
            props["foot"] = tags["foot"]
        if "surface" in tags:
            props["surface"] = tags["surface"]
        features.append(
            {
                "type": "Feature",
                "properties": props,
                "geometry": {
                    "type": "LineString",
                    "coordinates": coords,
                },
            }
        )
    return {
        "type": "FeatureCollection",
        "features": features,
    }


def fetch_overpass_bbox(
    bbox_wgs84: tuple[float, float, float, float],
    overpass_url: str = OVERPASS_DEFAULT_URL,
    timeout_s: int = 60,
) -> dict[str, Any]:
    """Query an Overpass endpoint for walkable street geometries in ``bbox_wgs84``."""
    query = build_overpass_walk_network_query(bbox_wgs84, timeout_s=timeout_s)
    body = urlencode({"data": query}).encode("utf-8")
    req = Request(
        overpass_url,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
            "User-Agent": "ASTER-Chennai-OSM-Context-Adapter/1.0",
        },
        method="POST",
    )
    try:
        import ssl
        import certifi

        ssl_ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ssl_ctx = None
    with urlopen(req, timeout=timeout_s, context=ssl_ctx) as resp:
        raw_payload = json.loads(resp.read().decode("utf-8"))
    return overpass_json_to_geojson(raw_payload)


def fetch_overpass_streets_geojson(
    bbox_wgs84: tuple[float, float, float, float] | list[float] | float,
    *args: Any,
    overpass_url: str = OVERPASS_DEFAULT_URL,
    timeout_s: int = 60,
) -> dict[str, Any]:
    """Query an Overpass endpoint for walkable street GeoJSON in ``bbox_wgs84``."""
    if isinstance(bbox_wgs84, (int, float)):
        if len(args) < 3:
            raise ValueError(
                "Expected bbox 4-tuple or 4 floats (min_lon, min_lat, max_lon, max_lat)"
            )
        bbox_tuple = (
            float(bbox_wgs84),
            float(args[0]),
            float(args[1]),
            float(args[2]),
        )
        if len(args) >= 4 and isinstance(args[3], str):
            overpass_url = args[3]
        if len(args) >= 5 and isinstance(args[4], (int, float)):
            timeout_s = int(args[4])
    else:
        vals = list(bbox_wgs84)
        if len(vals) != 4:
            raise ValueError(
                f"Expected 4-element bbox (min_lon, min_lat, max_lon, max_lat), got {bbox_wgs84!r}"
            )
        bbox_tuple = (
            float(vals[0]),
            float(vals[1]),
            float(vals[2]),
            float(vals[3]),
        )
        if len(args) >= 1 and isinstance(args[0], str):
            overpass_url = args[0]
        if len(args) >= 2 and isinstance(args[1], (int, float)):
            timeout_s = int(args[1])

    if bbox_tuple[0] >= bbox_tuple[2] or bbox_tuple[1] >= bbox_tuple[3]:
        raise ValueError(
            f"Invalid bbox ordering (min must be < max): {bbox_tuple}"
        )
    return fetch_overpass_bbox(
        bbox_tuple,
        overpass_url=overpass_url,
        timeout_s=timeout_s,
    )


def qualify_osm_context(
    input_geojson: Path | None,
    city_config_path: Path,
    sources_path: Path,
    out_dir: Path,
    overpass_bbox: tuple[float, float, float, float] | None = None,
    overpass_url: str = OVERPASS_DEFAULT_URL,
) -> dict[str, Any]:
    """Qualify OSM street/walk-network context and emit receipt with ODbL-1.0 attribution."""
    if input_geojson is None and overpass_bbox is None:
        raise ValueError(
            "Provide either --input-geojson (local street GeoJSON) or --overpass-bbox "
            "to qualify osm_chennai_context."
        )

    cfg = load_city_config(city_config_path)
    sources_doc = json.loads(sources_path.read_text(encoding="utf-8"))
    source_meta = next(
        s for s in sources_doc["sources"] if s["source_key"] == SOURCE_KEY
    )

    licence = str(source_meta.get("licence") or REQUIRED_LICENCE).strip()
    if licence != REQUIRED_LICENCE:
        raise ValueError(
            f"osm_chennai_context must carry mandatory {REQUIRED_LICENCE} licence, got {licence!r}"
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    retrieved_at = datetime.now(timezone.utc).isoformat()

    if input_geojson is not None:
        input_path = Path(input_geojson)
        if not input_path.is_file():
            raise FileNotFoundError(f"Input GeoJSON not found: {input_path}")
        raw_doc = json.loads(input_path.read_text(encoding="utf-8"))
        input_sha256 = sha256_file(input_path)
        input_byte_size = input_path.stat().st_size
        upstream_url = (
            source_meta["candidate_urls"][0]
            if source_meta.get("candidate_urls")
            else str(input_path)
        )
        acquisition_mode = "local_geojson"
    else:
        assert overpass_bbox is not None
        raw_doc = fetch_overpass_bbox(overpass_bbox, overpass_url=overpass_url)
        raw_snapshot_path = out_dir / "osm_context_overpass_raw.geojson"
        raw_snapshot_path.write_text(
            json.dumps(raw_doc, ensure_ascii=False),
            encoding="utf-8",
        )
        input_sha256 = sha256_file(raw_snapshot_path)
        input_byte_size = raw_snapshot_path.stat().st_size
        upstream_url = overpass_url
        acquisition_mode = "overpass_bbox"

    raw_features = raw_doc.get("features", []) if isinstance(raw_doc, dict) else []
    exclusions: list[ExclusionEntry] = []
    qualified_features: list[dict[str, Any]] = []

    for idx, feat in enumerate(raw_features):
        props_in = feat.get("properties") if isinstance(feat, dict) else None
        props_in = props_in if isinstance(props_in, dict) else {}
        osm_id = props_in.get("osm_id", props_in.get("id"))
        rec_id = f"osm-way-{osm_id}" if osm_id is not None else f"osm-feat-{idx}"

        geom_raw = feat.get("geometry") if isinstance(feat, dict) else None
        if not geom_raw or not isinstance(geom_raw, dict):
            exclusions.append(
                ExclusionEntry(
                    source_key=SOURCE_KEY,
                    source_record_id=rec_id,
                    reason_code="missing_geometry",
                    detail=f"Feature {rec_id} has no geometry",
                )
            )
            continue

        geom_type = geom_raw.get("type")
        if geom_type not in ALLOWED_GEOM_TYPES:
            exclusions.append(
                ExclusionEntry(
                    source_key=SOURCE_KEY,
                    source_record_id=rec_id,
                    reason_code="non_line_geometry",
                    detail=f"Expected LineString/MultiLineString, got {geom_type!r}",
                )
            )
            continue

        try:
            geom_obj = shape(geom_raw)
        except Exception as exc:
            exclusions.append(
                ExclusionEntry(
                    source_key=SOURCE_KEY,
                    source_record_id=rec_id,
                    reason_code="invalid_geometry",
                    detail=f"Could not parse geometry for {rec_id}: {exc}",
                )
            )
            continue

        if geom_obj.is_empty:
            exclusions.append(
                ExclusionEntry(
                    source_key=SOURCE_KEY,
                    source_record_id=rec_id,
                    reason_code="empty_geometry",
                    detail=f"Empty geometry on {rec_id}",
                )
            )
            continue

        record_props: dict[str, Any] = {
            "jurisdiction_id": str(props_in.get("jurisdiction_id") or "in-tn-gcc").strip(),
            "source_key": SOURCE_KEY,
            "source_record_id": rec_id,
            "record_kind": "osm_walk_network_segment",
            "source_scope": source_meta["scope"],
            "original_status": "cartographic_walk_network_context_only",
            "geometry_provenance": f"{cfg.crs.display_epsg} (OpenStreetMap context extract)",
            "context_only": True,
            "not_official_registry": True,
            "licence": REQUIRED_LICENCE,
            "attribution": ODBL_ATTRIBUTION,
            "highway": str(props_in.get("highway") or "").strip(),
            "name": str(props_in.get("name") or "").strip(),
        }
        if osm_id is not None:
            record_props["osm_id"] = osm_id
        if "foot" in props_in:
            record_props["foot"] = str(props_in["foot"]).strip()

        validate_source_scoped_record(record_props)
        qualified_features.append(
            {
                "type": "Feature",
                "properties": record_props,
                "geometry": mapping(geom_obj),
            }
        )

    out_geojson_path = out_dir / "osm_chennai_context.geojson"
    qualified_fc: dict[str, Any] = {
        "type": "FeatureCollection",
        "name": "osm_chennai_context",
        "city_id": cfg.city_id,
        "source_key": SOURCE_KEY,
        "licence": REQUIRED_LICENCE,
        "attribution": ODBL_ATTRIBUTION,
        "attribution_required": True,
        "context_only": True,
        "usage_label": CONTEXT_ONLY_LABEL,
        "crs_display": cfg.crs.display_epsg,
        "crs_metric": cfg.crs.metric_epsg,
        "features": qualified_features,
    }
    out_geojson_path.write_text(
        json.dumps(qualified_fc, ensure_ascii=False),
        encoding="utf-8",
    )
    output_sha256 = sha256_file(out_geojson_path)

    receipt = SourceReceipt(
        source_key=SOURCE_KEY,
        retrieved_at_utc=retrieved_at,
        sha256=input_sha256,
        byte_size=input_byte_size,
        upstream_url=upstream_url,
        licence=REQUIRED_LICENCE,
        row_count_input=len(raw_features),
        row_count_accepted=len(qualified_features),
        row_count_excluded=len(exclusions),
    )

    receipt_report: dict[str, Any] = {
        "receipt": asdict(receipt),
        "city_id": cfg.city_id,
        "source_key": SOURCE_KEY,
        "acquisition_mode": acquisition_mode,
        "licence": REQUIRED_LICENCE,
        "attribution": ODBL_ATTRIBUTION,
        "attribution_required": True,
        "context_only": True,
        "not_official_registry": True,
        "usage_label": CONTEXT_ONLY_LABEL,
        "disclosure": CONTEXT_ONLY_LABEL,
        "crs_display": cfg.crs.display_epsg,
        "crs_metric": cfg.crs.metric_epsg,
        "output_geojson": str(out_geojson_path),
        "output_sha256": output_sha256,
        "features_input": len(raw_features),
        "features_accepted": len(qualified_features),
        "features_excluded": len(exclusions),
        "exclusions": [asdict(e) for e in exclusions],
    }
    if overpass_bbox is not None:
        receipt_report["overpass_bbox_wgs84"] = list(overpass_bbox)

    receipt_path = out_dir / "osm_context_receipt.json"
    receipt_path.write_text(
        json.dumps(receipt_report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return receipt_report


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Qualify OpenStreetMap Chennai street/walk-network context "
            "(cartographic & walk-network context only; ODbL-1.0)."
        )
    )
    parser.add_argument(
        "--input-geojson",
        type=Path,
        default=None,
        help="Path to local street GeoJSON (LineString/MultiLineString features in EPSG:4326).",
    )
    parser.add_argument(
        "--overpass-bbox",
        type=str,
        default=None,
        help="Optional Overpass query bbox as 'min_lon,min_lat,max_lon,max_lat' in EPSG:4326.",
    )
    parser.add_argument(
        "--overpass-url",
        type=str,
        default=OVERPASS_DEFAULT_URL,
        help="Overpass API interpreter URL (used only with --overpass-bbox).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "data" / "qualified",
    )
    args = parser.parse_args()

    bbox_tuple = parse_bbox_arg(args.overpass_bbox) if args.overpass_bbox else None
    report = qualify_osm_context(
        input_geojson=args.input_geojson,
        city_config_path=ROOT / "cities" / "chennai" / "city.config.json",
        sources_path=ROOT / "cities" / "chennai" / "sources.json",
        out_dir=args.out_dir,
        overpass_bbox=bbox_tuple,
        overpass_url=args.overpass_url,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
