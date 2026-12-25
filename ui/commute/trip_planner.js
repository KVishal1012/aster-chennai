/**
 * Point-to-point (A-to-B) Multi-Modal Trip Planner for Arugil V2.1.
 *
 * Plans direct and 1-transfer journeys across MTC buses, CMRL Metro,
 * and Southern Railway Suburban / MRTS using the static transit catalog,
 * enriched with LIVE_GPS ETAs for tracked MTC buses while strictly keeping
 * CMRL Metro & Suburban Rail badged as SCHEDULED.
 */

import {
  formatRouteDisplayName,
  haversineMeters,
  walkMinutesFromMeters,
} from "../core/store.js";
import {
  buildCatalogIndex,
  getCmrlScheduledHeadwayMin,
  normalizeRouteKey,
} from "./departures.js";
import {
  classifyMtcBusRoute,
  evaluateServiceHoursStatus,
} from "./commuter_helpers.js";

export const POPULAR_CHENNAI_TRIPS = [
  {
    id: "central-airport",
    label: "Central → Airport",
    labelTa: "சென்ட்ரல் → விமான நிலையம்",
    from: { label: "Chennai Central", labelTa: "சென்ட்ரல்", lat: 13.0827, lon: 80.2707 },
    to: { label: "Chennai Airport", labelTa: "விமான நிலையம்", lat: 12.9822, lon: 80.1636 },
  },
  {
    id: "velachery-guindy",
    label: "Velachery → Guindy",
    labelTa: "வேளச்சேரி → கிண்டி",
    from: { label: "Velachery", labelTa: "வேளச்சேரி", lat: 12.9791, lon: 80.2209 },
    to: { label: "Guindy", labelTa: "கிண்டி", lat: 13.0067, lon: 80.2206 },
  },
  {
    id: "tnagar-omr",
    label: "T. Nagar → OMR Sholinganallur",
    labelTa: "தி. நகர் → சோழிங்கநல்லூர்",
    from: { label: "T. Nagar", labelTa: "தி. நகர்", lat: 13.0418, lon: 80.2341 },
    to: { label: "OMR Sholinganallur", labelTa: "சோழிங்கநல்லூர்", lat: 12.9010, lon: 80.2279 },
  },
  {
    id: "adyar-central",
    label: "Adyar → Central",
    labelTa: "அடையாறு → சென்ட்ரல்",
    from: { label: "Adyar", labelTa: "அடையாறு", lat: 13.0012, lon: 80.2565 },
    to: { label: "Chennai Central", labelTa: "சென்ட்ரல்", lat: 13.0827, lon: 80.2707 },
  },
  {
    id: "tambaram-central",
    label: "Tambaram → Central",
    labelTa: "தாம்பரம் → சென்ட்ரல்",
    from: { label: "Tambaram", labelTa: "தாம்பரம்", lat: 12.9277, lon: 80.1191 },
    to: { label: "Chennai Central", labelTa: "சென்ட்ரல்", lat: 13.0827, lon: 80.2707 },
  },
  {
    id: "avadi-tnagar",
    label: "Avadi → T. Nagar",
    labelTa: "ஆவடி → தி. நகர்",
    from: { label: "Avadi", labelTa: "ஆவடி", lat: 13.1155, lon: 80.1000 },
    to: { label: "T. Nagar", labelTa: "தி. நகர்", lat: 13.0418, lon: 80.2341 },
  },
  {
    id: "kilambakkam-guindy",
    label: "Kilambakkam → Guindy",
    labelTa: "கிளாம்பாக்கம் → கிண்டி",
    from: { label: "Kilambakkam KCBT", labelTa: "கிளாம்பாக்கம்", lat: 12.8731, lon: 80.0795 },
    to: { label: "Guindy", labelTa: "கிண்டி", lat: 13.0067, lon: 80.2206 },
  },
  {
    id: "siruseri-velachery",
    label: "Siruseri → Velachery",
    labelTa: "சிறுசேரி → வேளச்சேரி",
    from: { label: "Siruseri SIPCOT", labelTa: "சிறுசேரி", lat: 12.8260, lon: 80.2255 },
    to: { label: "Velachery", labelTa: "வேளச்சேரி", lat: 12.9791, lon: 80.2209 },
  },
];

function resolveOrderedStops(route, stopsById) {
  if (!route) return [];
  let ids = Array.isArray(route.ordered_stops) ? route.ordered_stops : [];
  if (!ids.length && route.services && typeof route.services === "object") {
    const union = new Set();
    for (const sids of Object.values(route.services)) {
      for (const sid of sids || []) union.add(sid);
    }
    ids = [...union];
  }
  const stops = [];
  for (const sid of ids) {
    const st = stopsById instanceof Map ? stopsById.get(sid) : stopsById?.[sid];
    if (st && Number.isFinite(Number(st.lat)) && Number.isFinite(Number(st.lon))) {
      stops.push(st);
    }
  }
  return stops;
}

function windowModifiers(departureWindow = "now") {
  switch (departureWindow) {
    case "weekday_am":
    case "weekday_pm":
      return { useLive: false, metroHw: 6, railHw: 12, mtcHwMult: 0.9, busSpeedMult: 0.85 };
    case "saturday_midday":
      return { useLive: false, metroHw: 8, railHw: 18, mtcHwMult: 1.15, busSpeedMult: 1.05 };
    case "late_evening":
      return { useLive: false, metroHw: 10, railHw: 25, mtcHwMult: 1.5, busSpeedMult: 1.15 };
    case "night":
      return { useLive: false, metroHw: null, railHw: 35, mtcHwMult: 2.0, busSpeedMult: 1.2 };
    default:
      return { useLive: true, metroHw: null, railHw: null, mtcHwMult: 1, busSpeedMult: 1 };
  }
}

export function estimateLegFareInr(leg, { vetriPayanam = false } = {}) {
  const op = leg?.operator || "MTC";
  const km = Math.max(0.2, Number(leg?.distanceM || 0) / 1000);
  if (op === "CMRL_P1") {
    const base = km <= 2 ? 10 : km <= 5 ? 20 : km <= 12 ? 30 : km <= 21 ? 40 : 50;
    const disc = Math.round(base * 0.8);
    return {
      min: disc,
      max: base,
      currency: "INR",
      label: disc === base ? `₹${base}` : `₹${disc}–₹${base}`,
      note: "CMRL slab (20% off w/ QR/Card)",
    };
  }
  if (op === "SRR" || op === "MRTS") {
    const base = km <= 20 ? 5 : km <= 45 ? 10 : km <= 70 ? 15 : 20;
    return {
      min: base,
      max: base,
      currency: "INR",
      label: `₹${base}`,
      note: "Suburban / MRTS II-Class",
    };
  }
  const busClass = leg?.busClass || classifyMtcBusRoute(leg);
  if (vetriPayanam && busClass?.vetriEligible !== false) {
    return {
      min: 0,
      max: 0,
      currency: "INR",
      label: "₹0",
      vetriPayanam: true,
      note: "Vetri Payanam (Ordinary/Express/LSS/Deluxe MTC; AC excluded)",
    };
  }
  let min = 15;
  let max = 60;
  if (km <= 4) {
    min = 5;
    max = 15;
  } else if (km <= 10) {
    min = 7;
    max = 25;
  } else if (km <= 18) {
    min = 10;
    max = 40;
  }
  return {
    min,
    max,
    currency: "INR",
    label: min === max ? `₹${min}` : `₹${min}–₹${max}`,
    note: "MTC Ordinary–Deluxe/AC est.",
  };
}

function summarizeItineraryFare(legs) {
  let min = 0;
  let max = 0;
  for (const leg of legs || []) {
    const f = leg?.fareInr || estimateLegFareInr(leg);
    min += Number(f.min || 0);
    max += Number(f.max || 0);
  }
  return {
    min,
    max,
    currency: "INR",
    label: min === max ? `₹${min}` : `₹${min}–₹${max}`,
  };
}

function estimateHeadwayMin(route, nowMs, departureWindow = "now") {
  if (!route) return null;
  const mod = windowModifiers(departureWindow);
  if (route.operator === "CMRL_P1") {
    return mod.metroHw != null ? mod.metroHw : getCmrlScheduledHeadwayMin(nowMs);
  }
  if ((route.operator === "SRR" || route.operator === "MRTS") && mod.railHw != null) {
    return mod.railHw;
  }
  const trips = Number(route.scheduled_trips || 0);
  if (!Number.isFinite(trips) || trips <= 0) return null;
  const tripsPerDir = Math.max(1, trips / 2);
  const baseHw = Math.max(4, Math.min(90, Math.round(960 / tripsPerDir)));
  return Math.max(4, Math.min(90, Math.round(baseHw * mod.mtcHwMult)));
}

function segmentDistanceM(stops, startIdx, endIdx) {
  let total = 0;
  for (let i = startIdx; i < endIdx; i += 1) {
    total += haversineMeters(stops[i].lat, stops[i].lon, stops[i + 1].lat, stops[i + 1].lon);
  }
  return Number.isFinite(total) && total > 0
    ? Math.round(total)
    : Math.round(haversineMeters(stops[startIdx].lat, stops[startIdx].lon, stops[endIdx].lat, stops[endIdx].lon));
}

function estimateRideMin(operator, distM, stopCount, departureWindow = "now") {
  const km = Math.max(0.2, (Number(distM) || 0) / 1000);
  if (operator === "CMRL_P1") {
    return Math.max(2, Math.round((km / 32) * 60 + stopCount * 0.35));
  }
  if (operator === "SRR" || operator === "MRTS") {
    return Math.max(2, Math.round((km / 28) * 60 + stopCount * 0.45));
  }
  const mod = windowModifiers(departureWindow);
  const busKmph = 16 * mod.busSpeedMult;
  return Math.max(3, Math.round((km / busKmph) * 60 + stopCount * 0.4));
}

function findLiveBoardInfo(route, boardStop, stops, boardIdx, liveByRouteKey, nowMs) {
  if (!route || route.operator !== "MTC") {
    return { provenance: "SCHEDULED", etaMin: null, busCount: 0, vehId: null };
  }
  const k1 = normalizeRouteKey(route.short_name);
  const k2 = normalizeRouteKey(route.id);
  const buses = [
    ...(k1 ? liveByRouteKey.get(k1) || [] : []),
    ...(k2 && k2 !== k1 ? liveByRouteKey.get(k2) || [] : []),
  ];
  if (!buses.length) {
    return { provenance: "SCHEDULED", etaMin: null, busCount: 0, vehId: null };
  }

  let bestEta = null;
  let bestVeh = null;
  for (const bus of buses) {
    const direct = boardStop && bus.stopEtas ? bus.stopEtas[boardStop.id] : null;
    if (direct && Number.isFinite(direct.etaTs)) {
      const eta = Math.max(0, Math.round((direct.etaTs * 1000 - nowMs) / 60000));
      if (bestEta == null || eta < bestEta) {
        bestEta = eta;
        bestVeh = bus.vehId;
      }
      continue;
    }
    let busIdx = 0;
    let busDist = Infinity;
    for (let i = 0; i < stops.length; i += 1) {
      const d = haversineMeters(bus.lat, bus.lon, stops[i].lat, stops[i].lon);
      if (d < busDist) {
        busDist = d;
        busIdx = i;
      }
    }
    if (busIdx <= boardIdx + 1) {
      const distToBoard = haversineMeters(bus.lat, bus.lon, boardStop.lat, boardStop.lon);
      const eta = Math.max(1, Math.min(55, Math.round((distToBoard / 1000 / 16) * 60)));
      if (bestEta == null || eta < bestEta) {
        bestEta = eta;
        bestVeh = bus.vehId;
      }
    }
  }

  if (bestEta == null) {
    return { provenance: "SCHEDULED", etaMin: null, busCount: buses.length, vehId: null };
  }
  return { provenance: "LIVE_GPS", etaMin: bestEta, busCount: buses.length, vehId: bestVeh };
}

export const BUNCHING_THRESHOLD_M = 450;

function minDistToCoordsM(lat, lon, coords) {
  if (!Number.isFinite(Number(lat)) || !Number.isFinite(Number(lon)) || !Array.isArray(coords) || !coords.length) {
    return Infinity;
  }
  const pLat = Number(lat);
  const pLon = Number(lon);
  let best = Infinity;
  for (let i = 0; i < coords.length; i += 1) {
    const pt = coords[i];
    if (!Array.isArray(pt) || pt.length < 2) continue;
    const d = haversineMeters(pLat, pLon, pt[0], pt[1]);
    if (d < best) best = d;
  }
  return best;
}

/**
 * Assess live reliability, corridor bottlenecks, traffic police alerts,
 * active rider signals (RIDER_REPORTED), and Metro operating-hours status for a leg.
 */
export function assessLegReliability({
  leg,
  routeBuses = [],
  bottlenecks = [],
  alerts = [],
  liveSignals = [],
  nowMs = Date.now(),
  departureWindow = "now",
}) {
  const warnings = [];
  let congestionDelayMin = 0;
  let metroClosed = false;
  let bunchedCount = 0;
  const isNow = (departureWindow || "now") === "now";

  if (isNow && leg.operator === "CMRL_P1") {
    if (getCmrlScheduledHeadwayMin(nowMs) === null) {
      metroClosed = true;
      warnings.push({
        type: "metro_closed",
        severity: "danger",
      });
    }
  }

  const svcStatus = evaluateServiceHoursStatus(leg, nowMs, departureWindow);
  if (svcStatus.status === "ending_soon") {
    warnings.push({
      type: "ending_soon",
      severity: "warn",
      lastTimeLabel: svcStatus.lastTimeLabel,
      minsUntilLast: svcStatus.minsUntilLast,
    });
  } else if (svcStatus.status === "closed" && !(metroClosed && leg.operator === "CMRL_P1")) {
    warnings.push({
      type: "service_closed",
      severity: "danger",
      spanLabel: svcStatus.spanLabel,
      lastTimeLabel: svcStatus.lastTimeLabel,
    });
  }

  if (isNow && leg.operator === "MTC") {
    // 1. Live bus bunching check on this route
    for (let i = 0; i < routeBuses.length; i += 1) {
      for (let j = i + 1; j < routeBuses.length; j += 1) {
        const d = haversineMeters(routeBuses[i].lat, routeBuses[i].lon, routeBuses[j].lat, routeBuses[j].lon);
        if (d <= BUNCHING_THRESHOLD_M) {
          bunchedCount += 1;
        }
      }
    }
    if (bunchedCount > 0) {
      warnings.push({
        type: "bunching",
        severity: "warn",
        count: bunchedCount,
      });
    }

    // 2. Slow road corridor bottlenecks (<= 12 km/h) intersecting this leg
    let slowest = null;
    for (const b of bottlenecks || []) {
      const spd = Number(b?.speed_now);
      if (!Number.isFinite(spd) || spd <= 0 || spd > 12) continue;
      const distM = minDistToCoordsM(b.lat, b.lon, leg.coords);
      if (distM <= 650 && (!slowest || spd < slowest.speedNow)) {
        slowest = {
          speedNow: Number(spd.toFixed(1)),
          fromStop: b.from_stop || "Corridor",
          toStop: b.to_stop || "",
        };
      }
    }
    if (slowest) {
      congestionDelayMin = slowest.speedNow <= 7 ? 6 : 3;
      warnings.push({
        type: "bottleneck",
        severity: "danger",
        speedNow: slowest.speedNow,
        fromStop: slowest.fromStop,
        toStop: slowest.toStop,
      });
    }

    // 3. Greater Chennai Traffic Police alerts along this leg
    let nearestAlert = null;
    let nearestAlertDist = Infinity;
    for (const a of alerts || []) {
      const distM = minDistToCoordsM(a?.lat, a?.lon, leg.coords);
      if (distM <= 850 && distM < nearestAlertDist) {
        nearestAlertDist = distM;
        nearestAlert = {
          type: "police_alert",
          severity: "warn",
          place: a.place || "Corridor",
          text: a.text || a.type || "Traffic alert",
        };
      }
    }
    if (nearestAlert) {
      warnings.push(nearestAlert);
    }
  }

  // 4. Crowdsourced rider signals (strictly RIDER_REPORTED provenance)
  const matchingSignals = (liveSignals || []).filter(
    (sig) => sig && (sig.targetId === leg.routeId || sig.targetId === leg.boardStop?.id)
  );
  for (const sig of matchingSignals.slice(0, 2)) {
    warnings.push({
      type: "rider_signal",
      severity: "rider",
      signalType: sig.signalType,
      count: Number(sig.count || 1),
      ageMin: Number(sig.ageMin || 0),
      provenance: "RIDER_REPORTED",
    });
  }

  return {
    warnings,
    congestionDelayMin,
    metroClosed,
    bunchedCount,
  };
}

function resolveBusesForRoute(route, liveByRouteKey) {
  if (!route || route.operator !== "MTC" || !liveByRouteKey) return [];
  const k1 = normalizeRouteKey(route.short_name);
  const k2 = normalizeRouteKey(route.id);
  return [
    ...(k1 ? liveByRouteKey.get(k1) || [] : []),
    ...(k2 && k2 !== k1 ? liveByRouteKey.get(k2) || [] : []),
  ];
}

function buildTransitLeg({
  route,
  stops,
  boardIdx,
  alightIdx,
  liveByRouteKey,
  nowMs,
  useLiveForWait = true,
  departureWindow = "now",
  vetriPayanam = false,
  bottlenecks = [],
  alerts = [],
  liveSignals = [],
}) {
  const boardStop = stops[boardIdx];
  const alightStop = stops[alightIdx];
  const rideStops = Math.max(1, alightIdx - boardIdx);
  const rideDistM = segmentDistanceM(stops, boardIdx, alightIdx);
  const baseRideMin = estimateRideMin(route.operator, rideDistM, rideStops, departureWindow);
  const headwayMin = estimateHeadwayMin(route, nowMs, departureWindow);
  const allowLive = useLiveForWait && departureWindow === "now";
  const liveInfo = allowLive
    ? findLiveBoardInfo(route, boardStop, stops, boardIdx, liveByRouteKey, nowMs)
    : { provenance: "SCHEDULED", etaMin: null, busCount: 0, vehId: null };

  const provenance =
    allowLive && route.operator === "MTC" && liveInfo.provenance === "LIVE_GPS"
      ? "LIVE_GPS"
      : "SCHEDULED";
  const waitMin =
    provenance === "LIVE_GPS" && liveInfo.etaMin != null
      ? liveInfo.etaMin
      : headwayMin != null
        ? Math.max(2, Math.min(20, Math.round(headwayMin / 2)))
        : 10;
  const busClass = classifyMtcBusRoute(route);
  const serviceHours = Array.isArray(route?.service_hours) && route.service_hours.length === 2 ? route.service_hours : null;
  const fareInr = estimateLegFareInr(
    {
      operator: route.operator || "MTC",
      distanceM: rideDistM,
      short_name: route.short_name,
      name: route.name,
      busClass,
    },
    { vetriPayanam }
  );
  const coords = stops.slice(boardIdx, alightIdx + 1).map((s) => [s.lat, s.lon]);

  const baseLeg = {
    type: "transit",
    routeId: route.id,
    routeShortName: String(route.short_name || route.id || ""),
    routeName: formatRouteDisplayName(route.name || route.corridor || ""),
    operator: route.operator || "MTC",
    corridor: route.corridor || null,
    busClass,
    serviceHours,
    boardStop: { id: boardStop.id, name: boardStop.name, lat: boardStop.lat, lon: boardStop.lon },
    alightStop: { id: alightStop.id, name: alightStop.name, lat: alightStop.lat, lon: alightStop.lon },
    stopCount: rideStops,
    distanceM: rideDistM,
    rideMin: baseRideMin,
    waitMin,
    headwayMin,
    etaMin: liveInfo.etaMin,
    liveBusCount: liveInfo.busCount,
    provenance,
    fareInr,
    coords,
  };

  const rel = assessLegReliability({
    leg: baseLeg,
    routeBuses: resolveBusesForRoute(route, liveByRouteKey),
    bottlenecks,
    alerts,
    liveSignals,
    nowMs,
    departureWindow,
  });

  return {
    ...baseLeg,
    rideMin: baseRideMin + rel.congestionDelayMin,
    congestionDelayMin: rel.congestionDelayMin,
    metroClosed: rel.metroClosed,
    bunchedCount: rel.bunchedCount,
    warnings: rel.warnings,
  };
}

function routePriority(route) {
  const op = route?.operator;
  const railBoost = op === "CMRL_P1" ? 5000 : op === "SRR" || op === "MRTS" ? 3000 : 0;
  return railBoost + Number(route?.scheduled_trips || 0);
}

/**
 * Compute direct and 1-transfer multi-modal itineraries between origin and destination.
 */
export function planMultiModalTrip({
  fromLat,
  fromLon,
  toLat,
  toLon,
  catalog = null,
  catalogIndex = null,
  liveBuses = [],
  bottlenecks = [],
  alerts = [],
  liveSignals = [],
  transferGraph = null,
  nowMs = Date.now(),
  maxWalkM = 900,
  maxTransferWalkM = 450,
  modeFilter = "",
  departureWindow = "now",
  vetriPayanam = false,
  maxResults = 6,
}) {
  const winId = departureWindow || "now";
  if (
    !catalog ||
    !Array.isArray(catalog.stops) ||
    !Array.isArray(catalog.routes) ||
    ![fromLat, fromLon, toLat, toLon].every((n) => Number.isFinite(Number(n)))
  ) {
    return { itineraries: [], originStopCount: 0, destStopCount: 0, searchRadiusUsedM: maxWalkM, departureWindow: winId };
  }

  const fLat = Number(fromLat);
  const fLon = Number(fromLon);
  const tLat = Number(toLat);
  const tLon = Number(toLon);
  const odDistM = haversineMeters(fLat, fLon, tLat, tLon);
  if (odDistM < 80) {
    return {
      itineraries: [],
      originStopCount: 0,
      destStopCount: 0,
      searchRadiusUsedM: maxWalkM,
      departureWindow: winId,
      samePoint: true,
    };
  }

  const idx = catalogIndex || buildCatalogIndex(catalog);
  const liveByRouteKey = new Map();
  if (winId === "now") {
    for (const bus of liveBuses || []) {
      if (!bus || !bus.hasRoute) continue;
      const k = normalizeRouteKey(bus.routeId);
      if (!k) continue;
      if (!liveByRouteKey.has(k)) liveByRouteKey.set(k, []);
      liveByRouteKey.get(k).push(bus);
    }
  }

  const collectNear = (lat, lon, rLimit) => {
    const out = [];
    for (const s of catalog.stops) {
      if (modeFilter && s.operator !== modeFilter) continue;
      const d = haversineMeters(lat, lon, s.lat, s.lon);
      if (d <= rLimit) out.push({ stop: s, distM: d });
    }
    out.sort((a, b) => a.distM - b.distM);
    return out;
  };

  let radiusUsed = maxWalkM;
  let originNear = collectNear(fLat, fLon, maxWalkM);
  let destNear = collectNear(tLat, tLon, maxWalkM);
  if ((!originNear.length || !destNear.length) && maxWalkM < 1400) {
    radiusUsed = 1400;
    if (!originNear.length) originNear = collectNear(fLat, fLon, 1400);
    if (!destNear.length) destNear = collectNear(tLat, tLon, 1400);
  }

  const originDistById = new Map(originNear.map((x) => [x.stop.id, x.distM]));
  const destDistById = new Map(destNear.map((x) => [x.stop.id, x.distM]));

  const originRouteMap = new Map();
  for (const { stop } of originNear) {
    for (const r of idx.routesByStopId.get(stop.id) || []) {
      if (modeFilter && r.operator !== modeFilter) continue;
      if (!originRouteMap.has(r.id)) originRouteMap.set(r.id, r);
    }
  }

  const destRouteMap = new Map();
  for (const { stop } of destNear) {
    for (const r of idx.routesByStopId.get(stop.id) || []) {
      if (modeFilter && r.operator !== modeFilter) continue;
      if (!destRouteMap.has(r.id)) destRouteMap.set(r.id, r);
    }
  }

  const resolvedCache = new Map();
  const getStopsCached = (route) => {
    let entry = resolvedCache.get(route.id);
    if (!entry) {
      const stops = resolveOrderedStops(route, idx.stopsById);
      const idxById = new Map();
      stops.forEach((s, i) => {
        if (!idxById.has(s.id)) idxById.set(s.id, i);
      });
      entry = { stops, idxById };
      resolvedCache.set(route.id, entry);
    }
    return entry;
  };

  // Helper: best origin boarding stop & best dest alighting stop on a given route
  const bestBoardOnRoute = (route) => {
    const { stops } = getStopsCached(route);
    let best = null;
    for (let i = 0; i < stops.length; i += 1) {
      const d = originDistById.get(stops[i].id);
      if (d == null) continue;
      if (!best || d < best.distM) best = { idx: i, stop: stops[i], distM: d };
    }
    return best;
  };

  const bestAlightOnRoute = (route) => {
    const { stops } = getStopsCached(route);
    let best = null;
    for (let i = 0; i < stops.length; i += 1) {
      const d = destDistById.get(stops[i].id);
      if (d == null) continue;
      if (!best || d < best.distM) best = { idx: i, stop: stops[i], distM: d };
    }
    return best;
  };

  // Stage 1: Direct (0-transfer) routes
  const directByKey = new Map();
  for (const route of originRouteMap.values()) {
    if (!destRouteMap.has(route.id)) continue;
    if (winId === "night" && evaluateServiceHoursStatus(route, nowMs, "night").status === "closed") continue;
    const { stops } = getStopsCached(route);
    if (stops.length < 2) continue;

    // Pick closest valid (boardIdx < alightIdx) pair
    const boardCands = [];
    const alightCands = [];
    for (let i = 0; i < stops.length; i += 1) {
      const od = originDistById.get(stops[i].id);
      if (od != null) boardCands.push({ idx: i, stop: stops[i], distM: od });
      const dd = destDistById.get(stops[i].id);
      if (dd != null) alightCands.push({ idx: i, stop: stops[i], distM: dd });
    }
    let bestPair = null;
    for (const b of boardCands) {
      for (const a of alightCands) {
        if (b.idx >= a.idx) continue;
        const score = b.distM + a.distM;
        if (!bestPair || score < bestPair.score) {
          bestPair = { b, a, score };
        }
      }
    }
    if (!bestPair) continue;

    const leg = buildTransitLeg({
      route,
      stops,
      boardIdx: bestPair.b.idx,
      alightIdx: bestPair.a.idx,
      liveByRouteKey,
      nowMs,
      useLiveForWait: winId === "now",
      departureWindow: winId,
      vetriPayanam,
      bottlenecks,
      alerts,
      liveSignals,
    });
    const walkStartMin = walkMinutesFromMeters(bestPair.b.distM) || 1;
    const walkEndMin = walkMinutesFromMeters(bestPair.a.distM) || 1;
    const estTotalMin = walkStartMin + leg.waitMin + leg.rideMin + walkEndMin;

    const key = `${route.operator}:${normalizeRouteKey(route.short_name) || route.id}`;
    const existing = directByKey.get(key);
    const itin = {
      id: `direct-${route.id}`,
      transfers: 0,
      estTotalMin,
      estFareInr: summarizeItineraryFare([leg]),
      totalWalkM: Math.round(bestPair.b.distM + bestPair.a.distM),
      modes: [leg.operator],
      disclosures: {
        longWalkStart: bestPair.b.distM > 800,
        longWalkEnd: bestPair.a.distM > 800,
        hasMetroClosed: Boolean(leg.metroClosed),
        warningCount: (leg.warnings || []).length,
      },
      walkToBoard: {
        distanceM: Math.round(bestPair.b.distM),
        walkMin: walkStartMin,
        fromLat: fLat,
        fromLon: fLon,
        toLat: bestPair.b.stop.lat,
        toLon: bestPair.b.stop.lon,
      },
      walkFromAlight: {
        distanceM: Math.round(bestPair.a.distM),
        walkMin: walkEndMin,
        fromLat: bestPair.a.stop.lat,
        fromLon: bestPair.a.stop.lon,
        toLat: tLat,
        toLon: tLon,
      },
      transferWalk: null,
      legs: [leg],
    };
    if (!existing || estTotalMin < existing.estTotalMin) {
      directByKey.set(key, itin);
    }
  }

  // Stage 2: 1-Transfer itineraries via precomputed transferGraph (when available) or spatial grid fallback
  const useGraph = Boolean(
    transferGraph &&
      transferGraph.adj &&
      Number(transferGraph.stops_count) === catalog.stops.length &&
      Number(transferGraph.max_transfer_m || 400) >= maxTransferWalkM
  );
  const stopIdxById = useGraph ? new Map(catalog.stops.map((st, idxVal) => [st.id, idxVal])) : null;
  const candsByStopIdx = useGraph ? new Map() : null;
  const CELL_DEG = 0.0045;
  const topOriginRoutes = [...originRouteMap.values()]
    .filter((r) => winId !== "night" || evaluateServiceHoursStatus(r, nowMs, "night").status !== "closed")
    .sort((a, b) => routePriority(b) - routePriority(a))
    .slice(0, 60);
  const topDestRoutes = [...destRouteMap.values()]
    .filter((r) => winId !== "night" || evaluateServiceHoursStatus(r, nowMs, "night").status !== "closed")
    .sort((a, b) => routePriority(b) - routePriority(a))
    .slice(0, 60);

  const grid = new Map();
  const originInfos = [];
  for (const r1 of topOriginRoutes) {
    const board = bestBoardOnRoute(r1);
    if (!board) continue;
    const { stops } = getStopsCached(r1);
    if (board.idx >= stops.length - 1) continue;
    originInfos.push({ route: r1, stops, board });
    for (let i = board.idx + 1; i < stops.length; i += 1) {
      const ts = stops[i];
      const candObj = { route1: r1, stops1: stops, board, transferIdx1: i, transferStop1: ts };
      if (useGraph) {
        const tsIdx = stopIdxById.get(ts.id);
        if (tsIdx != null) {
          if (!candsByStopIdx.has(tsIdx)) candsByStopIdx.set(tsIdx, []);
          candsByStopIdx.get(tsIdx).push(candObj);
        }
      } else {
        const cx = Math.floor(ts.lon / CELL_DEG);
        const cy = Math.floor(ts.lat / CELL_DEG);
        const cellKey = `${cx},${cy}`;
        if (!grid.has(cellKey)) grid.set(cellKey, []);
        grid.get(cellKey).push(candObj);
      }
    }
  }

  const transferByKey = new Map();
  const considerTransferCandidate = (cand, r2, r2Key, stops2, j, us, alight, txWalkM) => {
    const r1Key = normalizeRouteKey(cand.route1.short_name) || cand.route1.id;
    if (r1Key === r2Key && cand.route1.operator === r2.operator) return;
    if (directByKey.has(`${cand.route1.operator}:${r1Key}`) && directByKey.has(`${r2.operator}:${r2Key}`)) {
      if (cand.route1.operator === "MTC" && r2.operator === "MTC") return;
    }
    if (txWalkM > maxTransferWalkM) return;

    const pairKey = `${cand.route1.operator}:${r1Key}->${r2.operator}:${r2Key}`;
    const walkStartMin = walkMinutesFromMeters(cand.board.distM) || 1;
    const txWalkMin = txWalkM < 35 ? 1 : walkMinutesFromMeters(txWalkM) || 2;
    const walkEndMin = walkMinutesFromMeters(alight.distM) || 1;

    const leg1 = buildTransitLeg({
      route: cand.route1,
      stops: cand.stops1,
      boardIdx: cand.board.idx,
      alightIdx: cand.transferIdx1,
      liveByRouteKey,
      nowMs,
      useLiveForWait: winId === "now",
      departureWindow: winId,
      vetriPayanam,
      bottlenecks,
      alerts,
      liveSignals,
    });
    const leg2 = buildTransitLeg({
      route: r2,
      stops: stops2,
      boardIdx: j,
      alightIdx: alight.idx,
      liveByRouteKey,
      nowMs,
      useLiveForWait: false,
      departureWindow: winId,
      vetriPayanam,
      bottlenecks,
      alerts,
      liveSignals,
    });
    const txWaitMin = leg2.headwayMin != null ? Math.max(3, Math.min(18, Math.round(leg2.headwayMin / 2))) : 8;
    leg2.waitMin = txWaitMin;

    const estTotalMin =
      walkStartMin +
      leg1.waitMin +
      leg1.rideMin +
      txWalkMin +
      txWaitMin +
      leg2.rideMin +
      walkEndMin;

    const existingTx = transferByKey.get(pairKey);
    if (!existingTx || estTotalMin < existingTx.estTotalMin) {
      const modes = [...new Set([leg1.operator, leg2.operator])];
      transferByKey.set(pairKey, {
        id: `tx-${cand.route1.id}-${r2.id}`,
        transfers: 1,
        estTotalMin,
        estFareInr: summarizeItineraryFare([leg1, leg2]),
        totalWalkM: Math.round(cand.board.distM + txWalkM + alight.distM),
        modes,
        disclosures: {
          longWalkStart: cand.board.distM > 800,
          longWalkEnd: alight.distM > 800,
          hasMetroClosed: Boolean(leg1.metroClosed || leg2.metroClosed),
          warningCount: (leg1.warnings || []).length + (leg2.warnings || []).length,
        },
        walkToBoard: {
          distanceM: Math.round(cand.board.distM),
          walkMin: walkStartMin,
          fromLat: fLat,
          fromLon: fLon,
          toLat: cand.board.stop.lat,
          toLon: cand.board.stop.lon,
        },
        transferWalk: {
          distanceM: Math.round(txWalkM),
          walkMin: txWalkMin,
          fromStopName: cand.transferStop1.name,
          toStopName: us.name,
          fromLat: cand.transferStop1.lat,
          fromLon: cand.transferStop1.lon,
          toLat: us.lat,
          toLon: us.lon,
        },
        walkFromAlight: {
          distanceM: Math.round(alight.distM),
          walkMin: walkEndMin,
          fromLat: alight.stop.lat,
          fromLon: alight.stop.lon,
          toLat: tLat,
          toLon: tLon,
        },
        legs: [leg1, leg2],
      });
    }
  };

  if (originInfos.length && topDestRoutes.length) {
    for (const r2 of topDestRoutes) {
      if (winId === "night" && evaluateServiceHoursStatus(r2, nowMs, "night").status === "closed") continue;
      const alight = bestAlightOnRoute(r2);
      if (!alight || alight.idx <= 0) continue;
      const { stops: stops2 } = getStopsCached(r2);
      const r2Key = normalizeRouteKey(r2.short_name) || r2.id;

      for (let j = 0; j < alight.idx; j += 1) {
        const us = stops2[j];
        // Transfer point should make progress closer to destination than origin
        if (haversineMeters(us.lat, us.lon, tLat, tLon) >= odDistM * 0.95) continue;

        if (useGraph) {
          const usIdx = stopIdxById.get(us.id);
          if (usIdx == null) continue;
          const sameStopCands = candsByStopIdx.get(usIdx) || [];
          for (const cand of sameStopCands) {
            considerTransferCandidate(cand, r2, r2Key, stops2, j, us, alight, 0);
          }
          const neighbors = transferGraph.adj[String(usIdx)] || [];
          for (const pair of neighbors) {
            const nbIdx = pair[0];
            const distM = pair[1];
            const nbCands = candsByStopIdx.get(nbIdx);
            if (!nbCands) continue;
            for (const cand of nbCands) {
              considerTransferCandidate(cand, r2, r2Key, stops2, j, us, alight, distM);
            }
          }
        } else {
          const cx = Math.floor(us.lon / CELL_DEG);
          const cy = Math.floor(us.lat / CELL_DEG);
          for (let dx = -1; dx <= 1; dx += 1) {
            for (let dy = -1; dy <= 1; dy += 1) {
              const bucket = grid.get(`${cx + dx},${cy + dy}`);
              if (!bucket) continue;
              for (const cand of bucket) {
                const txWalkM = haversineMeters(cand.transferStop1.lat, cand.transferStop1.lon, us.lat, us.lon);
                considerTransferCandidate(cand, r2, r2Key, stops2, j, us, alight, txWalkM);
              }
            }
          }
        }
      }
    }
  }

  const directSorted = [...directByKey.values()].sort(
    (a, b) => a.estTotalMin - b.estTotalMin || a.totalWalkM - b.totalWalkM
  );
  const transferSorted = [...transferByKey.values()].sort(
    (a, b) =>
      (b.modes.length > 1 ? 1 : 0) - (a.modes.length > 1 ? 1 : 0) ||
      a.estTotalMin - b.estTotalMin ||
      a.totalWalkM - b.totalWalkM
  );

  // Mix best direct options + top multi-modal/1-transfer options
  const combined = [...directSorted.slice(0, 4), ...transferSorted.slice(0, 4)];
  combined.sort((a, b) => a.estTotalMin + a.transfers * 5 - (b.estTotalMin + b.transfers * 5));

  return {
    itineraries: combined.slice(0, maxResults),
    originStopCount: originNear.length,
    destStopCount: destNear.length,
    searchRadiusUsedM: radiusUsed,
    departureWindow: winId,
  };
}
