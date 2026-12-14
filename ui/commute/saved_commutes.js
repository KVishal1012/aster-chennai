/**
 * Saved Stops & "My Commute" persistence + corridor alert matching for Arugil V2.0.
 * Zero login required — persisted locally in browser localStorage.
 */

import { haversineMeters } from "../core/store.js";

export const SAVED_STORAGE_KEY = "arugil_saved_commutes_v2";

function getStorage(customStorage) {
  if (customStorage) return customStorage;
  try {
    if (typeof window !== "undefined" && window.localStorage) {
      return window.localStorage;
    }
  } catch (_) {}
  return null;
}

export function loadSavedCommutes(customStorage = null) {
  const store = getStorage(customStorage);
  if (!store) return { stops: [], routes: [], trips: [] };
  try {
    const raw = store.getItem(SAVED_STORAGE_KEY);
    if (!raw) return { stops: [], routes: [], trips: [] };
    const parsed = JSON.parse(raw);
    return {
      stops: Array.isArray(parsed?.stops) ? parsed.stops : [],
      routes: Array.isArray(parsed?.routes) ? parsed.routes : [],
      trips: Array.isArray(parsed?.trips) ? parsed.trips : [],
    };
  } catch (_) {
    return { stops: [], routes: [], trips: [] };
  }
}

export function persistSavedCommutes(data, customStorage = null) {
  const store = getStorage(customStorage);
  const safe = {
    stops: Array.isArray(data?.stops) ? data.stops.slice(0, 20) : [],
    routes: Array.isArray(data?.routes) ? data.routes.slice(0, 20) : [],
    trips: Array.isArray(data?.trips) ? data.trips.slice(0, 20) : [],
  };
  if (store) {
    try {
      store.setItem(SAVED_STORAGE_KEY, JSON.stringify(safe));
    } catch (_) {}
  }
  return safe;
}

export function toggleSavedStop(stop, tag = "pinned", customStorage = null) {
  const current = loadSavedCommutes(customStorage);
  const exists = current.stops.some((s) => s.stopId === stop.id);
  const nextStops = exists
    ? current.stops.filter((s) => s.stopId !== stop.id)
    : [
        {
          stopId: stop.id,
          name: stop.name,
          lat: Number(stop.lat),
          lon: Number(stop.lon),
          operator: stop.operator || "MTC",
          tag: ["home", "work", "pinned"].includes(tag) ? tag : "pinned",
        },
        ...current.stops,
      ];
  return persistSavedCommutes({ ...current, stops: nextStops }, customStorage);
}

export function setSavedStopTag(stopId, tag, customStorage = null) {
  const validTag = ["home", "work", "pinned"].includes(tag) ? tag : "pinned";
  const current = loadSavedCommutes(customStorage);
  const nextStops = current.stops.map((s) => {
    if (s.stopId === stopId) return { ...s, tag: validTag };
    // Keep Home and Work unique for clean 1-tap commute cards
    if ((validTag === "home" || validTag === "work") && s.tag === validTag) {
      return { ...s, tag: "pinned" };
    }
    return s;
  });
  return persistSavedCommutes({ ...current, stops: nextStops }, customStorage);
}

export function toggleSavedRoute(route, customStorage = null) {
  const current = loadSavedCommutes(customStorage);
  const exists = current.routes.some((r) => r.routeId === route.id);
  const nextRoutes = exists
    ? current.routes.filter((r) => r.routeId !== route.id)
    : [
        {
          routeId: route.id,
          shortName: route.short_name || route.id,
          name: route.name || route.corridor || "",
          operator: route.operator || "MTC",
        },
        ...current.routes,
      ];
  return persistSavedCommutes({ ...current, routes: nextRoutes }, customStorage);
}

export function isStopSaved(saved, stopId) {
  return Boolean(saved?.stops?.some((s) => s.stopId === stopId));
}

export function isRouteSaved(saved, routeId) {
  return Boolean(saved?.routes?.some((r) => r.routeId === routeId));
}

export function buildTripId(from, to) {
  if (!from || !to) return "";
  const fLat = Number(from.lat ?? from.fromLat);
  const fLon = Number(from.lon ?? from.fromLon);
  const tLat = Number(to.lat ?? to.toLat);
  const tLon = Number(to.lon ?? to.toLon);
  if ([fLat, fLon, tLat, tLon].every(Number.isFinite)) {
    return `${fLat.toFixed(4)},${fLon.toFixed(4)}->${tLat.toFixed(4)},${tLon.toFixed(4)}`;
  }
  const fName = String(from.label || from.fromLabel || "").trim().toLowerCase();
  const tName = String(to.label || to.toLabel || "").trim().toLowerCase();
  return fName && tName ? `${fName}->${tName}` : "";
}

export function isTripSaved(saved, tripId) {
  return Boolean(tripId && saved?.trips?.some((t) => t.id === tripId));
}

export function toggleSavedTrip(trip, customStorage = null) {
  const current = loadSavedCommutes(customStorage);
  const id = trip?.id || buildTripId(trip?.from, trip?.to);
  if (!id) return current;
  const exists = current.trips.some((t) => t.id === id);
  const nextTrips = exists
    ? current.trips.filter((t) => t.id !== id)
    : [
        {
          id,
          fromLabel: String(trip?.from?.label || trip?.fromLabel || "Origin"),
          fromLabelTa: String(trip?.from?.labelTa || trip?.fromLabelTa || trip?.from?.label || ""),
          fromLat: Number(trip?.from?.lat ?? trip?.fromLat),
          fromLon: Number(trip?.from?.lon ?? trip?.fromLon),
          toLabel: String(trip?.to?.label || trip?.toLabel || "Destination"),
          toLabelTa: String(trip?.to?.labelTa || trip?.toLabelTa || trip?.to?.label || ""),
          toLat: Number(trip?.to?.lat ?? trip?.toLat),
          toLon: Number(trip?.to?.lon ?? trip?.toLon),
          modeFilter: String(trip?.modeFilter || ""),
          savedAt: new Date().toISOString(),
        },
        ...current.trips,
      ];
  return persistSavedCommutes({ ...current, trips: nextTrips }, customStorage);
}

export function removeSavedTrip(tripId, customStorage = null) {
  const current = loadSavedCommutes(customStorage);
  if (!tripId) return current;
  const nextTrips = current.trips.filter((t) => t.id !== tripId);
  return persistSavedCommutes({ ...current, trips: nextTrips }, customStorage);
}

/**
 * Find active traffic police alerts and severe road bottlenecks near a saved stop.
 */
export function findCorridorAlertsNear({
  lat,
  lon,
  alerts = [],
  bottlenecks = [],
  radiusM = 2000,
}) {
  const nearbyAlerts = [];
  for (const a of alerts || []) {
    if (!Number.isFinite(a?.lat) || !Number.isFinite(a?.lon)) continue;
    const d = haversineMeters(lat, lon, a.lat, a.lon);
    if (d <= radiusM) {
      nearbyAlerts.push({
        kind: "police_alert",
        distanceM: Math.round(d),
        title: a.place || a.type || "Traffic Alert",
        detail: a.text || a.type || "",
      });
    }
  }

  const nearbyBottlenecks = [];
  for (const b of bottlenecks || []) {
    if (!Number.isFinite(b?.lat) || !Number.isFinite(b?.lon)) continue;
    const d = haversineMeters(lat, lon, b.lat, b.lon);
    if (d <= radiusM && Number(b.speed_now) > 0 && Number(b.speed_now) <= 12) {
      nearbyBottlenecks.push({
        kind: "bottleneck",
        distanceM: Math.round(d),
        title: `${b.from_stop} → ${b.to_stop}`,
        speedNow: Number(b.speed_now),
      });
    }
  }

  nearbyAlerts.sort((a, b) => a.distanceM - b.distanceM);
  nearbyBottlenecks.sort((a, b) => a.distanceM - b.distanceM);
  return {
    alerts: nearbyAlerts.slice(0, 2),
    bottlenecks: nearbyBottlenecks.slice(0, 2),
  };
}
