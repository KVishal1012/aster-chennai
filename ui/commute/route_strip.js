/**
 * Live Route Strip & Bus Tracker model + renderer for Arugil V2.0.
 *
 * Builds an ordered linear stop-by-stop timeline for any Chennai route
 * (MTC, CMRL Metro, Suburban/MRTS), places live MTC GPS buses onto their
 * nearest stop along the corridor, computes inter-bus spacing, and flags
 * bunching pairs (<= 450 m apart on the same route).
 */

import { escapeHtml, formatDistanceM, formatRouteDisplayName, haversineMeters } from "../core/store.js";
import { tCommute } from "../core/i18n.js";
import { busMatchesRoute } from "./departures.js";
import { classifyMtcBusRoute, evaluateServiceHoursStatus } from "./commuter_helpers.js";

export const BUNCHING_THRESHOLD_M = 450;

/**
 * Build a pure data model for a route's live linear strip.
 */
export function buildRouteStripModel({
  route,
  stopsById,
  liveBuses = [],
  nowMs = Date.now(),
}) {
  if (!route) return null;

  // Resolve ordered stop objects
  let stopIds = Array.isArray(route.ordered_stops) ? route.ordered_stops : [];
  if (!stopIds.length && route.services && typeof route.services === "object") {
    const union = new Set();
    for (const sids of Object.values(route.services)) {
      for (const sid of sids || []) union.add(sid);
    }
    stopIds = [...union];
  }

  const stops = [];
  for (const sid of stopIds) {
    const s = stopsById instanceof Map ? stopsById.get(sid) : stopsById?.[sid];
    if (s) stops.push(s);
  }

  // Match live buses to this route and project onto nearest stop index
  const matchedBuses = [];
  for (const bus of liveBuses || []) {
    if (!busMatchesRoute(bus, route)) continue;
    let nearestIdx = 0;
    let nearestDistM = Infinity;
    for (let i = 0; i < stops.length; i += 1) {
      const d = haversineMeters(bus.lat, bus.lon, stops[i].lat, stops[i].lon);
      if (d < nearestDistM) {
        nearestDistM = d;
        nearestIdx = i;
      }
    }
    const stopEta =
      stops[nearestIdx] && bus.stopEtas ? bus.stopEtas[stops[nearestIdx].id] : null;
    const etaMin =
      stopEta && Number.isFinite(stopEta.etaTs)
        ? Math.max(0, Math.round((stopEta.etaTs * 1000 - nowMs) / 60000))
        : Number.isFinite(nearestDistM)
          ? Math.max(0, Math.round((nearestDistM / 1000 / 16) * 60))
          : null;

    matchedBuses.push({
      vehId: bus.vehId,
      routeId: bus.routeId,
      lat: bus.lat,
      lon: bus.lon,
      delayMin: bus.delayMin ?? null,
      etaIst: bus.etaIst || "",
      nearestStopIdx: nearestIdx,
      nearestStopId: stops[nearestIdx]?.id || "",
      nearestStopName: stops[nearestIdx]?.name || "",
      nearestDistM: Number.isFinite(nearestDistM) ? Math.round(nearestDistM) : null,
      etaMin,
      isBunched: false,
      gapToNextBusM: null,
    });
  }

  // Sort matched buses along the corridor by stop index
  matchedBuses.sort(
    (a, b) => a.nearestStopIdx - b.nearestStopIdx || (a.nearestDistM ?? 0) - (b.nearestDistM ?? 0)
  );

  // Detect bunching between consecutive buses on this route
  const bunchingPairs = [];
  for (let i = 0; i < matchedBuses.length - 1; i += 1) {
    const a = matchedBuses[i];
    const b = matchedBuses[i + 1];
    const gapM = Math.round(haversineMeters(a.lat, a.lon, b.lat, b.lon));
    a.gapToNextBusM = gapM;
    if (gapM <= BUNCHING_THRESHOLD_M) {
      a.isBunched = true;
      b.isBunched = true;
      bunchingPairs.push({
        busA: a.vehId,
        busB: b.vehId,
        gapM,
        nearStopName: a.nearestStopName,
      });
    }
  }

  // Group buses by nearest stop index for timeline rendering
  const busesByStopIdx = new Map();
  for (const bus of matchedBuses) {
    if (!busesByStopIdx.has(bus.nearestStopIdx)) {
      busesByStopIdx.set(bus.nearestStopIdx, []);
    }
    busesByStopIdx.get(bus.nearestStopIdx).push(bus);
  }

  const timeline = stops.map((stop, idx) => ({
    index: idx,
    stop,
    busesHere: busesByStopIdx.get(idx) || [],
  }));

  return {
    route,
    stops,
    timeline,
    matchedBuses,
    bunchingPairs,
    serviceStatus: evaluateServiceHoursStatus(route, nowMs, "now"),
    busClass: classifyMtcBusRoute(route),
  };
}

function formatDelayChip(delayMin, lang) {
  if (delayMin == null || !Number.isFinite(delayMin)) return "";
  if (delayMin >= 2) {
    return `<span class="strip-delay late">${escapeHtml(tCommute(lang, "stripDelayed", { min: delayMin }))}</span>`;
  }
  if (delayMin <= -2) {
    return `<span class="strip-delay early">${escapeHtml(tCommute(lang, "stripEarly", { min: Math.abs(delayMin) }))}</span>`;
  }
  return `<span class="strip-delay ontime">${escapeHtml(tCommute(lang, "stripOnTime"))}</span>`;
}

/**
 * Render the Live Route Strip HTML.
 */
export function renderRouteStripHtml(model, lang = "en") {
  if (!model || !model.route) {
    return `<p class="commute-empty">${escapeHtml(tCommute(lang, "stripNoRoute"))}</p>`;
  }

  const { route, timeline, matchedBuses, bunchingPairs } = model;
  const opBadge =
    route.operator === "CMRL_P1"
      ? `<span class="mode-pill metro">${escapeHtml(tCommute(lang, "modeMetro"))}</span>`
      : route.operator === "SRR"
        ? `<span class="mode-pill rail">${escapeHtml(tCommute(lang, "modeRail"))}</span>`
        : `<span class="mode-pill mtc">${escapeHtml(tCommute(lang, "modeMtc"))}</span>`;

  const statusBanner =
    matchedBuses.length > 0
      ? bunchingPairs.length > 0
        ? `<div class="strip-banner warn">⚠ ${escapeHtml(
            tCommute(lang, "stripBunchingAlert", { count: bunchingPairs.length })
          )}</div>`
        : `<div class="strip-banner ok">✓ ${escapeHtml(
            tCommute(lang, "stripHeadwayHealthy")
          )}</div>`
      : `<div class="strip-banner neutral">${escapeHtml(
          tCommute(lang, "stripNoLiveBuses")
        )}</div>`;

  const rowsHtml = timeline
    .map(({ index, stop, busesHere }) => {
      const isTerminal = index === 0 || index === timeline.length - 1;
      const busCardsHtml = busesHere
        .map((bus) => {
          const bunchedTag = bus.isBunched
            ? `<span class="strip-bunched-tag">${escapeHtml(tCommute(lang, "stripBunchedTag"))}</span>`
            : "";
          const gapNote =
            bus.gapToNextBusM != null
              ? `<span class="strip-gap">${escapeHtml(
                  tCommute(lang, "stripGapLabel", { dist: formatDistanceM(bus.gapToNextBusM, lang) })
                )}</span>`
              : "";
          const etaTxt =
            bus.etaMin === 0
              ? tCommute(lang, "stripDueNow")
              : bus.etaMin != null
                ? tCommute(lang, "stripEtaMin", { min: bus.etaMin })
                : "";
          return `<button type="button" class="strip-bus-pill${bus.isBunched ? " is-bunched" : ""}" data-strip-bus-lat="${bus.lat}" data-strip-bus-lon="${bus.lon}" data-strip-bus-id="${escapeHtml(bus.vehId)}">
            <span class="prov-badge live">${escapeHtml(tCommute(lang, "liveBadge"))}</span>
            <strong>🚌 ${escapeHtml(bus.vehId)}</strong>
            ${etaTxt ? `<span class="strip-eta">${escapeHtml(etaTxt)}</span>` : ""}
            ${formatDelayChip(bus.delayMin, lang)}
            ${bunchedTag}
            ${gapNote}
          </button>`;
        })
        .join("");

      return `<li class="strip-stop${isTerminal ? " terminal" : ""}${busesHere.length ? " has-bus" : ""}">
        <span class="strip-rail-dot" aria-hidden="true"></span>
        <div class="strip-stop-body">
          <button type="button" class="strip-stop-btn" data-strip-stop-id="${escapeHtml(stop.id)}" data-strip-lat="${stop.lat}" data-strip-lon="${stop.lon}">
            <span class="strip-stop-name">${escapeHtml(stop.name)}</span>
            <span class="strip-stop-seq">#${index + 1}</span>
          </button>
          ${busCardsHtml ? `<div class="strip-buses">${busCardsHtml}</div>` : ""}
        </div>
      </li>`;
    })
    .join("");

  const serviceStatus = model.serviceStatus || evaluateServiceHoursStatus(route, Date.now(), "now");
  const busClass = model.busClass || classifyMtcBusRoute(route);
  const servicePillHtml = serviceStatus?.spanLabel
    ? `<span class="service-hours-pill${serviceStatus.status === "ending_soon" ? " warn" : serviceStatus.status === "closed" ? " danger" : ""}">${escapeHtml(tCommute(lang, "serviceHoursLabel", { span: serviceStatus.spanLabel }))}</span>`
    : "";
  const nightPillHtml = serviceStatus?.isNightRoute
    ? `<span class="service-hours-pill night">${escapeHtml(tCommute(lang, "nightBadge"))}</span>`
    : "";
  const classPillHtml =
    busClass && busClass.showBadge
      ? `<span class="bus-class-tag ${escapeHtml(busClass.code)}">${escapeHtml(tCommute(lang, busClass.badgeKey))}</span>`
      : "";
  const metaPillsHtml =
    servicePillHtml || nightPillHtml || classPillHtml
      ? `<div class="strip-meta-pills">${servicePillHtml}${nightPillHtml}${classPillHtml}</div>`
      : "";

  return `<div class="strip-header-card">
    <div class="strip-title-row">
      ${opBadge}
      <h3>${escapeHtml(route.short_name || route.id)}</h3>
      ${route.corridor ? `<span class="strip-corridor">${escapeHtml(route.corridor)}</span>` : ""}
    </div>
    <p class="strip-route-name">${escapeHtml(formatRouteDisplayName(route.name || ""))}</p>
    ${metaPillsHtml}
    <div class="strip-meta-row">
      <span>${escapeHtml(tCommute(lang, "stripStopsCount", { count: timeline.length }))}</span>
      <span>·</span>
      <span>${escapeHtml(tCommute(lang, "stripScheduledTrips", { count: route.scheduled_trips || 0 }))}</span>
      <span>·</span>
      <span>${escapeHtml(tCommute(lang, "stripLiveBuses", { count: matchedBuses.length }))}</span>
    </div>
    ${statusBanner}
  </div>
  <ol class="strip-timeline">${rowsHtml}</ol>`;
}
