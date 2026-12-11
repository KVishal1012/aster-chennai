/**
 * Lightweight reactive state store and shared geometry utilities for Arugil V2.0.
 * Zero external dependencies; designed for native browser ES modules and Node tests.
 */

export function createStore(initialState = {}) {
  let current = { ...initialState };
  const listeners = new Set();

  return {
    getState() {
      return current;
    },
    setState(patch) {
      const nextPatch = typeof patch === "function" ? patch(current) : patch;
      if (!nextPatch || typeof nextPatch !== "object") return current;
      const prev = current;
      current = { ...current, ...nextPatch };
      for (const listener of listeners) {
        try {
          listener(current, prev);
        } catch (err) {
          if (typeof console !== "undefined" && console.error) {
            console.error("[Arugil store listener error]", err);
          }
        }
      }
      return current;
    },
    subscribe(listener) {
      if (typeof listener !== "function") return () => {};
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

const EARTH_RADIUS_M = 6371000;

/**
 * Great-circle Haversine distance in metres between two WGS84 points.
 */
export function haversineMeters(lat1, lon1, lat2, lon2) {
  const a1 = Number(lat1);
  const o1 = Number(lon1);
  const a2 = Number(lat2);
  const o2 = Number(lon2);
  if (![a1, o1, a2, o2].every(Number.isFinite)) return Infinity;
  const toRad = (d) => (d * Math.PI) / 180;
  const dLat = toRad(a2 - a1);
  const dLon = toRad(o2 - o1);
  const sinLat = Math.sin(dLat / 2);
  const sinLon = Math.sin(dLon / 2);
  const h =
    sinLat * sinLat +
    Math.cos(toRad(a1)) * Math.cos(toRad(a2)) * sinLon * sinLon;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(h)));
}

/**
 * Straight-line walk time estimate (~75 m/min ≈ 4.5 km/h urban Chennai pace).
 * Clearly disclosed as an estimate (not street-network routing).
 */
export function walkMinutesFromMeters(distanceM) {
  if (!Number.isFinite(distanceM) || distanceM < 0) return null;
  return Math.max(1, Math.round(distanceM / 75));
}

export function formatDistanceM(distanceM) {
  if (!Number.isFinite(distanceM)) return "—";
  if (distanceM < 1000) return `${Math.round(distanceM)} m`;
  return `${(distanceM / 1000).toFixed(1)} km`;
}

export function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}
