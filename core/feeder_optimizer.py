"""City-agnostic OR-Tools feeder station selection & mini-bus loop optimizer.

Uses Google OR-Tools:
  1. ``CP-SAT`` Maximal Covering Location Problem (MCLP) to pick the top ``max_hubs``
     isolated/weak rapid-transit stations maximizing covered demand.
  2. ``pywrapcp`` Vehicle Routing Problem (VRP) to design realistic circular
     mini-bus feeder loops anchored at each selected station in ``cfg.crs.metric_epsg``.

All outputs are strictly tagged ``scenario="proposed_feeder_optimization"`` and
must never be merged into operating GTFS metrics.
"""

from __future__ import annotations

import math
from typing import Any

from ortools.constraint_solver import pywrapcp, routing_enums_pb2
from ortools.sat.python import cp_model
from pyproj import Transformer

from core.contracts import CityConfig

SCENARIO_TAG = "proposed_feeder_optimization"


def _dist_m(a: tuple[float, float], b: tuple[float, float]) -> int:
    return int(round(math.hypot(a[0] - b[0], a[1] - b[1])))


def select_priority_hubs_cpsat(
    candidate_stations: list[dict[str, Any]],
    demand_nodes: list[dict[str, Any]],
    max_hubs: int = 10,
    catchment_radius_m: float = 2000.0,
) -> list[dict[str, Any]]:
    """Select up to ``max_hubs`` isolated/weak stations maximizing covered demand via CP-SAT."""
    if not candidate_stations or not demand_nodes or max_hubs <= 0:
        return []

    model = cp_model.CpModel()
    n_st = len(candidate_stations)
    n_dem = len(demand_nodes)
    k = min(max_hubs, n_st)

    x = [model.NewBoolVar(f"hub_{i}") for i in range(n_st)]
    y = [model.NewBoolVar(f"cov_{j}") for j in range(n_dem)]

    model.Add(sum(x) <= k)

    r2 = catchment_radius_m * catchment_radius_m
    cover_map: list[list[int]] = []
    for j, d in enumerate(demand_nodes):
        dx, dy = float(d["x_metric"]), float(d["y_metric"])
        covering = [
            i
            for i, s in enumerate(candidate_stations)
            if (float(s["x_metric"]) - dx) ** 2 + (float(s["y_metric"]) - dy) ** 2 <= r2
        ]
        cover_map.append(covering)
        if covering:
            model.Add(y[j] <= sum(x[i] for i in covering))
        else:
            model.Add(y[j] == 0)

    weights = [max(1, int(round(float(d["demand"])))) for d in demand_nodes]
    model.Maximize(sum(weights[j] * y[j] for j in range(n_dem)))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 5.0
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return []

    selected: list[dict[str, Any]] = []
    for i, s in enumerate(candidate_stations):
        if solver.Value(x[i]) == 1:
            selected.append(s)
    return selected


def optimize_feeder_loop_vrp(
    hub: dict[str, Any],
    nearby_demand_nodes: list[dict[str, Any]],
    max_loop_length_m: int = 7000,
    max_stops: int = 8,
    avg_bus_speed_kmh: float = 18.0,
) -> dict[str, Any] | None:
    """Solve a single-depot circular feeder loop anchored at ``hub`` using OR-Tools VRP."""
    if not nearby_demand_nodes:
        return None

    # Keep highest-demand nodes within max_stops
    ranked = sorted(nearby_demand_nodes, key=lambda d: -float(d["demand"]))[:max_stops]
    nodes = [
        {
            "id": hub["stop_id"],
            "label": hub.get("stop_name", hub["stop_id"]),
            "x_metric": float(hub["x_metric"]),
            "y_metric": float(hub["y_metric"]),
            "lon": float(hub["lon"]),
            "lat": float(hub["lat"]),
            "demand": 0.0,
        }
    ] + ranked

    coords = [(n["x_metric"], n["y_metric"]) for n in nodes]
    n_total = len(nodes)
    dist_matrix = [[_dist_m(coords[i], coords[j]) for j in range(n_total)] for i in range(n_total)]

    # Apply street-circuity factor (~1.28) so straight-line edges reflect road distance
    circuity = 1.28
    road_matrix = [[int(round(d * circuity)) for d in row] for row in dist_matrix]

    manager = pywrapcp.RoutingIndexManager(n_total, 1, 0)
    routing = pywrapcp.RoutingModel(manager)

    def dist_cb(from_idx: int, to_idx: int) -> int:
        return road_matrix[manager.IndexToNode(from_idx)][manager.IndexToNode(to_idx)]

    cb_idx = routing.RegisterTransitCallback(dist_cb)
    routing.SetArcCostEvaluatorOfAllVehicles(cb_idx)
    routing.AddDimension(cb_idx, 0, int(max_loop_length_m), True, "Distance")

    # Allow dropping distant nodes with penalty proportional to demand
    for node_i in range(1, n_total):
        penalty = max(1000, int(round(float(nodes[node_i]["demand"]) * 10)))
        routing.AddDisjunction([manager.NodeToIndex(node_i)], penalty)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.time_limit.seconds = 2

    solution = routing.SolveWithParameters(params)
    if solution is None:
        return None

    route_indices: list[int] = []
    idx = routing.Start(0)
    total_road_m = 0
    while not routing.IsEnd(idx):
        node_idx = manager.IndexToNode(idx)
        route_indices.append(node_idx)
        nxt = solution.Value(routing.NextVar(idx))
        total_road_m += routing.GetArcCostForVehicle(idx, nxt, 0)
        idx = nxt
    route_indices.append(0)

    if len(route_indices) <= 2:
        return None

    visited_demand = sum(float(nodes[i]["demand"]) for i in set(route_indices) if i != 0)
    loop_coords_wgs84 = [[nodes[i]["lon"], nodes[i]["lat"]] for i in route_indices]
    est_cycle_min = round((total_road_m / 1000.0) / max(avg_bus_speed_kmh, 5.0) * 60.0 + (len(route_indices) - 2) * 0.6, 1)

    return {
        "scenario": SCENARIO_TAG,
        "hub_stop_id": hub["stop_id"],
        "hub_stop_name": hub.get("stop_name", hub["stop_id"]),
        "hub_operator_id": hub.get("operator_id", ""),
        "feeder_grade_before": hub.get("feeder_grade", "isolated"),
        "stops_visited": len(route_indices) - 2,
        "estimated_road_length_km": round(total_road_m / 1000.0, 2),
        "estimated_cycle_minutes": est_cycle_min,
        "demand_served_modelled": round(visited_demand, 1),
        "geometry": {
            "type": "LineString",
            "coordinates": loop_coords_wgs84,
        },
    }


def optimize_feeder_network(
    cfg: CityConfig,
    candidate_stations: list[dict[str, Any]],
    demand_nodes: list[dict[str, Any]],
    max_hubs: int = 10,
    catchment_radius_m: float = 2000.0,
    max_loop_length_m: int = 7000,
) -> dict[str, Any]:
    """Run CP-SAT hub selection + VRP feeder loop optimization in ``cfg.crs.metric_epsg``."""
    to_metric = Transformer.from_crs(cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True)

    st_proj = []
    for s in candidate_stations:
        xm, ym = (
            (float(s["x_metric"]), float(s["y_metric"]))
            if "x_metric" in s and "y_metric" in s
            else to_metric.transform(float(s["lon"]), float(s["lat"]))
        )
        st_proj.append({**s, "x_metric": xm, "y_metric": ym})

    dem_proj = []
    for d in demand_nodes:
        xm, ym = (
            (float(d["x_metric"]), float(d["y_metric"]))
            if "x_metric" in d and "y_metric" in d
            else to_metric.transform(float(d["lon"]), float(d["lat"]))
        )
        dem_proj.append({**d, "x_metric": xm, "y_metric": ym})

    selected_hubs = select_priority_hubs_cpsat(
        st_proj, dem_proj, max_hubs=max_hubs, catchment_radius_m=catchment_radius_m
    )

    loops: list[dict[str, Any]] = []
    r2 = catchment_radius_m * catchment_radius_m
    for hub in selected_hubs:
        hx, hy = hub["x_metric"], hub["y_metric"]
        nearby = [
            d
            for d in dem_proj
            if 250.0 ** 2 <= (d["x_metric"] - hx) ** 2 + (d["y_metric"] - hy) ** 2 <= r2
        ]
        loop = optimize_feeder_loop_vrp(hub, nearby, max_loop_length_m=max_loop_length_m)
        if loop is not None:
            loops.append(loop)

    loops.sort(key=lambda l: -l["demand_served_modelled"])
    return {
        "scenario": SCENARIO_TAG,
        "city_id": cfg.city_id,
        "metric_epsg": cfg.crs.metric_epsg,
        "disclosure": (
            "PROPOSED FEEDER OPTIMIZATION (OR-Tools CP-SAT + VRP): Illustrative mini-bus "
            "feeder loops anchored at isolated/weak rail stations; not operating MTC routes."
        ),
        "hubs_evaluated": len(st_proj),
        "loops_generated": len(loops),
        "total_demand_served_modelled": round(sum(l["demand_served_modelled"] for l in loops), 1),
        "loops": loops,
    }
