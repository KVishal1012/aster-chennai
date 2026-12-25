/**
 * Pure multi-modal "Near Me" departure computation engine for Arugil V2.0.
 *
 * Strictly separates:
 *  - LIVE_GPS  : Observed MTC vehicle positions / GTFS-RT trip_updates
 *  - SCHEDULED : Static GTFS / official CMRL Metro headway schedules
 *
 * Never invents live GPS telemetry for Metro or Suburban/MRTS.
 */

import { haversineMeters, walkMinutesFromMeters } from "../core/store.js";
import {
  classifyMtcBusRoute,
  computeStopDirectionInfo,
  evaluateServiceHoursStatus,
} from "./commuter_helpers.js";

export function normalizeRouteKey(raw) {
  return String(raw ?? "")
    .trim()
    .toUpperCase()
    .replace(/^(MTC|CMRL|SRR|SUB)[-_:\s]+/, "")
    .replace(/\s+/g, "");
}

/**
 * Determine current IST hour (0-23) and day-of-week (0=Sun..6=Sat).
 */
export function getIstClock(nowMs = Date.now()) {
  const istMs = Number(nowMs) + 5.5 * 3600 * 1000;
  const d = new Date(istMs);
  return {
    hour: d.getUTCHours(),
    minute: d.getUTCMinutes(),
    dayOfWeek: d.getUTCDay(),
  };
}

/**
 * Official CMRL Phase 1 scheduled headway (minutes) by IST time-of-day.
 * Source: cities/chennai/cmrl_official_headways.json (scheduled, never live GPS).
 */
export function getCmrlScheduledHeadwayMin(nowMs = Date.now()) {
  const { hour, dayOfWeek } = getIstClock(nowMs);
  if (hour < 5 || hour >= 23) return null; // Outside 05:00–23:00 operating hours
  if (dayOfWeek === 0) return 10; // Sunday flat ~10 min
  if ((hour >= 8 && hour < 11) || (hour >= 17 && hour < 20)) return 6; // Weekday/Sat peak
  if (hour >= 21) return 10; // Late evening
  return 7; // Off-peak midday / early evening
}

/**
 * Index catalog stops and routes for fast lookup.
 */
export function buildCatalogIndex(catalog) {
  const stopsById = new Map();
  const routesByStopId = new Map();
  const routesByNormKey = new Map();
  const stopNameCounts = new Map();

  if (!catalog || !Array.isArray(catalog.stops)) {
    return { stopsById, routesByStopId, routesByNormKey, pairedStopNames: new Set() };
  }

  for (const s of catalog.stops) {
    stopsById.set(s.id, s);
    const key = `${s.operator || ""}::${String(s.name || "").trim().toLowerCase()}`;
    stopNameCounts.set(key, (stopNameCounts.get(key) || 0) + 1);
  }
  const pairedStopNames = new Set();
  for (const [key, count] of stopNameCounts.entries()) {
    if (count >= 2) pairedStopNames.add(key);
  }

  for (const r of catalog.routes || []) {
    const keys = new Set([
      normalizeRouteKey(r.short_name),
      normalizeRouteKey(r.id),
    ]);
    for (const k of keys) {
      if (k && !routesByNormKey.has(k)) {
        routesByNormKey.set(k, r);
      }
    }
    const stopSet = new Set(r.ordered_stops || []);
    if (r.services && typeof r.services === "object") {
      for (const sids of Object.values(r.services)) {
        for (const sid of sids || []) stopSet.add(sid);
      }
    }
    for (const sid of stopSet) {
      if (!routesByStopId.has(sid)) routesByStopId.set(sid, []);
      routesByStopId.get(sid).push(r);
    }
  }

  return { stopsById, routesByStopId, routesByNormKey, pairedStopNames };
}

function estimateScheduledHeadwayMin(route, nowMs) {
  if (!route) return null;
  if (route.operator === "CMRL_P1") {
    return getCmrlScheduledHeadwayMin(nowMs);
  }
  const trips = Number(route.scheduled_trips || 0);
  if (!Number.isFinite(trips) || trips <= 0) return null;
  // Approximate bidirectional operating span (~16 hrs/day -> 960 min, halved per direction)
  const tripsPerDir = Math.max(1, trips / 2);
  const headway = Math.round(960 / tripsPerDir);
  return Math.max(4, Math.min(90, headway));
}

function busMatchesRoute(bus, route) {
  if (!bus || !bus.hasRoute || !route) return false;
  const bKey = normalizeRouteKey(bus.routeId);
  if (!bKey) return false;
  return (
    bKey === normalizeRouteKey(route.short_name) ||
    bKey === normalizeRouteKey(route.id)
  );
}

/**
 * Compute nearby multi-modal stops and their Live GPS / Scheduled departures.
 */
export function computeNearbyDepartures({
  lat,
  lon,
  radiusM = 800,
  modeFilter = "",
  nightOnly = false,
  catalog = null,
  catalogIndex = null,
  liveBuses = [],
  nowMs = Date.now(),
  maxStops = 16,
  maxDeparturesPerStop = 6,
}) {
  if (!catalog || !Array.isArray(catalog.stops)) {
    return { stops: [], totalNearbyStops: 0, liveTrackedCount: 0 };
  }
  const idx = catalogIndex || buildCatalogIndex(catalog);
  const nearby = [];

  for (const stop of catalog.stops) {
    if (modeFilter && stop.operator !== modeFilter) continue;
    const distM = haversineMeters(lat, lon, stop.lat, stop.lon);
    if (distM <= radiusM) {
      nearby.push({ stop, distanceM: distM });
    }
  }

  nearby.sort((a, b) => a.distanceM - b.distanceM);
  const totalNearbyStops = nearby.length;
  const selected = nearby.slice(0, maxStops);

  // Pre-group live MTC buses by normalized route key
  const liveByRouteKey = new Map();
  let liveTrackedCount = 0;
  for (const bus of liveBuses || []) {
    if (!bus || !bus.hasRoute) continue;
    liveTrackedCount += 1;
    const k = normalizeRouteKey(bus.routeId);
    if (!k) continue;
    if (!liveByRouteKey.has(k)) liveByRouteKey.set(k, []);
    liveByRouteKey.get(k).push(bus);
  }

  const results = selected.map(({ stop, distanceM }) => {
    const routes = idx.routesByStopId.get(stop.id) || [];
    const departures = [];
    const liveRouteIds = new Set();

    // 1. Live GPS MTC departures (exact trip_update stop ETA or spatial proximity)
    if (stop.operator === "MTC") {
      for (const route of routes) {
        const rk = normalizeRouteKey(route.short_name) || normalizeRouteKey(route.id);
        const candidates = liveByRouteKey.get(rk) || [];
        let bestBus = null;

        for (const bus of candidates) {
          // Check direct stop-level GTFS-RT ETA if present
          const stopEta = bus.stopEtas && bus.stopEtas[stop.id];
          if (stopEta && Number.isFinite(stopEta.etaTs)) {
            const etaMin = Math.max(0, Math.round((stopEta.etaTs * 1000 - nowMs) / 60000));
            if (etaMin <= 60) {
              const cand = {
                etaMin,
                etaSource: "trip_update",
                delayMin: stopEta.delayMin ?? bus.delayMin ?? null,
                bus,
                busDistM: haversineMeters(bus.lat, bus.lon, stop.lat, stop.lon),
              };
              if (
                !bestBus ||
                bestBus.etaSource !== "trip_update" ||
                cand.etaMin < bestBus.etaMin
              ) {
                bestBus = cand;
              }
              continue;
            }
          }

          // Fallback: spatial distance along corridor (within 4 km)
          if (bestBus && bestBus.etaSource === "trip_update") continue;
          const busDistM = haversineMeters(bus.lat, bus.lon, stop.lat, stop.lon);
          if (busDistM <= 4000) {
            const speedKmph = Number.isFinite(bus.speedKmph) && bus.speedKmph >= 6 ? bus.speedKmph : 16;
            const etaMin = Math.max(1, Math.round((busDistM / 1000 / speedKmph) * 60));
            const cand = {
              etaMin,
              etaSource: "gps_proximity",
              delayMin: bus.delayMin ?? null,
              bus,
              busDistM,
            };
            if (!bestBus || cand.etaMin < bestBus.etaMin) bestBus = cand;
          }
        }

        if (bestBus) {
          liveRouteIds.add(route.id);
          departures.push({
            provenance: "LIVE_GPS",
            routeId: route.id,
            routeShortName: route.short_name || route.id,
            routeName: route.name || "",
            corridor: route.corridor || null,
            operator: route.operator,
            vehId: bestBus.bus.vehId,
            etaMin: bestBus.etaMin,
            delayMin: bestBus.delayMin,
            busDistM: Math.round(bestBus.busDistM),
            etaSource: bestBus.etaSource,
            busClass: classifyMtcBusRoute(route),
            serviceStatus: evaluateServiceHoursStatus(route, nowMs, "now"),
          });
        }
      }
    }

    // 2. Scheduled departures (CMRL Metro, Suburban/MRTS, and MTC routes without live GPS)
    const seenCorridors = new Set();
    const sortedRoutes = [...routes].sort(
      (a, b) => Number(b.scheduled_trips || 0) - Number(a.scheduled_trips || 0)
    );
    for (const route of sortedRoutes) {
      if (liveRouteIds.has(route.id)) continue;
      // Deduplicate Metro/Rail corridor directions if same corridor already listed
      if (route.operator === "CMRL_P1" && route.corridor) {
        if (seenCorridors.has(route.corridor)) continue;
        seenCorridors.add(route.corridor);
      }
      const headwayMin = estimateScheduledHeadwayMin(route, nowMs);
      const serviceStatus = evaluateServiceHoursStatus(route, nowMs, "now");
      if (nightOnly && !serviceStatus.isNightRoute) continue;
      departures.push({
        provenance: "SCHEDULED",
        routeId: route.id,
        routeShortName: route.short_name || route.corridor || route.id,
        routeName: route.name || "",
        corridor: route.corridor || null,
        operator: route.operator,
        headwayMin,
        freqPerHr: headwayMin ? Math.max(1, Math.round(60 / headwayMin)) : null,
        busClass: classifyMtcBusRoute(route),
        serviceStatus,
      });
    }

    departures.sort((a, b) => {
      if (a.provenance !== b.provenance) {
        return a.provenance === "LIVE_GPS" ? -1 : 1;
      }
      if (a.provenance === "LIVE_GPS") {
        return (a.etaMin ?? 999) - (b.etaMin ?? 999);
      }
      return (a.headwayMin ?? 999) - (b.headwayMin ?? 999);
    });

    const directionInfo = computeStopDirectionInfo({
      stop,
      routes,
      stopsById: idx.stopsById,
      pairedStopNames: idx.pairedStopNames,
    });

    return {
      stop,
      distanceM: Math.round(distanceM),
      walkMin: walkMinutesFromMeters(distanceM),
      routeCount: routes.length,
      liveCount: departures.filter((d) => d.provenance === "LIVE_GPS").length,
      directionInfo,
      departures: departures.slice(0, maxDeparturesPerStop),
    };
  });

  const filteredResults = nightOnly ? results.filter((r) => r.departures.length > 0) : results;

  return {
    stops: filteredResults,
    totalNearbyStops,
    liveTrackedCount,
  };
}

export { busMatchesRoute };
