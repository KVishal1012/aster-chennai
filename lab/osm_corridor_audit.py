"""Real-barrier OpenStreetMap street-network walking shed corridor audit for ASTER Lab.

Audits study presets from ``presets.json`` across configurable walking radii
(default ``400 m`` and ``800 m``) by filtering operating ``gtfs_stops.json``
within ``preset_Distance_clip_m`` (default ``2200 m``) of each preset's
``center_wgs84`` in ``cfg.crs.metric_epsg`` and running
``core.network_walkshed.compute_network_walkshed``.

Quantifies how real urban physical barriers (rail corridors, Buckingham Canal,
Adyar/Cooum rivers, non-walkable arterials) shrink actual pedestrian catchment
area compared against straight-line Euclidean circles.

All outputs carry mandatory ``© OpenStreetMap contributors (ODbL-1.0)``
attribution and fail closed when neither ``--streets-geojson`` nor a reachable
``--fetch-overpass-preset`` source is available.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Any, Iterable, Sequence

import duckdb
from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cities.chennai.adapters.acquire_osm_context as acquire_osm_context
from cities.chennai.adapters.acquire_osm_context import (
    CONTEXT_ONLY_LABEL,
    OVERPASS_DEFAULT_URL,
    REQUIRED_LICENCE,
    SOURCE_KEY,
    fetch_overpass_streets_geojson,
)
from core.contracts import CityConfig, load_city_config
from core.network_walkshed import compute_network_walkshed

_ORIG_FETCH_OVERPASS = acquire_osm_context.fetch_overpass_streets_geojson

OSM_ODBL_ATTRIBUTION = "© OpenStreetMap contributors (ODbL-1.0)"
DEFAULT_RADII: tuple[int, ...] = (400, 800)
DEFAULT_PRESET_DISTANCE_CLIP_M: float = 2200.0


class AuditResultDict(dict):
    """Dictionary result that also supports integer indexing into ``results``."""

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, (int, slice)):
            return super().__getitem__("results")[key]
        return super().__getitem__(key)


def _extract_operating_stop_lon_lat(stop: dict[str, Any]) -> tuple[float, float] | None:
    lifecycle = str(stop.get("lifecycle", "operating")).strip().lower()
    if lifecycle != "operating":
        return None
    lat_val = stop.get("stop_lat", stop.get("lat"))
    lon_val = stop.get("stop_lon", stop.get("lon"))
    if lat_val is None or lon_val is None:
        return None
    return float(lon_val), float(lat_val)


def _load_streets_geojson(
    streets_geojson_path: dict[str, Any] | Path | str,
) -> dict[str, Any]:
    if isinstance(streets_geojson_path, dict):
        payload = streets_geojson_path
    elif isinstance(streets_geojson_path, (Path, str)):
        path = Path(streets_geojson_path)
        if not path.is_file():
            raise FileNotFoundError(
                f"Fail-closed: pedestrian street GeoJSON not found: {path}"
            )
        payload = json.loads(path.read_text(encoding="utf-8"))
    else:
        raise TypeError(
            f"streets_geojson_path must be a GeoJSON dict or path, got {type(streets_geojson_path).__name__}"
        )

    if not isinstance(payload, dict) or not payload.get("features"):
        raise ValueError(
            "Fail-closed: pedestrian street GeoJSON must be a FeatureCollection with at least one feature."
        )
    return payload


def compute_preset_bbox_wgs84(
    cfg: CityConfig,
    center_wgs84: Sequence[float],
    clip_m: float = DEFAULT_PRESET_DISTANCE_CLIP_M,
) -> tuple[float, float, float, float]:
    """Compute a ``(min_lon, min_lat, max_lon, max_lat)`` WGS84 bbox around ``center_wgs84``."""
    if len(center_wgs84) < 2:
        raise ValueError(f"Expected [lon, lat] center_wgs84, got {center_wgs84!r}")
    clip_dist = float(clip_m)
    if clip_dist <= 0:
        raise ValueError(f"clip_m must be positive, got {clip_m}")

    to_metric = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )
    to_display = Transformer.from_crs(
        cfg.crs.metric_epsg, cfg.crs.display_epsg, always_xy=True
    )
    cx, cy = to_metric.transform(float(center_wgs84[0]), float(center_wgs84[1]))
    min_lon, min_lat = to_display.transform(cx - clip_dist, cy - clip_dist)
    max_lon, max_lat = to_display.transform(cx + clip_dist, cy + clip_dist)
    return (
        round(min(min_lon, max_lon), 6),
        round(min(min_lat, max_lat), 6),
        round(max(min_lon, max_lon), 6),
        round(max(min_lat, max_lat), 6),
    )


def fetch_preset_overpass_streets(
    city_config_path: Path | str,
    presets_path: Path | str,
    preset_id: str,
    clip_m: float = DEFAULT_PRESET_DISTANCE_CLIP_M,
    overpass_url: str = OVERPASS_DEFAULT_URL,
    timeout_s: int = 60,
) -> dict[str, Any]:
    """Fetch walkable OSM streets around a preset's bbox via Overpass, failing closed on error."""
    cfg = load_city_config(Path(city_config_path))
    presets_doc = json.loads(Path(presets_path).read_text(encoding="utf-8"))
    presets_list = (
        presets_doc.get("presets", [])
        if isinstance(presets_doc, dict)
        else list(presets_doc)
    )
    preset = next(
        (p for p in presets_list if p.get("preset_id") == preset_id),
        None,
    )
    if preset is None:
        raise ValueError(
            f"Fail-closed: preset_id {preset_id!r} not found in {presets_path}"
        )

    bbox_wgs84 = compute_preset_bbox_wgs84(
        cfg, preset["center_wgs84"], clip_m=clip_m
    )

    fn = (
        fetch_overpass_streets_geojson
        if fetch_overpass_streets_geojson is not _ORIG_FETCH_OVERPASS
        else acquire_osm_context.fetch_overpass_streets_geojson
    )

    try:
        if overpass_url == OVERPASS_DEFAULT_URL and timeout_s == 60:
            streets_fc = fn(bbox_wgs84)
        else:
            streets_fc = fn(
                bbox_wgs84, overpass_url=overpass_url, timeout_s=timeout_s
            )
    except Exception as exc:
        raise RuntimeError(
            f"Fail-closed: Overpass API unreachable for preset {preset_id!r} "
            f"(bbox={bbox_wgs84}) and no --streets-geojson supplied: {exc}"
        ) from exc

    if not isinstance(streets_fc, dict) or not streets_fc.get("features"):
        raise RuntimeError(
            f"Fail-closed: Overpass returned 0 walkable street features for preset "
            f"{preset_id!r} (bbox={bbox_wgs84}) and no --streets-geojson supplied."
        )
    return streets_fc


def run_corridor_walkshed_audit(
    city_config_path: Path | str,
    presets_path: Path | str,
    qualified_dir: Path | str,
    streets_geojson_path: dict[str, Any] | Path | str,
    db_path: Path | str | None = None,
    radii: Iterable[int] = DEFAULT_RADII,
    preset_Distance_clip_m: float = DEFAULT_PRESET_DISTANCE_CLIP_M,
    *,
    preset_distance_clip_m: float | None = None,
) -> AuditResultDict:
    """Run street-network vs Euclidean walkshed audit across study presets and radii.

    Parameters
    ----------
    city_config_path:
        Path to ``city.config.json``.
    presets_path:
        Path to ``presets.json``.
    qualified_dir:
        Path to qualified data directory containing ``gtfs_stops.json``.
    streets_geojson_path:
        Path to pedestrian street GeoJSON (or pre-loaded GeoJSON FeatureCollection dict).
    db_path:
        Optional path to Lab DuckDB file. If provided and exists, persists results
        into table ``osm_walkshed_audit``.
    radii:
        Iterable of walking distance radii in metres (default ``(400, 800)``).
    preset_Distance_clip_m:
        Distance in metres in ``cfg.crs.metric_epsg`` around each preset's
        ``center_wgs84`` used to filter local stops (default ``2200``).
    """
    clip_m = float(
        preset_distance_clip_m
        if preset_distance_clip_m is not None
        else preset_Distance_clip_m
    )
    if clip_m <= 0:
        raise ValueError(
            f"preset_Distance_clip_m must be positive, got {clip_m}"
        )

    radii_tuple = tuple(int(r) for r in radii)
    if not radii_tuple or any(r <= 0 for r in radii_tuple):
        raise ValueError(f"Invalid radii: {radii_tuple}")

    cfg = load_city_config(Path(city_config_path))
    presets_doc = json.loads(Path(presets_path).read_text(encoding="utf-8"))
    presets_list = (
        presets_doc.get("presets", [])
        if isinstance(presets_doc, dict)
        else list(presets_doc)
    )

    stops_path = Path(qualified_dir) / "gtfs_stops.json"
    if not stops_path.is_file():
        raise FileNotFoundError(f"Qualified stops file not found: {stops_path}")
    raw_stops = json.loads(stops_path.read_text(encoding="utf-8"))
    stops_list = (
        raw_stops.get("stops", [])
        if isinstance(raw_stops, dict)
        else list(raw_stops)
    )

    streets_fc = _load_streets_geojson(streets_geojson_path)

    to_metric = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )

    projected_stops: list[tuple[float, float, dict[str, Any]]] = []
    for stop in stops_list:
        if not isinstance(stop, dict):
            continue
        coords = _extract_operating_stop_lon_lat(stop)
        if coords is None:
            continue
        lon, lat = coords
        sx, sy = to_metric.transform(lon, lat)
        projected_stops.append((float(sx), float(sy), stop))

    audit_rows: list[dict[str, Any]] = []
    for preset in presets_list:
        preset_id = str(preset["preset_id"])
        label = str(preset.get("label", preset_id))
        center = preset.get("center_wgs84")
        if not isinstance(center, (list, tuple)) or len(center) < 2:
            raise ValueError(
                f"Preset {preset_id!r} missing valid center_wgs84: {center!r}"
            )
        cx, cy = to_metric.transform(float(center[0]), float(center[1]))

        local_stops = [
            stop
            for sx, sy, stop in projected_stops
            if math.hypot(sx - cx, sy - cy) <= clip_m
        ]

        for radius_m in radii_tuple:
            ws = compute_network_walkshed(
                cfg,
                local_stops,
                streets_fc,
                max_distance_m=int(radius_m),
            )
            audit_rows.append(
                {
                    "preset_id": preset_id,
                    "label": label,
                    "radius_m": int(radius_m),
                    "snapped_stops_count": int(ws["stops_snapped"]),
                    "euclidean_area_m2": float(ws["euclidean_area_m2"]),
                    "network_area_m2": float(ws["network_area_m2"]),
                    "network_to_euclidean_ratio": float(
                        ws["network_to_euclidean_ratio"]
                    ),
                    "barrier_penalty_pct": float(ws["barrier_penalty_pct"]),
                    "attribution": OSM_ODBL_ATTRIBUTION,
                }
            )

    db_persisted = False
    db_file = Path(db_path) if db_path is not None else None
    if db_file is not None and db_file.exists():
        con = duckdb.connect(str(db_file))
        try:
            con.execute("DROP TABLE IF EXISTS osm_walkshed_audit")
            con.execute(
                """
                CREATE TABLE osm_walkshed_audit (
                    preset_id VARCHAR,
                    label VARCHAR,
                    radius_m INTEGER,
                    snapped_stops_count INTEGER,
                    euclidean_area_m2 DOUBLE,
                    network_area_m2 DOUBLE,
                    network_to_euclidean_ratio DOUBLE,
                    barrier_penalty_pct DOUBLE,
                    attribution VARCHAR
                )
                """
            )
            if audit_rows:
                con.executemany(
                    "INSERT INTO osm_walkshed_audit VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            r["preset_id"],
                            r["label"],
                            r["radius_m"],
                            r["snapped_stops_count"],
                            r["euclidean_area_m2"],
                            r["network_area_m2"],
                            r["network_to_euclidean_ratio"],
                            r["barrier_penalty_pct"],
                            r["attribution"],
                        )
                        for r in audit_rows
                    ],
                )
            db_persisted = True
        finally:
            con.close()

    return AuditResultDict(
        {
            "city_id": cfg.city_id,
            "metric_epsg": cfg.crs.metric_epsg,
            "source_key": SOURCE_KEY,
            "licence": REQUIRED_LICENCE,
            "attribution": OSM_ODBL_ATTRIBUTION,
            "context_only": True,
            "usage_label": CONTEXT_ONLY_LABEL,
            "radii_metres": list(radii_tuple),
            "preset_Distance_clip_m": clip_m,
            "presets_count": len(presets_list),
            "rows_count": len(audit_rows),
            "db_persisted": db_persisted,
            "db_path": str(db_file) if db_file is not None else None,
            "results": audit_rows,
            "rows": audit_rows,
            "corridors": audit_rows,
        }
    )


def _parse_radii_tokens(tokens: Sequence[str] | str) -> tuple[int, ...]:
    if isinstance(tokens, str):
        raw_parts = tokens.split(",")
    else:
        raw_parts = []
        for tok in tokens:
            raw_parts.extend(str(tok).split(","))
    radii = tuple(int(p.strip()) for p in raw_parts if p.strip())
    if not radii or any(r <= 0 for r in radii):
        raise ValueError(f"Invalid radii specification: {tokens!r}")
    return radii


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run real-barrier OpenStreetMap street-network walking shed audit "
            "across study presets (ODbL-1.0; fails closed without valid street data)."
        )
    )
    parser.add_argument(
        "--streets-geojson",
        type=Path,
        default=None,
        help="Path to local pedestrian street GeoJSON (EPSG:4326 LineString/MultiLineString).",
    )
    parser.add_argument(
        "--fetch-overpass-preset",
        type=str,
        default=None,
        help="Study preset_id to query walkable streets from Overpass API around its bbox.",
    )
    parser.add_argument(
        "--overpass-url",
        type=str,
        default=OVERPASS_DEFAULT_URL,
        help="Overpass API interpreter endpoint URL.",
    )
    parser.add_argument(
        "--overpass-timeout",
        type=int,
        default=60,
        help="Overpass API query timeout in seconds (default: 60).",
    )
    parser.add_argument(
        "--city-config",
        type=Path,
        default=ROOT / "cities" / "chennai" / "city.config.json",
        help="Path to city.config.json.",
    )
    parser.add_argument(
        "--presets",
        type=Path,
        default=ROOT / "cities" / "chennai" / "presets.json",
        help="Path to presets.json.",
    )
    parser.add_argument(
        "--qualified-dir",
        type=Path,
        default=ROOT / "data" / "qualified",
        help="Path to qualified data directory containing gtfs_stops.json.",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=ROOT / "data" / "lab" / "aster_chennai_lab.duckdb",
        help="Path to Lab DuckDB file (persists osm_walkshed_audit if file exists).",
    )
    parser.add_argument(
        "--radii",
        nargs="+",
        default=["400,800"],
        help="Walking shed radii in metres (default: 400,800).",
    )
    parser.add_argument(
        "--preset-distance-clip-m",
        type=float,
        default=DEFAULT_PRESET_DISTANCE_CLIP_M,
        help="Stop clip distance in metres around preset center (default: 2200).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    has_local_streets = args.streets_geojson is not None
    has_overpass_preset = bool(
        args.fetch_overpass_preset and str(args.fetch_overpass_preset).strip()
    )

    if not has_local_streets and not has_overpass_preset:
        parser.error(
            "Fail-closed: must provide --streets-geojson <path> or "
            "--fetch-overpass-preset <preset_id>. Never fabricates synthetic street networks."
        )

    try:
        radii = _parse_radii_tokens(args.radii)
    except ValueError as exc:
        print(f"Fail-closed: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

    streets_source: dict[str, Any] | Path
    if has_local_streets and args.streets_geojson.is_file():
        streets_source = args.streets_geojson
    elif has_overpass_preset:
        try:
            streets_source = fetch_preset_overpass_streets(
                city_config_path=args.city_config,
                presets_path=args.presets,
                preset_id=str(args.fetch_overpass_preset).strip(),
                clip_m=args.preset_distance_clip_m,
                overpass_url=args.overpass_url,
                timeout_s=args.overpass_timeout,
            )
        except Exception as exc:
            print(f"Error: {exc}", file=sys.stderr)
            raise SystemExit(2) from exc
    else:
        print(
            f"Error: Fail-closed: pedestrian street GeoJSON not found: {args.streets_geojson}",
            file=sys.stderr,
        )
        raise SystemExit(2)

    try:
        result = run_corridor_walkshed_audit(
            city_config_path=args.city_config,
            presets_path=args.presets,
            qualified_dir=args.qualified_dir,
            streets_geojson_path=streets_source,
            db_path=args.db_path,
            radii=radii,
            preset_Distance_clip_m=args.preset_distance_clip_m,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
