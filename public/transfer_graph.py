"""City-agnostic compact stop-to-stop transfer graph builder for Arugil V2.1.

Precomputes walking transfers (<= max_transfer_m, default 400 m) between qualified
GTFS stops using O(N) spatial grid bucketing, prioritizing cross-modal interchanges
(e.g. Bus <-> Metro <-> Suburban/MRTS) so client-side A-to-B routing stays fast (<50 ms)
and 100% offline-capable across Chennai and future Tamil Nadu cities.
"""

from __future__ import annotations

from collections import defaultdict
import math
from typing import Any

EARTH_RADIUS_M = 6371000.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres between two WGS84 points."""
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def build_transfer_graph(
    stops: list[dict[str, Any]],
    *,
    max_transfer_m: int = 400,
    max_neighbors_per_stop: int = 8,
    city_id: str = "",
) -> dict[str, Any]:
    """Build a compact indexed transfer graph aligned with transit_catalog stop order.

    Each entry in ``adj[stop_idx]`` is a list of ``[neighbor_idx, dist_m]`` pairs,
    prioritizing cross-modal transfers (different ``operator``) before same-mode
    transfers, ordered by walking distance ascending.
    """
    n = len(stops)
    if n == 0:
        return {
            "schema_version": "arugil-transfer-graph/v1",
            "city_id": city_id,
            "max_transfer_m": max_transfer_m,
            "stops_count": 0,
            "edges_count": 0,
            "cross_modal_edges_count": 0,
            "adj": {},
        }

    # Cell size slightly larger than max_transfer_m (~111,320 m per degree latitude)
    cell_deg = max(0.002, (max_transfer_m * 1.15) / 111320.0)
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)

    coords: list[tuple[float, float, str]] = []
    for idx, s in enumerate(stops):
        lat = float(s["lat"])
        lon = float(s["lon"])
        op = str(s.get("operator") or "")
        coords.append((lat, lon, op))
        gx = int(math.floor(lon / cell_deg))
        gy = int(math.floor(lat / cell_deg))
        grid[(gx, gy)].append(idx)

    adj: dict[str, list[list[int]]] = {}
    total_edges = 0
    cross_modal_edges = 0

    for idx, (lat, lon, op) in enumerate(coords):
        gx = int(math.floor(lon / cell_deg))
        gy = int(math.floor(lat / cell_deg))
        cross_candidates: list[tuple[int, int]] = []
        same_candidates: list[tuple[int, int]] = []

        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for nb in grid.get((gx + dx, gy + dy), ()):
                    if nb == idx:
                        continue
                    nb_lat, nb_lon, nb_op = coords[nb]
                    d = haversine_m(lat, lon, nb_lat, nb_lon)
                    if d <= max_transfer_m:
                        dm = max(1, int(round(d)))
                        if nb_op != op:
                            cross_candidates.append((dm, nb))
                        else:
                            same_candidates.append((dm, nb))

        cross_candidates.sort()
        same_candidates.sort()

        selected: list[tuple[int, int, bool]] = []
        for dm, nb in cross_candidates[:max_neighbors_per_stop]:
            selected.append((dm, nb, True))
        remaining = max_neighbors_per_stop - len(selected)
        if remaining > 0:
            for dm, nb in same_candidates[:remaining]:
                selected.append((dm, nb, False))

        if selected:
            selected.sort(key=lambda item: (item[0], item[1]))
            adj[str(idx)] = [[nb, dm] for dm, nb, _ in selected]
            total_edges += len(selected)
            cross_modal_edges += sum(1 for _, _, is_cross in selected if is_cross)

    return {
        "schema_version": "arugil-transfer-graph/v1",
        "city_id": city_id,
        "max_transfer_m": max_transfer_m,
        "stops_count": n,
        "edges_count": total_edges,
        "cross_modal_edges_count": cross_modal_edges,
        "adj": adj,
    }
