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
                dep_sec = float(dep_raw) if dep_raw != '' and dep_raw is not None else 0.0
            except (TypeError, ValueError):
                dep_sec = 0.0
            trip_stops[rid][tid].append((dep_sec, row_idx, sid))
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
        exported_routes.append({
            'id': rid, 'short_name': route.get('route_short_name', ''),
            'name': route.get('route_long_name', ''), 'operator': route['operator_id'],
            'corridor': corridor_name(route),
            'services': {sid: sorted(ids) for sid, ids in sorted(associations[rid].items())},
            'ordered_stops': best_ordered,
            'scheduled_trips': len(trips[rid]),
        })
    used = {sid for groups in associations.values() for ids in groups.values() for sid in ids}
    return {
        'schema_version': 'aster-public-transit/v1',
        'source_key': 'chennai_unified_gtfs',
        'disclosure': 'Static qualified GTFS lookup. Stops are an unordered service association, not a route alignment. Calendar status reflects source qualification; this is not live service.',
        'routes': exported_routes,
        'stops': [{'id': s['stop_id'], 'name': s['stop_name'], 'lat': s['stop_lat'], 'lon': s['stop_lon'], 'operator': s['operator_id']} for s in stops if s['stop_id'] in used],
        'calendars': [{key: c.get(key) for key in ('service_id','start_date','end_date','monday','tuesday','wednesday','thursday','friday','saturday','sunday','is_expired_against_utc_today')} for c in calendars],
    }
