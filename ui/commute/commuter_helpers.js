/**
 * Pure Chennai Daily Commuter Pack helpers for Arugil V2.4:
 *  1. Stop Direction Split (compass bearing + top destinations for paired stops)
 *  2. Vetri Payanam (வெற்றிப் பயணம்) zero-fare eligibility & MTC bus-class tags
 *  3. Per-route operating hours & Night Service guardrails
 */

export const VETRI_PAYANAM_STORAGE_KEY = "arugil_vetri_payanam_v1";

const COMPASS_POINTS = [
  { code: "N", arrow: "↑", key: "dirNorth" },
  { code: "NE", arrow: "↗", key: "dirNorthEast" },
  { code: "E", arrow: "→", key: "dirEast" },
  { code: "SE", arrow: "↘", key: "dirSouthEast" },
  { code: "S", arrow: "↓", key: "dirSouth" },
  { code: "SW", arrow: "↙", key: "dirSouthWest" },
  { code: "W", arrow: "←", key: "dirWest" },
  { code: "NW", arrow: "↖", key: "dirNorthWest" },
];

export function computeBearingDeg(lat1, lon1, lat2, lon2) {
  const phi1 = (Number(lat1) * Math.PI) / 180;
  const phi2 = (Number(lat2) * Math.PI) / 180;
  const dLon = ((Number(lon2) - Number(lon1)) * Math.PI) / 180;
  if (!Number.isFinite(phi1) || !Number.isFinite(phi2) || !Number.isFinite(dLon)) {
    return null;
  }
  const y = Math.sin(dLon) * Math.cos(phi2);
  const x = Math.cos(phi1) * Math.sin(phi2) - Math.sin(phi1) * Math.cos(phi2) * Math.cos(dLon);
  if (Math.abs(x) < 1e-12 && Math.abs(y) < 1e-12) return null;
  const deg = (Math.atan2(y, x) * 180) / Math.PI;
  return (deg + 360) % 360;
}

export function compassFromBearing(deg) {
  if (!Number.isFinite(deg)) return null;
  const norm = ((Number(deg) % 360) + 360) % 360;
  const idx = Math.round(norm / 45) % 8;
  return { ...COMPASS_POINTS[idx], bearingDeg: Math.round(norm) };
}

export function extractRouteDestination(routeName) {
  const raw = String(routeName || "").trim();
  if (!raw) return "";
  const parts = raw.split(/\s+(?:to|→)\s+/i);
  const dest = (parts.length > 1 ? parts[parts.length - 1] : "").trim();
  if (!dest) return "";
  return dest.replace(/\s+/g, " ").replace(/\bB\.?[ST]\.?$/i, "").trim();
}

function getStopObj(stopsById, sid) {
  if (!stopsById || !sid) return null;
  return stopsById instanceof Map ? stopsById.get(sid) : stopsById[sid];
}

export function computeStopDirectionInfo({
  stop,
  routes = [],
  stopsById = null,
  pairedStopNames = null,
}) {
  if (!stop || !stop.id) {
    return { compass: null, destinations: [], isPaired: false };
  }
  const stopNameNorm = String(stop.name || "").trim().toLowerCase();
  const opKey = `${stop.operator || ""}::${stopNameNorm}`;
  const isPaired = Boolean(
    pairedStopNames &&
      (pairedStopNames.has(opKey) || pairedStopNames.has(stopNameNorm))
  );

  let sinSum = 0;
  let cosSum = 0;
  let weightSum = 0;
  const destWeights = new Map();
  const destLabels = new Map();

  for (const route of routes || []) {
    const w = Math.max(1, Number(route?.scheduled_trips || 1));
    const ord = Array.isArray(route?.ordered_stops) ? route.ordered_stops : [];
    const idx = ord.indexOf(stop.id);
    if (idx >= 0 && idx < ord.length - 1) {
      const lookIdx = Math.min(ord.length - 1, idx + 2);
      let targetStop = getStopObj(stopsById, ord[lookIdx]);
      if (
        !targetStop ||
        (Math.abs(targetStop.lat - stop.lat) < 1e-5 && Math.abs(targetStop.lon - stop.lon) < 1e-5)
      ) {
        targetStop = getStopObj(stopsById, ord[idx + 1]);
      }
      if (targetStop) {
        const b = computeBearingDeg(stop.lat, stop.lon, targetStop.lat, targetStop.lon);
        if (b !== null) {
          const rad = (b * Math.PI) / 180;
          sinSum += Math.sin(rad) * w;
          cosSum += Math.cos(rad) * w;
          weightSum += w;
        }
      }
    }

    const dest = extractRouteDestination(route?.name || "");
    const destKey = dest.toLowerCase();
    if (dest && destKey !== stopNameNorm && !destKey.startsWith(stopNameNorm + " ")) {
      destWeights.set(destKey, (destWeights.get(destKey) || 0) + w);
      if (!destLabels.has(destKey)) destLabels.set(destKey, dest);
    }
  }

  let compass = null;
  if (weightSum > 0 && (Math.abs(sinSum) > 1e-6 || Math.abs(cosSum) > 1e-6)) {
    const avgDeg = ((Math.atan2(sinSum, cosSum) * 180) / Math.PI + 360) % 360;
    compass = compassFromBearing(avgDeg);
  }

  const destinations = [...destWeights.entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 2)
    .map(([key]) => destLabels.get(key));

  return { compass, destinations, isPaired };
}

export function formatStopDirectionLabel(dirInfo, lang = "en", tFn = null) {
  if (!dirInfo) return "";
  const arrow = dirInfo.compass?.arrow ? `${dirInfo.compass.arrow} ` : "";
  const dests = Array.isArray(dirInfo.destinations) ? dirInfo.destinations.filter(Boolean) : [];
  if (dests.length > 0) {
    const destStr = dests.join(" · ");
    if (typeof tFn === "function") {
      return `${arrow}${tFn(lang, "dirTowards", { dest: destStr })}`;
    }
    return lang === "ta" ? `${arrow}${destStr} நோக்கி` : `${arrow}Towards ${destStr}`;
  }
  if (dirInfo.compass) {
    const dirName = typeof tFn === "function" ? tFn(lang, dirInfo.compass.key) : dirInfo.compass.code;
    return `${arrow}${dirName}`;
  }
  return "";
}

/**
 * Honest MTC bus-class classification derived only from GTFS route code/name.
 * Oct 2026 Vetri Payanam covers Ordinary, Express, LSS & Deluxe MTC buses; AC excluded.
 */
export function classifyMtcBusRoute(route) {
  if (!route) return null;
  const op = String(route.operator || route.operator_id || "MTC");
  if (op !== "MTC") return null;

  const shortRaw = String(route.short_name ?? route.routeShortName ?? "").trim();
  const nameRaw = String(route.name ?? route.routeName ?? "").trim();
  const combined = `${shortRaw} ${nameRaw}`;

  if (/\b(AC|VOLVO)\b/i.test(combined) || /\d+AC\b/i.test(shortRaw)) {
    return {
      code: "ac",
      vetriEligible: false,
      badgeKey: "busClassAc",
      showBadge: true,
    };
  }
  if (/^S\d+/i.test(shortRaw) || /\bSMALL\b/i.test(nameRaw)) {
    return {
      code: "small",
      vetriEligible: true,
      badgeKey: "busClassSmall",
      showBadge: true,
    };
  }
  if (
    /(?:^|[^A-Z0-9])(DLX|EXP|LSS|ET|TX|X)(?:\s|$)/i.test(shortRaw) ||
    /^D\d+/i.test(shortRaw) ||
    /Et$/i.test(shortRaw) ||
    /Tx$/i.test(shortRaw) ||
    /\b(DELUXE|EXPRESS|LSS)\b/i.test(nameRaw)
  ) {
    return {
      code: "express",
      vetriEligible: true,
      badgeKey: "busClassExpress",
      showBadge: true,
    };
  }
  return {
    code: "standard",
    vetriEligible: true,
    badgeKey: "busClassStandard",
    showBadge: false,
  };
}

export function loadVetriPayanamPref() {
  try {
    if (typeof localStorage === "undefined") return false;
    return localStorage.getItem(VETRI_PAYANAM_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

export function saveVetriPayanamPref(enabled) {
  try {
    if (typeof localStorage === "undefined") return;
    localStorage.setItem(VETRI_PAYANAM_STORAGE_KEY, enabled ? "1" : "0");
  } catch {
    // Ignore storage quota/privacy failures.
  }
}

export function formatServiceMin(min) {
  if (!Number.isFinite(min)) return "";
  const wrapped = ((Math.round(min) % 1440) + 1440) % 1440;
  const hh = Math.floor(wrapped / 60);
  const mm = wrapped % 60;
  return `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
}

function getIstMinutesSinceMidnight(nowMs = Date.now()) {
  const istMs = Number(nowMs) + 5.5 * 3600 * 1000;
  const d = new Date(istMs);
  return d.getUTCHours() * 60 + d.getUTCMinutes();
}

export function isNightClockIst(nowMs = Date.now()) {
  const mins = getIstMinutesSinceMidnight(nowMs);
  return mins >= 21 * 60 + 30 || mins < 5 * 60;
}

function resolveServiceHoursPair(route) {
  const raw = route?.service_hours || route?.serviceHours || route?.h;
  if (Array.isArray(raw) && raw.length === 2 && Number.isFinite(Number(raw[0])) && Number.isFinite(Number(raw[1]))) {
    return [Number(raw[0]), Number(raw[1])];
  }
  const op = String(route?.operator || "");
  if (op === "CMRL_P1") return [300, 1380]; // 05:00 – 23:00 official CMRL span
  if (op === "MRTS") return [260, 1319]; // 04:20 – 21:59 qualified GTFS span
  return null;
}

export function isRouteNightActive(route) {
  const pair = resolveServiceHoursPair(route);
  if (!pair) return false;
  const [firstMin, lastMin] = pair;
  return firstMin < 300 || lastMin >= 1320;
}

export function evaluateServiceHoursStatus(route, nowMs = Date.now(), departureWindow = "now") {
  const pair = resolveServiceHoursPair(route);
  if (!pair) {
    return {
      firstMin: null,
      lastMin: null,
      spanLabel: "",
      lastTimeLabel: "",
      isNightRoute: false,
      status: "unknown",
      minsUntilLast: null,
    };
  }
  const [firstMin, lastMin] = pair;
  const isNightRoute = firstMin < 300 || lastMin >= 1320;
  const spanLabel =
    firstMin === 0 && lastMin >= 1435
      ? "00:00 – 24:00"
      : `${formatServiceMin(firstMin)} – ${formatServiceMin(lastMin)}`;
  const lastTimeLabel = formatServiceMin(lastMin);

  if (departureWindow === "night") {
    return {
      firstMin,
      lastMin,
      spanLabel,
      lastTimeLabel,
      isNightRoute,
      status: isNightRoute ? "operating" : "closed",
      minsUntilLast: null,
    };
  }

  if (departureWindow !== "now") {
    return {
      firstMin,
      lastMin,
      spanLabel,
      lastTimeLabel,
      isNightRoute,
      status: "operating",
      minsUntilLast: null,
    };
  }

  const nowMin = getIstMinutesSinceMidnight(nowMs);
  // Check active span allowing post-midnight wrap (e.g., lastMin = 1541 -> 01:41)
  let inSpan = false;
  let minsUntilLast = null;
  if (lastMin >= 1440) {
    const wrappedEnd = lastMin - 1440;
    if (nowMin >= firstMin) {
      inSpan = true;
      minsUntilLast = lastMin - nowMin;
    } else if (nowMin <= wrappedEnd) {
      inSpan = true;
      minsUntilLast = wrappedEnd - nowMin;
    }
  } else {
    if (nowMin >= firstMin && nowMin <= lastMin) {
      inSpan = true;
      minsUntilLast = lastMin - nowMin;
    }
  }

  let status = "closed";
  if (inSpan) {
    status = minsUntilLast !== null && minsUntilLast <= 45 ? "ending_soon" : "operating";
  }

  return {
    firstMin,
    lastMin,
    spanLabel,
    lastTimeLabel,
    isNightRoute,
    status,
    minsUntilLast,
  };
}
