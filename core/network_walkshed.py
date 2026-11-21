"""City-agnostic street-network pedestrian walking shed engine.

Builds an undirected pedestrian street graph from GeoJSON ``LineString`` /
``MultiLineString`` features projected into the city's configured
``cfg.crs.metric_epsg``, snaps transit stops to the nearest graph node within a
configurable tolerance, runs multi-source Dijkstra (``heapq``) up to
``max_distance_m``, buffers the reachable street-edge union by
``corridor_buffer_m``, and compares the network walkshed area against the
straight-line Euclidean circle union to quantify physical barrier penalties.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import heapq
import json
import math
from pathlib import Path
from typing import Any, Iterable

from pyproj import Transformer
from shapely.geometry import GeometryCollection, LineString, Point, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform as shapely_transform, unary_union
from shapely.strtree import STRtree

from core.contracts import CityConfig

NON_WALKABLE_HIGHWAYS: frozenset[str] = frozenset({"motorway", "motorway_link"})
DEFAULT_SNAP_TOLERANCE_M: float = 150.0


@dataclass(frozen=True)
class PedestrianGraph:
    """Undirected metric-projected pedestrian street graph."""

    metric_epsg: str
    node_coords: tuple[tuple[float, float], ...]
    node_points: tuple[Point, ...]
    adjacency: dict[int, tuple[tuple[int, float], ...]]
    edges: tuple[tuple[int, int, float], ...]
    node_tree: STRtree | None

    @property
    def node_count(self) -> int:
        return len(self.node_coords)

    @property
    def edge_count(self) -> int:
        return len(self.edges)


def _load_geojson_payload(streets_geojson: dict[str, Any] | Path | str) -> dict[str, Any]:
    if isinstance(streets_geojson, (Path, str)):
        return json.loads(Path(streets_geojson).read_text(encoding="utf-8"))
    if isinstance(streets_geojson, dict):
        return streets_geojson
    raise TypeError(
        f"streets_geojson must be a GeoJSON dict or file path, got {type(streets_geojson).__name__}"
    )


def _is_walkable_properties(props: dict[str, Any] | None) -> bool:
    if not props:
        return True
    highway = str(props.get("highway") or "").strip().lower()
    if highway in NON_WALKABLE_HIGHWAYS:
        return False
    foot = str(props.get("foot") or "").strip().lower()
    if foot == "no":
        return False
    return True


def _extract_linestrings(geom: BaseGeometry) -> list[LineString]:
    if geom.is_empty:
        return []
    if geom.geom_type == "LineString":
        return [geom] if len(geom.coords) >= 2 else []
    if geom.geom_type == "MultiLineString":
        return [g for g in geom.geoms if not g.is_empty and len(g.coords) >= 2]
    if geom.geom_type == "GeometryCollection":
        lines: list[LineString] = []
        for part in geom.geoms:
            lines.extend(_extract_linestrings(part))
        return lines
    return []


def _extract_feature_linestrings(payload: dict[str, Any]) -> list[LineString]:
    doc_type = payload.get("type")
    lines: list[LineString] = []

    if doc_type == "FeatureCollection":
        for feat in payload.get("features", []):
            if not isinstance(feat, dict):
                continue
            geom_raw = feat.get("geometry")
            if geom_raw is None:
                continue
            if not _is_walkable_properties(feat.get("properties")):
                continue
            lines.extend(_extract_linestrings(shape(geom_raw)))
    elif doc_type == "Feature":
        geom_raw = payload.get("geometry")
        if geom_raw is not None and _is_walkable_properties(payload.get("properties")):
            lines.extend(_extract_linestrings(shape(geom_raw)))
    elif doc_type in {"LineString", "MultiLineString", "GeometryCollection"}:
        lines.extend(_extract_linestrings(shape(payload)))

    return lines


def build_pedestrian_graph(
    cfg: CityConfig,
    streets_geojson: dict[str, Any] | Path | str,
    coord_precision_decimals: int = 2,
) -> PedestrianGraph:
    """Build a metric-projected undirected pedestrian street graph from GeoJSON."""
    payload = _load_geojson_payload(streets_geojson)
    raw_lines = _extract_feature_linestrings(payload)
    if not raw_lines:
        return PedestrianGraph(
            metric_epsg=cfg.crs.metric_epsg,
            node_coords=(),
            node_points=(),
            adjacency={},
            edges=(),
            node_tree=None,
        )

    to_metric = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )
    projected_lines = [shapely_transform(to_metric.transform, ln) for ln in raw_lines]

    # unary_union on linework automatically nodes crossing intersections while
    # preserving disconnected components separated by physical barriers.
    noded_geom = unary_union(projected_lines)
    noded_lines = _extract_linestrings(noded_geom)

    node_key_to_id: dict[tuple[float, float], int] = {}
    node_coords: list[tuple[float, float]] = []
    edge_min_weight: dict[tuple[int, int], float] = {}

    def _get_node_id(x: float, y: float) -> int:
        key = (round(float(x), coord_precision_decimals), round(float(y), coord_precision_decimals))
        nid = node_key_to_id.get(key)
        if nid is None:
            nid = len(node_coords)
            node_key_to_id[key] = nid
            node_coords.append((float(x), float(y)))
        return nid

    for ln in noded_lines:
        coords = list(ln.coords)
        for idx in range(len(coords) - 1):
            x0, y0 = coords[idx][0], coords[idx][1]
            x1, y1 = coords[idx + 1][0], coords[idx + 1][1]
            u = _get_node_id(x0, y0)
            v = _get_node_id(x1, y1)
            if u == v:
                continue
            ux, uy = node_coords[u]
            vx, vy = node_coords[v]
            length_m = math.hypot(vx - ux, vy - uy)
            if length_m <= 0.0:
                continue
            ekey = (u, v) if u < v else (v, u)
            prev = edge_min_weight.get(ekey)
            if prev is None or length_m < prev:
                edge_min_weight[ekey] = length_m

    adj_lists: dict[int, list[tuple[int, float]]] = defaultdict(list)
    edges: list[tuple[int, int, float]] = []
    for (u, v), weight in sorted(edge_min_weight.items()):
        adj_lists[u].append((v, weight))
        adj_lists[v].append((u, weight))
        edges.append((u, v, weight))

    node_points = tuple(Point(x, y) for x, y in node_coords)
    node_tree = STRtree(node_points) if node_points else None
    adjacency = {nid: tuple(nbrs) for nid, nbrs in adj_lists.items()}

    return PedestrianGraph(
        metric_epsg=cfg.crs.metric_epsg,
        node_coords=tuple(node_coords),
        node_points=node_points,
        adjacency=adjacency,
        edges=tuple(edges),
        node_tree=node_tree,
    )


def _extract_stop_lon_lat(stop: dict[str, Any]) -> tuple[float, float] | None:
    lifecycle = str(stop.get("lifecycle", "operating")).strip().lower()
    if lifecycle != "operating":
        return None
    lat_val = stop.get("stop_lat", stop.get("lat"))
    lon_val = stop.get("stop_lon", stop.get("lon"))
    if lat_val is None or lon_val is None:
        return None
    return float(lon_val), float(lat_val)


def compute_network_walkshed(
    cfg: CityConfig,
    stops: Iterable[dict[str, Any]],
    streets_geojson: dict[str, Any] | Path | str,
    max_distance_m: float = 800,
    corridor_buffer_m: float = 30,
    snap_tolerance_m: float = DEFAULT_SNAP_TOLERANCE_M,
) -> dict[str, Any]:
    """Compute street-network walking shed vs straight-line Euclidean circle union.

    Parameters
    ----------
    cfg:
        Validated ``CityConfig`` supplying ``crs.display_epsg`` and
        ``crs.metric_epsg``.
    stops:
        Iterable of stop dicts with ``stop_lat``/``stop_lon`` (or ``lat``/``lon``).
        Non-operating stops (``lifecycle != "operating"``) are excluded.
    streets_geojson:
        GeoJSON dict or path containing ``LineString`` / ``MultiLineString``
        street features in ``cfg.crs.display_epsg``.
    max_distance_m:
        Maximum walking distance in metres along the street graph (default ``800``).
    corridor_buffer_m:
        Buffer width in metres applied around reachable street edges (default ``30``).
    snap_tolerance_m:
        Maximum straight-line distance in metres to snap a stop to its nearest
        street-graph node (default ``150.0``).
    """
    max_dist = float(max_distance_m)
    buf_m = float(corridor_buffer_m)
    snap_tol = float(snap_tolerance_m)
    if max_dist <= 0:
        raise ValueError(f"max_distance_m must be positive, got {max_distance_m}")
    if buf_m <= 0:
        raise ValueError(f"corridor_buffer_m must be positive, got {corridor_buffer_m}")
    if snap_tol < 0:
        raise ValueError(f"snap_tolerance_m must be non-negative, got {snap_tolerance_m}")

    graph = build_pedestrian_graph(cfg, streets_geojson)

    to_metric = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )
    to_display = Transformer.from_crs(
        cfg.crs.metric_epsg, cfg.crs.display_epsg, always_xy=True
    )

    stop_points: list[Point] = []
    for stop in stops:
        coords = _extract_stop_lon_lat(stop)
        if coords is None:
            continue
        lon, lat = coords
        xm, ym = to_metric.transform(lon, lat)
        stop_points.append(Point(xm, ym))

    euclidean_geom: BaseGeometry = (
        unary_union([pt.buffer(max_dist) for pt in stop_points])
        if stop_points
        else GeometryCollection()
    )

    # Snap stops to nearest street graph node within snap_tolerance_m
    dist: dict[int, float] = {}
    heap: list[tuple[float, int]] = []
    stops_snapped = 0
    stops_unsnapped = 0

    if graph.node_tree is not None and stop_points:
        for pt in stop_points:
            nearest_idx = int(graph.node_tree.nearest(pt))
            snap_dist = float(pt.distance(graph.node_points[nearest_idx]))
            if snap_dist <= snap_tol:
                stops_snapped += 1
                if snap_dist <= max_dist and snap_dist < dist.get(nearest_idx, math.inf):
                    dist[nearest_idx] = snap_dist
                    heapq.heappush(heap, (snap_dist, nearest_idx))
            else:
                stops_unsnapped += 1
    else:
        stops_unsnapped = len(stop_points)

    # Multi-source Dijkstra up to max_distance_m
    while heap:
        cur_d, u = heapq.heappop(heap)
        if cur_d > dist.get(u, math.inf) or cur_d > max_dist:
            continue
        for v, w in graph.adjacency.get(u, ()):
            nd = cur_d + w
            if nd <= max_dist and nd < dist.get(v, math.inf):
                dist[v] = nd
                heapq.heappush(heap, (nd, v))

    # Build reachable street-edge geometries (including partial edge traversal)
    reachable_geoms: list[BaseGeometry] = []
    reachable_edges = 0
    reachable_length_m = 0.0

    for u, v, w in graph.edges:
        du = dist.get(u)
        dv = dist.get(v)
        if du is None and dv is None:
            continue

        ux, uy = graph.node_coords[u]
        vx, vy = graph.node_coords[v]
        rem_u = (max_dist - du) if du is not None else -1.0
        rem_v = (max_dist - dv) if dv is not None else -1.0

        if rem_u >= w or rem_v >= w or (du is not None and dv is not None and (rem_u + rem_v) >= w):
            reachable_geoms.append(LineString([(ux, uy), (vx, vy)]))
            reachable_edges += 1
            reachable_length_m += w
        else:
            added = False
            if du is not None and rem_u > 0.0:
                frac = min(1.0, rem_u / w)
                px = ux + frac * (vx - ux)
                py = uy + frac * (vy - uy)
                reachable_geoms.append(LineString([(ux, uy), (px, py)]))
                reachable_length_m += w * frac
                added = True
            if dv is not None and rem_v > 0.0:
                frac = min(1.0, rem_v / w)
                px = vx + frac * (ux - vx)
                py = vy + frac * (uy - vy)
                reachable_geoms.append(LineString([(vx, vy), (px, py)]))
                reachable_length_m += w * frac
                added = True
            if added:
                reachable_edges += 1

    # Include isolated reached nodes (degree 0) so they still receive corridor buffer
    for nid, d_val in dist.items():
        if d_val <= max_dist and not graph.adjacency.get(nid):
            reachable_geoms.append(graph.node_points[nid])

    network_geom: BaseGeometry = (
        unary_union(reachable_geoms).buffer(buf_m)
        if reachable_geoms
        else GeometryCollection()
    )

    euclidean_area_m2 = float(euclidean_geom.area) if not euclidean_geom.is_empty else 0.0
    network_area_m2 = float(network_geom.area) if not network_geom.is_empty else 0.0

    if euclidean_area_m2 > 0.0:
        raw_ratio = network_area_m2 / euclidean_area_m2
        network_to_euclidean_ratio = round(raw_ratio, 6)
        barrier_penalty_pct = round(max(0.0, (1.0 - raw_ratio) * 100.0), 2)
    else:
        network_to_euclidean_ratio = 0.0
        barrier_penalty_pct = 0.0

    walkshed_geojson = (
        mapping(shapely_transform(to_display.transform, network_geom))
        if not network_geom.is_empty
        else None
    )
    euclidean_geojson = (
        mapping(shapely_transform(to_display.transform, euclidean_geom))
        if not euclidean_geom.is_empty
        else None
    )

    return {
        "city_id": cfg.city_id,
        "display_epsg": cfg.crs.display_epsg,
        "metric_epsg": cfg.crs.metric_epsg,
        "max_distance_m": int(max_dist) if max_dist.is_integer() else max_dist,
        "corridor_buffer_m": int(buf_m) if buf_m.is_integer() else buf_m,
        "snap_tolerance_m": int(snap_tol) if snap_tol.is_integer() else snap_tol,
        "stops_input": len(stop_points),
        "stops_snapped": stops_snapped,
        "stops_unsnapped": stops_unsnapped,
        "graph_nodes": graph.node_count,
        "graph_edges": graph.edge_count,
        "reachable_nodes": len(dist),
        "reachable_edges": reachable_edges,
        "reachable_street_length_m": round(reachable_length_m, 2),
        "euclidean_area_m2": round(euclidean_area_m2, 2),
        "network_area_m2": round(network_area_m2, 2),
        "network_to_euclidean_ratio": network_to_euclidean_ratio,
        "barrier_penalty_pct": barrier_penalty_pct,
        "walkshed_geojson": walkshed_geojson,
        "euclidean_geojson": euclidean_geojson,
    }
