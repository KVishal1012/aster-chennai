/**
 * In-App Watch Alerts for Arugil V2.0 Commute Mode.
 *
 * Allows a rider to watch a live route at a stop (e.g., "Notify when 38C is <= 5 min away")
 * with visual banner feedback and optional haptic vibration while the app is open.
 */

export function createWatchAlert({
  routeId,
  routeShortName,
  stopId = "",
  stopName = "",
  thresholdMin = 5,
}) {
  return {
    id: `${routeId}:${stopId || "route"}`,
    routeId: String(routeId),
    routeShortName: String(routeShortName || routeId),
    stopId: String(stopId || ""),
    stopName: String(stopName || ""),
    thresholdMin: Math.max(1, Math.min(20, Number(thresholdMin) || 5)),
    createdAtMs: Date.now(),
    notified: false,
  };
}

/**
 * Evaluate whether a watched route has a live bus within the threshold ETA.
 */
export function evaluateWatchAlert({ watch, nearbyResult = null, routeStripModel = null }) {
  if (!watch) return { triggered: false, etaMin: null, vehId: null };

  // 1. Check matching stop in Near Me result
  if (nearbyResult && Array.isArray(nearbyResult.stops) && watch.stopId) {
    const stopCard = nearbyResult.stops.find((s) => s.stop.id === watch.stopId);
    if (stopCard) {
      const liveDep = stopCard.departures.find(
        (d) => d.provenance === "LIVE_GPS" && d.routeId === watch.routeId
      );
      if (liveDep && Number.isFinite(liveDep.etaMin)) {
        return {
          triggered: liveDep.etaMin <= watch.thresholdMin,
          etaMin: liveDep.etaMin,
          vehId: liveDep.vehId || null,
        };
      }
    }
  }

  // 2. Fallback: check Route Strip model if watching a route directly
  if (routeStripModel && Array.isArray(routeStripModel.matchedBuses)) {
    const soonest = routeStripModel.matchedBuses
      .filter((b) => Number.isFinite(b.etaMin))
      .sort((a, b) => a.etaMin - b.etaMin)[0];
    if (soonest) {
      return {
        triggered: soonest.etaMin <= watch.thresholdMin,
        etaMin: soonest.etaMin,
        vehId: soonest.vehId || null,
      };
    }
  }

  return { triggered: false, etaMin: null, vehId: null };
}

export function triggerHapticAlert() {
  try {
    if (typeof navigator !== "undefined" && typeof navigator.vibrate === "function") {
      navigator.vibrate([140, 70, 140]);
    }
  } catch (_) {}
}
