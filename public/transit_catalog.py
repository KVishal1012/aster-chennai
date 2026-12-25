"""Compact public line/stop lookup from qualified GTFS only; no Lab imports."""
from __future__ import annotations

from collections import defaultdict
import csv
import json
from pathlib import Path
import re
from typing import Any


def corridor_name(route: dict[str, Any]) -> str | None:
    """Group identifiable suburban and Metro corridor routes; unknown routes stay ungrouped."""
    rid = str(route.get('route_id', ''))
    op = str(route.get('operator_id', ''))
    if rid.startswith('CMRL-') or op == 'CMRL_P1':
        hay = f"{route.get('route_short_name', '')} {route.get('route_long_name', '')}".upper()
        if 'WIMCO' in hay or 'SWN' in hay or 'BLUE' in hay:
            return 'Blue Line (C1)'
        if 'ST.THOMAS' in hay or 'SMM' in hay or 'GREEN' in hay:
            return 'Green Line (C2)'
        if 'CENTRAL' in hay and 'AIRPORT' in hay:
            return 'Inter-Corridor (Blue/Green)'
        return None
    if not rid.startswith('SRR-'):
        return None
    codes = set(re.findall(r'[A-Z]+', route.get('route_long_name', '').upper()))
    for name, endpoints in (
        ('MRTS Line', {'VLCY'}),
        ('South West Line', {'TMLP', 'CJ'}),
        ('South Line', {'TBM', 'CGL', 'GI'}),
        ('North Line', {'GPD', 'SPE', 'PON', 'ENR'}),
        ('West Line', {'AJJ', 'AVD', 'TRL', 'TRT', 'PTMS'}),
    ):
        if codes & endpoints:
            if codes == {'AJJ', 'CGL'}:
                return 'South West Line'
            return name
    return None


def build_transit_catalog(qualified_dir: Path) -> dict[str, Any]:
    """Export allowlisted fields and route/stop associations in O(departures).

    The caller must first verify public source qualification. Associations are
    intentionally not described as ordered stops or route geometry: the qualified
    departure CSV does not preserve GTFS stop_sequence.
    """
    routes_path = qualified_dir / 'gtfs_routes.json'
    routes = json.loads(routes_path.read_text(encoding='utf-8'))
    stops = json.loads((qualified_dir / 'gtfs_stops.json').read_text(encoding='utf-8'))
    calendars = json.loads((qualified_dir / 'gtfs_calendar.json').read_text(encoding='utf-8'))
    known_stops = {s['stop_id'] for s in stops}
    known_routes = {r['route_id'] for r in routes if r.get('lifecycle') == 'operating'}
    associations: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    trips: dict[str, set[str]] = defaultdict(set)
    trip_stops: dict[str, dict[str, list[tuple[float, int, str]]]] = defaultdict(lambda: defaultdict(list))
    min_dep_sec: dict[str, float] = {}
    max_dep_sec: dict[str, float] = {}
    with (qualified_dir / 'gtfs_stop_departures.csv').open(encoding='utf-8', newline='') as handle:
        for row_idx, row in enumerate(csv.DictReader(handle)):
            if row['lifecycle'] != 'operating' or row['route_id'] not in known_routes or row['stop_id'] not in known_stops:
                continue
            rid = row['route_id']
            sid = row['stop_id']
            tid = row['trip_id']
            associations[rid][row['service_id']].add(sid)
            trips[rid].add(tid)
            dep_raw = row.get('departure_seconds', '')
            try:
                dep_sec = float(dep_raw) if dep_raw != '' and dep_raw is not None else -1.0
            except (TypeError, ValueError):
                dep_sec = -1.0
            if dep_sec >= 0:
                if rid not in min_dep_sec or dep_sec < min_dep_sec[rid]:
                    min_dep_sec[rid] = dep_sec
                if rid not in max_dep_sec or dep_sec > max_dep_sec[rid]:
                    max_dep_sec[rid] = dep_sec
            trip_stops[rid][tid].append((dep_sec if dep_sec >= 0 else 0.0, row_idx, sid))
    cmrl_official_hours: tuple[int, int] | None = None
    cmrl_dep_path = qualified_dir / 'cmrl_official_departures.csv'
    if cmrl_dep_path.is_file():
        c_min: float | None = None
        c_max: float | None = None
        with cmrl_dep_path.open(encoding='utf-8', newline='') as handle:
            for row in csv.DictReader(handle):
                try:
                    ds = float(row.get('departure_seconds', ''))
                except (TypeError, ValueError):
                    continue
                if ds < 0:
                    continue
                c_min = ds if c_min is None or ds < c_min else c_min
                c_max = ds if c_max is None or ds > c_max else c_max
        if c_min is not None and c_max is not None:
            cmrl_official_hours = (min(300, int(c_min // 60)), max(1380, int(c_max // 60)))
    exported_routes = []
    for route in routes:
        rid = route['route_id']
        if rid not in associations:
            continue
        best_ordered: list[str] = []
        best_trip_map = trip_stops.get(rid, {})
        if best_trip_map:
            best_tid = max(
                best_trip_map.keys(),
                key=lambda tid: (len({item[2] for item in best_trip_map[tid]}), len(best_trip_map[tid]), tid),
            )
            seq = sorted(best_trip_map[best_tid], key=lambda x: (x[0], x[1]))
            for _, _, stop_id in seq:
                if not best_ordered or best_ordered[-1] != stop_id:
                    best_ordered.append(stop_id)
        service_hours: list[int] | None = None
        if rid in min_dep_sec and rid in max_dep_sec:
            first_m = int(min_dep_sec[rid] // 60)
            last_m = int(max_dep_sec[rid] // 60)
            if route.get('operator_id') == 'CMRL_P1':
                c_first, c_last = cmrl_official_hours or (300, 1380)
                first_m = min(first_m, c_first)
                last_m = max(last_m, c_last)
            service_hours = [first_m, last_m]
        elif route.get('operator_id') == 'CMRL_P1':
            c_first, c_last = cmrl_official_hours or (300, 1380)
            service_hours = [c_first, c_last]
        route_entry: dict[str, Any] = {
            'id': rid, 'short_name': route.get('route_short_name', ''),
            'name': route.get('route_long_name', ''), 'operator': route['operator_id'],
            'corridor': corridor_name(route),
            'services': {sid: sorted(ids) for sid, ids in sorted(associations[rid].items())},
            'ordered_stops': best_ordered,
            'scheduled_trips': len(trips[rid]),
        }
        if service_hours is not None:
            route_entry['service_hours'] = service_hours
        exported_routes.append(route_entry)
    used = {sid for groups in associations.values() for ids in groups.values() for sid in ids}
    return {
        'schema_version': 'aster-public-transit/v1',
        'source_key': 'chennai_unified_gtfs',
        'disclosure': 'Static qualified GTFS lookup. Stops are an unordered service association, not a route alignment. Calendar status reflects source qualification; this is not live service.',
        'routes': exported_routes,
        'stops': [{'id': s['stop_id'], 'name': s['stop_name'], 'lat': s['stop_lat'], 'lon': s['stop_lon'], 'operator': s['operator_id']} for s in stops if s['stop_id'] in used],
        'calendars': [{key: c.get(key) for key in ('service_id','start_date','end_date','monday','tuesday','wednesday','thursday','friday','saturday','sunday','is_expired_against_utc_today')} for c in calendars],
    }


def compact_transit_catalog(catalog: dict[str, Any]) -> dict[str, Any]:
    """Pack a v1 transit catalog into compact indexed v2 format."""
    if catalog.get('schema_version') == 'aster-public-transit/v2':
        return catalog

    stops_in = catalog.get('stops') or []
    stop_idx_by_id: dict[str, int] = {}
    window_profiles: list[dict[str, Any]] = []
    wp_index_by_key: dict[str, int] = {}
    packed_stops: list[list[Any]] = []

    for idx, stop in enumerate(stops_in):
        sid = str(stop['id'])
        stop_idx_by_id[sid] = idx
        win_obj = stop.get('windows') or {}
        wp_key = json.dumps(win_obj, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
        wp_idx = wp_index_by_key.get(wp_key)
        if wp_idx is None:
            wp_idx = len(window_profiles)
            wp_index_by_key[wp_key] = wp_idx
            window_profiles.append(win_obj)
        packed_stops.append([
            sid,
            stop.get('name', ''),
            round(float(stop['lat']), 5),
            round(float(stop['lon']), 5),
            stop.get('operator', ''),
            wp_idx,
        ])

    packed_routes: list[dict[str, Any]] = []
    for route in catalog.get('routes') or []:
        ord_ids = [str(s) for s in (route.get('ordered_stops') or []) if str(s) in stop_idx_by_id]
        ord_indices = [stop_idx_by_id[s] for s in ord_ids]
        ord_set = set(ord_indices)
        svc_packed: dict[str, list[int] | None] = {}
        for svc_id, sids in (route.get('services') or {}).items():
            svc_indices = [stop_idx_by_id[str(s)] for s in (sids or []) if str(s) in stop_idx_by_id]
            if ord_indices and set(svc_indices) == ord_set:
                svc_packed[str(svc_id)] = None
            else:
                svc_packed[str(svc_id)] = svc_indices
        packed_route: dict[str, Any] = {
            'id': route['id'],
            'short_name': route.get('short_name', ''),
            'name': route.get('name', ''),
            'operator': route.get('operator', ''),
            'corridor': route.get('corridor'),
            'scheduled_trips': route.get('scheduled_trips', 0),
            'o': ord_indices,
            's': svc_packed,
        }
        sh = route.get('service_hours')
        if isinstance(sh, (list, tuple)) and len(sh) == 2:
            packed_route['h'] = [int(sh[0]), int(sh[1])]
        packed_routes.append(packed_route)

    return {
        'schema_version': 'aster-public-transit/v2',
        'source_key': catalog.get('source_key', 'chennai_unified_gtfs'),
        'disclosure': catalog.get('disclosure', ''),
        'window_profiles': window_profiles,
        'stops': packed_stops,
        'routes': packed_routes,
        'calendars': catalog.get('calendars') or [],
    }


def expand_transit_catalog(compact: dict[str, Any]) -> dict[str, Any]:
    """Expand a v2 compact transit catalog back to v1 shape."""
    if compact.get('schema_version') != 'aster-public-transit/v2':
        return compact

    profiles = compact.get('window_profiles') or []
    stops_out: list[dict[str, Any]] = []
    stop_ids_by_idx: list[str] = []
    for row in compact.get('stops') or []:
        sid = str(row[0])
        stop_ids_by_idx.append(sid)
        wp_idx = int(row[5]) if len(row) > 5 and row[5] is not None else -1
        win = profiles[wp_idx] if 0 <= wp_idx < len(profiles) else {}
        stop_obj: dict[str, Any] = {
            'id': sid,
            'name': row[1],
            'lat': row[2],
            'lon': row[3],
            'operator': row[4],
        }
        if win:
            stop_obj['windows'] = win
        stops_out.append(stop_obj)

    routes_out: list[dict[str, Any]] = []
    for r in compact.get('routes') or []:
        ord_ids = [stop_ids_by_idx[i] for i in (r.get('o') or []) if 0 <= i < len(stop_ids_by_idx)]
        ord_unique = sorted(set(ord_ids))
        services_out: dict[str, list[str]] = {}
        for svc_id, idxs in (r.get('s') or {}).items():
            if idxs is None:
                services_out[svc_id] = list(ord_unique)
            else:
                services_out[svc_id] = [stop_ids_by_idx[i] for i in idxs if 0 <= i < len(stop_ids_by_idx)]
        route_out: dict[str, Any] = {
            'id': r['id'],
            'short_name': r.get('short_name', ''),
            'name': r.get('name', ''),
            'operator': r.get('operator', ''),
            'corridor': r.get('corridor'),
            'services': services_out,
            'ordered_stops': ord_ids,
            'scheduled_trips': r.get('scheduled_trips', 0),
        }
        h = r.get('h')
        if isinstance(h, (list, tuple)) and len(h) == 2:
            route_out['service_hours'] = [int(h[0]), int(h[1])]
        routes_out.append(route_out)

    return {
        'schema_version': 'aster-public-transit/v1',
        'source_key': compact.get('source_key', 'chennai_unified_gtfs'),
        'disclosure': compact.get('disclosure', ''),
        'routes': routes_out,
        'stops': stops_out,
        'calendars': compact.get('calendars') or [],
    }
