/**
 * Arugil V2.0 Commute Mode controller:
 * - Top-level mode switcher ("Commute" default | "Civic Equity")
 * - GPS-anchored / tap-to-pin "Near Me" multi-modal departure board
 * - Live Route Strip & Bus Tracker drawer
 * - Shared Leaflet map overlay (anchor pin, walk radius ring, nearby stops)
 */

import {
  createStore,
  escapeHtml,
  formatDistanceM,
  formatRouteDisplayName,
  haversineMeters,
} from "../core/store.js";
import { tCommute } from "../core/i18n.js";
import { searchPlacesAndStops, searchUnified } from "../core/search_index.js";
import {
  buildCatalogIndex,
  computeNearbyDepartures,
} from "./departures.js";
import {
  formatStopDirectionLabel,
  isNightClockIst,
  loadVetriPayanamPref,
  saveVetriPayanamPref,
} from "./commuter_helpers.js";
import {
  POPULAR_CHENNAI_TRIPS,
  planMultiModalTrip,
} from "./trip_planner.js";
import {
  findInterchangeNear,
  renderInterchangeGuideHtml,
} from "./interchange_guide.js";
import {
  getPushSupportStatus,
  subscribeToCommuteAlerts,
  unsubscribeFromCommuteAlerts,
} from "./push_client.js";
import {
  buildRouteStripModel,
  renderRouteStripHtml,
} from "./route_strip.js";
import {
  buildTripId,
  findCorridorAlertsNear,
  isRouteSaved,
  isStopSaved,
  isTripSaved,
  loadSavedCommutes,
  removeSavedTrip,
  setSavedStopTag,
  toggleSavedRoute,
  toggleSavedStop,
  toggleSavedTrip,
} from "./saved_commutes.js";
import {
  createWatchAlert,
  evaluateWatchAlert,
  triggerHapticAlert,
} from "./watch_alerts.js";
import {
  ROUTE_SIGNALS,
  STOP_SIGNALS,
  fetchLiveSignals,
  formatConsensusText,
  renderConsensusBadgesHtml,
  submitRiderSignal,
} from "../signals/signals_client.js";
import {
  buildAreaRiderSummary,
  buildWardRiderSummary,
  fetchCivicRollup,
  formatRiderMemoAddendum,
  renderWardRiderBadgeHtml,
} from "../signals/civic_rollup.js";

export const CHENNAI_QUICK_HUBS = [
  { id: "central", label: "Central", labelTa: "சென்ட்ரல்", lat: 13.0827, lon: 80.2707 },
  { id: "tnagar", label: "T. Nagar", labelTa: "தி. நகர்", lat: 13.0418, lon: 80.2341 },
  { id: "adyar", label: "Adyar", labelTa: "அடையாறு", lat: 13.0012, lon: 80.2565 },
  { id: "guindy", label: "Guindy", labelTa: "கிண்டி", lat: 13.0067, lon: 80.2206 },
  { id: "velachery", label: "Velachery", labelTa: "வேளச்சேரி", lat: 12.9791, lon: 80.2209 },
  { id: "cmbt", label: "Koyambedu", labelTa: "கோயம்பேடு", lat: 13.0694, lon: 80.2059 },
  { id: "annanagar", label: "Anna Nagar", labelTa: "அண்ணா நகர்", lat: 13.0850, lon: 80.2101 },
  { id: "omr", label: "OMR Sholinganallur", labelTa: "சோழிங்கநல்லூர்", lat: 12.9010, lon: 80.2279 },
  { id: "tambaram", label: "Tambaram", labelTa: "தாம்பரம்", lat: 12.9277, lon: 80.1191 },
  { id: "pallavaram", label: "Pallavaram", labelTa: "பல்லாவரம்", lat: 12.9675, lon: 80.1455 },
  { id: "avadi", label: "Avadi", labelTa: "ஆவடி", lat: 13.1155, lon: 80.1000 },
  { id: "poonamallee", label: "Poonamallee", labelTa: "பூந்தமல்லி", lat: 13.0509, lon: 80.0937 },
  { id: "kilambakkam", label: "Kilambakkam", labelTa: "கிளாம்பாக்கம்", lat: 12.8731, lon: 80.0795 },
  { id: "siruseri", label: "Siruseri", labelTa: "சிறுசேரி", lat: 12.8260, lon: 80.2255 },
  { id: "chengalpattu", label: "Chengalpattu", labelTa: "செங்கல்பட்டு", lat: 12.6970, lon: 79.9770 },
];

const ICONS = {
  search: `<svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="9" cy="9" r="6"/><path d="M13.5 13.5L17 17"/></svg>`,
  gps: `<svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="10" cy="10" r="3.2"/><path d="M10 2.5v2.3M10 15.2v2.3M2.5 10h2.3M15.2 10h2.3"/><circle cx="10" cy="10" r="6.2" stroke-opacity="0.45"/></svg>`,
  refresh: `<svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M16.2 8.2A6.5 6.5 0 0 0 5.1 5.6L3.5 7.2M3.8 11.8a6.5 6.5 0 0 0 11.1 2.6l1.6-1.6"/><path d="M3.5 3.8v3.4h3.4M16.5 16.2v-3.4h-3.4"/></svg>`,
  nearMe: `<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="10" cy="10" r="2.3"/><circle cx="10" cy="10" r="6.5" stroke-dasharray="2.5 2.5"/></svg>`,
  trip: `<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="5" cy="14.5" r="2.2"/><circle cx="15" cy="5.5" r="2.2"/><path d="M7.2 14.5h2.3a3 3 0 0 0 3-3V8.8a3 3 0 0 1 .3-1.1"/></svg>`,
  saved: `<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 3.2l2.1 4.3 4.7.7-3.4 3.3.8 4.7L10 14l-4.2 2.2.8-4.7-3.4-3.3 4.7-.7z"/></svg>`,
  walk: `<svg viewBox="0 0 20 20" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="4.2" r="1.5"/><path d="M8.2 17l1.6-4.8 2.2 1.8v3M7.5 11.2l1.8-3.4 3.2 1.2 1.8 2"/></svg>`,
  swap: `<svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.8 4v12M6.8 4L4.2 6.6M6.8 4l2.6 2.6M13.2 16V4M13.2 16l-2.6-2.6M13.2 16l2.6-2.6"/></svg>`,
  pinMap: `<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 17s5-4.4 5-8.5a5 5 0 1 0-10 0C5 12.6 10 17 10 17z"/><circle cx="10" cy="8.5" r="1.7"/></svg>`,
};

function renderJourneyBarHtml(it) {
  if (!it || !Array.isArray(it.legs)) return "";
  const segs = [];
  if (it.walkToBoard && it.walkToBoard.walkMin > 0) {
    segs.push({ cls: "walk", min: Math.max(1, it.walkToBoard.walkMin), label: `${it.walkToBoard.walkMin}m` });
  }
  it.legs.forEach((leg, legIdx) => {
    const modeCls = leg.operator === "CMRL_P1" ? "metro" : leg.operator === "SRR" ? "rail" : "mtc";
    segs.push({
      cls: modeCls,
      min: Math.max(2, leg.rideMin || 5),
      label: leg.routeShortName || "",
    });
    if (legIdx === 0 && it.transferWalk && it.transferWalk.walkMin > 0) {
      segs.push({ cls: "transfer", min: Math.max(1, it.transferWalk.walkMin), label: `${it.transferWalk.walkMin}m` });
    }
  });
  if (it.walkFromAlight && it.walkFromAlight.walkMin > 0) {
    segs.push({ cls: "walk", min: Math.max(1, it.walkFromAlight.walkMin), label: `${it.walkFromAlight.walkMin}m` });
  }
  if (!segs.length) return "";
  return `<div class="trip-journey-bar" aria-hidden="true">${segs
    .map(
      (seg) =>
        `<span class="journey-seg ${seg.cls}" style="flex-grow:${seg.min}" title="${escapeHtml(seg.label)}">${
          seg.cls === "walk" || seg.cls === "transfer" ? "" : `<span class="journey-seg-lbl">${escapeHtml(seg.label)}</span>`
        }</span>`
    )
    .join("")}</div>`;
}

export function initCommuteMode(bridge) {
  const {
    getMap,
    loadCatalog,
    loadLiveOps,
    getLiveOpsCache,
    getLang,
    setCivicTab,
    focusLivePoint,
    plotRouteStops,
    setWardLayerVisible,
    getLocalities,
    getWards,
    getOuterBodies,
    selectWardByNo,
  } = bridge;

  // Respect existing V1.0 deep links (?ward= or ?tab=table|live|transit|audit)
  const params = new URLSearchParams(window.location.search);
  const hasEquityDeepLink =
    params.has("ward") ||
    params.has("area") ||
    ["table", "live", "transit", "audit"].includes(params.get("tab") || "");
  const initialMode =
    params.get("mode") === "equity" || hasEquityDeepLink ? "equity" : "commute";

  // Parse shareable ?trip=fromLat,fromLon,toLat,toLon&from=...&to=...&tw=...
  let parsedTripFrom = {
    label: CHENNAI_QUICK_HUBS[0].label,
    labelTa: CHENNAI_QUICK_HUBS[0].labelTa,
    lat: CHENNAI_QUICK_HUBS[0].lat,
    lon: CHENNAI_QUICK_HUBS[0].lon,
  };
  let parsedTripTo = null;
  let initialSubView = params.get("sub") || "near_me";
  const rawTripParam = params.get("trip") || "";
  if (rawTripParam) {
    const parts = rawTripParam.split(",").map((x) => Number(x.trim()));
    if (parts.length === 4 && parts.every(Number.isFinite)) {
      const fromLbl = params.get("from") || `${parts[0].toFixed(4)}, ${parts[1].toFixed(4)}`;
      const toLbl = params.get("to") || `${parts[2].toFixed(4)}, ${parts[3].toFixed(4)}`;
      parsedTripFrom = { label: fromLbl, labelTa: fromLbl, lat: parts[0], lon: parts[1] };
      parsedTripTo = { label: toLbl, labelTa: toLbl, lat: parts[2], lon: parts[3] };
      initialSubView = "trip";
    }
  }
  const allowedTripWins = ["now", "weekday_am", "weekday_pm", "saturday_midday", "late_evening"];
  const initialTripWindow = allowedTripWins.includes(params.get("tw") || "") ? params.get("tw") : "now";
  if (!["near_me", "trip", "saved", "route_strip"].includes(initialSubView)) {
    initialSubView = "near_me";
  }

  const store = createStore({
    appMode: initialMode, // "commute" | "equity"
    subView: initialSubView, // "near_me" | "trip" | "saved" | "route_strip"
    anchorLat: CHENNAI_QUICK_HUBS[0].lat,
    anchorLon: CHENNAI_QUICK_HUBS[0].lon,
    anchorLabel: CHENNAI_QUICK_HUBS[0].label,
    radiusM: 800,
    modeFilter: "", // "" | "MTC" | "CMRL_P1" | "SRR"
    selectedRouteId: null,
    smartQuery: "",
    routeQuery: "",
    saved: loadSavedCommutes(),
    activeWatch: null,
    liveSignals: [],
    signalsOffline: false,
    signalToast: "",
    civicRollup: null,
    loading: false,
    locating: false,
    statusNote: "",
    catalog: null,
    catalogIndex: null,
    transferGraph: null,
    hubGuides: [],
    pushStatus: null,
    pushPeakWindow: "both",
    pushToast: "",
    liveFetchedAt: "",
    liveAvailable: true,
    collapsed: false,
    sheetDetent: "half", // mobile 3-detent bottom sheet: "peek" | "half" | "full"
    tripFrom: parsedTripFrom,
    tripTo: parsedTripTo,
    tripFromQuery: "",
    tripToQuery: "",
    tripActiveField: null,
    tripMapPickField: null,
    tripModeFilter: "",
    tripWindow: initialTripWindow,
    tripShareCopied: false,
    tripResult: null,
    selectedItineraryIdx: 0,
    vetriPayanam: loadVetriPayanamPref(),
    nightOnly: false,
  });

  let watchIntervalId = null;
  let lastPlottedItinKey = "";
  let lastTripSignalKey = "";

  function syncWatchPoller(watch) {
    if (watchIntervalId) {
      clearInterval(watchIntervalId);
      watchIntervalId = null;
    }
    if (watch) {
      watchIntervalId = setInterval(() => {
        if (store.getState().appMode === "commute" && store.getState().activeWatch) {
          ensureCommuteDataLoaded(true);
        }
      }, 20000);
    }
  }

  let commuteOverlay = null;
  let mapClickBound = false;

  const drawerEl = document.getElementById("commuteDrawer");
  const civicMain = document.getElementById("civicMain");
  const modeSwitchBtns = document.querySelectorAll("[data-app-mode]");
  const civicNav = document.querySelector(".civic-nav");
  const civicSidebar = document.getElementById("civicSidebar");
  const expandSidebarBtn = document.getElementById("expandSidebarBtn");
  const wardInspectorCard = document.getElementById("wardInspector");
  const mapCard = document.getElementById("auditStage");
  const tableStage = document.getElementById("tableStage");
  const liveStage = document.getElementById("liveStage");

  function lang() {
    return typeof getLang === "function" ? getLang() : "en";
  }

  function syncBodyMode(appMode) {
    const isCommute = appMode === "commute";
    document.body.classList.toggle("mode-commute", isCommute);
    document.body.classList.toggle("mode-equity", !isCommute);

    modeSwitchBtns.forEach((btn) => {
      const active = btn.dataset.appMode === appMode;
      btn.setAttribute("aria-pressed", String(active));
      const key = btn.dataset.appMode === "commute" ? "modeCommute" : "modeEquity";
      btn.textContent = tCommute(lang(), key);
    });

    if (drawerEl) drawerEl.hidden = !isCommute;
    if (civicNav) civicNav.hidden = isCommute;
    if (civicSidebar) civicSidebar.hidden = isCommute;
    if (expandSidebarBtn) expandSidebarBtn.hidden = isCommute || !document.getElementById("civicMain")?.classList.contains("sidebar-collapsed");
    if (wardInspectorCard && isCommute) wardInspectorCard.hidden = true;

    if (isCommute) {
      if (mapCard) mapCard.hidden = false;
      if (tableStage) tableStage.hidden = true;
      if (liveStage) liveStage.hidden = true;
      if (typeof setWardLayerVisible === "function") setWardLayerVisible(false);
      ensureCommuteDataLoaded();
      renderMapOverlay();
      const m = getMap();
      if (m) setTimeout(() => m.invalidateSize(), 80);
    } else {
      clearMapOverlay();
      if (civicMain) civicMain.classList.remove("commute-collapsed");
      if (typeof plotRouteStops === "function") plotRouteStops([]);
      if (typeof setWardLayerVisible === "function") setWardLayerVisible(true);
      if (typeof setCivicTab === "function") setCivicTab("audit");
      const m = getMap();
      if (m) setTimeout(() => m.invalidateSize(), 80);
    }
  }

  function clearMapOverlay() {
    const map = getMap();
    if (commuteOverlay && map) {
      map.removeLayer(commuteOverlay);
    }
    commuteOverlay = null;
  }

  function resolveNearestPlaceLabel(lat, lon) {
    const s = store.getState();
    let bestName = null;
    let bestTa = null;
    let bestD = 420;
    for (const loc of typeof getLocalities === "function" ? getLocalities() : []) {
      if (!Number.isFinite(Number(loc.lat)) || !Number.isFinite(Number(loc.lon))) continue;
      const d = haversineMeters(lat, lon, Number(loc.lat), Number(loc.lon));
      if (d < bestD) {
        bestD = d;
        bestName = loc.name || loc.label;
        bestTa = loc.name_local || bestName;
      }
    }
    for (const st of s.catalog?.stops || []) {
      const d = haversineMeters(lat, lon, Number(st.lat), Number(st.lon));
      if (d < bestD) {
        bestD = d;
        bestName = st.name;
        bestTa = st.name;
      }
    }
    if (bestName) return { label: bestName, labelTa: bestTa || bestName };
    const coordLbl = `Pinned (${lat.toFixed(4)}, ${lon.toFixed(4)})`;
    return { label: coordLbl, labelTa: coordLbl };
  }

  function bindMapClickOnce() {
    const map = getMap();
    if (!map || mapClickBound) return;
    mapClickBound = true;
    map.on("click", (e) => {
      const st = store.getState();
      if (st.appMode !== "commute") return;
      if (!e || !e.latlng) return;
      const lat = Number(e.latlng.lat.toFixed(5));
      const lon = Number(e.latlng.lng.toFixed(5));
      if (st.subView === "trip" && (st.tripMapPickField === "from" || st.tripMapPickField === "to")) {
        const resolved = resolveNearestPlaceLabel(lat, lon);
        const point = { lat, lon, label: resolved.label, labelTa: resolved.labelTa };
        if (st.tripMapPickField === "from") {
          recomputeTrip({ tripFrom: point, tripFromQuery: "", tripActiveField: null, tripMapPickField: null });
        } else {
          recomputeTrip({ tripTo: point, tripToQuery: "", tripActiveField: null, tripMapPickField: null });
        }
        return;
      }
      store.setState({
        anchorLat: lat,
        anchorLon: lon,
        anchorLabel: `${lat.toFixed(4)}, ${lon.toFixed(4)}`,
        subView: "near_me",
        tripMapPickField: null,
        statusNote: "",
      });
    });
  }

  function renderMapOverlay(nearbyStops = null) {
    const map = getMap();
    if (!map || typeof window.L === "undefined") return;
    bindMapClickOnce();
    clearMapOverlay();

    const s = store.getState();
    if (s.appMode !== "commute") return;

    const L = window.L;
    commuteOverlay = L.layerGroup();

    // Trip Planner itinerary map overlay
    if (s.subView === "trip" && s.tripResult && Array.isArray(s.tripResult.itineraries) && s.tripResult.itineraries.length) {
      const itin = s.tripResult.itineraries[s.selectedItineraryIdx] || s.tripResult.itineraries[0];
      const bounds = L.latLngBounds([]);
      const drawWalk = (w) => {
        if (!w || ![w.fromLat, w.fromLon, w.toLat, w.toLon].every(Number.isFinite)) return;
        const pts = [[w.fromLat, w.fromLon], [w.toLat, w.toLon]];
        L.polyline(pts, { color: "#94a3b8", weight: 3, dashArray: "5 6", opacity: 0.9 }).addTo(commuteOverlay);
        pts.forEach((p) => bounds.extend(p));
      };
      drawWalk(itin.walkToBoard);
      if (itin.transferWalk) drawWalk(itin.transferWalk);
      drawWalk(itin.walkFromAlight);

      for (const leg of itin.legs || []) {
        const col = leg.operator === "CMRL_P1" ? "#3b82f6" : leg.operator === "SRR" ? "#a855f7" : "#10b981";
        if (Array.isArray(leg.coords) && leg.coords.length >= 2) {
          L.polyline(leg.coords, { color: col, weight: 5, opacity: 0.92 })
            .bindTooltip(`${leg.routeShortName} · ${leg.boardStop.name} → ${leg.alightStop.name}`)
            .addTo(commuteOverlay);
          leg.coords.forEach((p) => bounds.extend(p));
        }
        if (leg.boardStop) {
          L.circleMarker([leg.boardStop.lat, leg.boardStop.lon], {
            radius: 6,
            color: "#ffffff",
            weight: 2,
            fillColor: col,
            fillOpacity: 1,
          }).bindTooltip(leg.boardStop.name).addTo(commuteOverlay);
        }
        if (leg.alightStop) {
          L.circleMarker([leg.alightStop.lat, leg.alightStop.lon], {
            radius: 6,
            color: "#ffffff",
            weight: 2,
            fillColor: col,
            fillOpacity: 1,
          }).bindTooltip(leg.alightStop.name).addTo(commuteOverlay);
        }
      }

      if (s.tripFrom) {
        const pA = [s.tripFrom.lat, s.tripFrom.lon];
        L.circleMarker(pA, { radius: 8, color: "#ffffff", weight: 2.5, fillColor: "#10b981", fillOpacity: 1 })
          .bindTooltip(`A: ${s.tripFrom.label}`).addTo(commuteOverlay);
        bounds.extend(pA);
      }
      if (s.tripTo) {
        const pB = [s.tripTo.lat, s.tripTo.lon];
        L.circleMarker(pB, { radius: 8, color: "#ffffff", weight: 2.5, fillColor: "#e11d48", fillOpacity: 1 })
          .bindTooltip(`B: ${s.tripTo.label}`).addTo(commuteOverlay);
        bounds.extend(pB);
      }
      commuteOverlay.addTo(map);
      const itinKey = `${itin.id}:${s.tripFrom?.lat},${s.tripFrom?.lon}->${s.tripTo?.lat},${s.tripTo?.lon}`;
      if (bounds.isValid() && lastPlottedItinKey !== itinKey) {
        lastPlottedItinKey = itinKey;
        map.fitBounds(bounds, { padding: [36, 36], maxZoom: 14 });
      }
      return;
    }

    lastPlottedItinKey = "";

    // Walk radius ring
    L.circle([s.anchorLat, s.anchorLon], {
      radius: s.radiusM,
      color: "#38bdf8",
      weight: 1.5,
      dashArray: "5 5",
      fillColor: "#38bdf8",
      fillOpacity: 0.08,
      interactive: false,
    }).addTo(commuteOverlay);

    // Anchor pin
    const matchedHub = CHENNAI_QUICK_HUBS.find(
      (h) => Math.abs(s.anchorLat - h.lat) < 0.002 && Math.abs(s.anchorLon - h.lon) < 0.002
    );
    const anchorTip = matchedHub ? (lang() === "ta" ? matchedHub.labelTa : matchedHub.label) : s.anchorLabel;
    L.circleMarker([s.anchorLat, s.anchorLon], {
      radius: 8,
      color: "#ffffff",
      weight: 2.5,
      fillColor: "#0284c7",
      fillOpacity: 1,
    })
      .bindTooltip(`${tCommute(lang(), "anchorLabel")} ${anchorTip}`, {
        direction: "top",
      })
      .addTo(commuteOverlay);

    // Nearby stop markers
    if (Array.isArray(nearbyStops)) {
      for (const item of nearbyStops) {
        const op = item.stop.operator;
        const color =
          op === "CMRL_P1" ? "#3b82f6" : op === "SRR" ? "#a855f7" : "#10b981";
        L.circleMarker([item.stop.lat, item.stop.lon], {
          radius: item.liveCount > 0 ? 7 : 5.5,
          color: "#0f172a",
          weight: 1.5,
          fillColor: color,
          fillOpacity: 0.95,
        })
          .bindPopup(
            `<strong>${escapeHtml(item.stop.name)}</strong><br/>` +
              `${escapeHtml(formatDistanceM(item.distanceM, lang()))} · ` +
              `${escapeHtml(tCommute(lang(), "walkEst", { min: item.walkMin }))}`
          )
          .addTo(commuteOverlay);
      }
    }

    commuteOverlay.addTo(map);
  }

  async function ensureCommuteDataLoaded(forceRefresh = false) {
    const s = store.getState();
    if (s.loading && !forceRefresh) return;
    store.setState({ loading: true });

    try {
      const catalog = s.catalog || (await loadCatalog());
      const catalogIndex = s.catalogIndex || buildCatalogIndex(catalog);
      let transferGraph = s.transferGraph;
      if (!transferGraph) {
        transferGraph = await fetch("./data-public/transfer_graph.json")
          .then((r) => (r.ok ? r.json() : null))
          .catch(() => null);
      }
      let hubGuides = s.hubGuides;
      if (!Array.isArray(hubGuides) || !hubGuides.length) {
        const hgRes = await fetch("./data-public/hub_interchanges.json")
          .then((r) => (r.ok ? r.json() : null))
          .catch(() => null);
        hubGuides = Array.isArray(hgRes?.hubs) ? hgRes.hubs : [];
      }
      let liveCache = getLiveOpsCache ? getLiveOpsCache() : null;
      if (forceRefresh || !liveCache || !liveCache.fetchedAt) {
        try {
          await loadLiveOps();
          liveCache = getLiveOpsCache ? getLiveOpsCache() : null;
        } catch (_) {
          // Graceful degradation: scheduled timetables still work
        }
      }
      store.setState({
        catalog,
        catalogIndex,
        transferGraph,
        hubGuides,
        liveFetchedAt: liveCache?.fetchedAt || "",
        liveAvailable: Boolean(liveCache && Array.isArray(liveCache.buses) && liveCache.buses.length > 0),
        loading: false,
      });
      if (store.getState().tripTo) {
        recomputeTrip({}, false);
      }
      // Fetch 30-day civic rollup lazily in background for Equity mode & memos
      if (!store.getState().civicRollup) {
        fetchCivicRollup(30).then((rollup) => {
          if (rollup) store.setState({ civicRollup: rollup });
        });
      }
    } catch (_) {
      store.setState({ loading: false });
    }
  }

  async function refreshSignalsForTargets(targetIds) {
    if (!Array.isArray(targetIds) || !targetIds.length) return;
    const res = await fetchLiveSignals(targetIds);
    store.setState({
      signalsOffline: Boolean(res.offline),
      liveSignals: res.available ? res.signals : store.getState().liveSignals,
    });
  }

  function resolveAreaIdForPoint(lat, lon) {
    if (!Number.isFinite(Number(lat)) || !Number.isFinite(Number(lon))) return null;
    const bodies = typeof getOuterBodies === "function" ? getOuterBodies() : [];
    let bestId = null;
    let bestDist = Infinity;
    for (const b of bodies || []) {
      const c = b?.centroid_wgs84;
      if (!Array.isArray(c) || c.length < 2) continue;
      const d = haversineMeters(Number(lat), Number(lon), Number(c[1]), Number(c[0]));
      if (d < bestDist && d <= 18000) {
        bestDist = d;
        bestId = b.id;
      }
    }
    return bestId;
  }

  async function handleSubmitSignal({ targetType, targetId, routeId, stopId, signalType, targetLat, targetLon }) {
    const s = store.getState();
    const refLat = Number.isFinite(Number(targetLat)) ? Number(targetLat) : s.anchorLat;
    const refLon = Number.isFinite(Number(targetLon)) ? Number(targetLon) : s.anchorLon;
    const areaId = resolveAreaIdForPoint(refLat, refLon);
    const res = await submitRiderSignal({
      targetType,
      targetId,
      routeId,
      stopId,
      areaId,
      signalType,
      targetLat,
      targetLon,
      userLat: s.anchorLat,
      userLon: s.anchorLon,
    });
    if (res.ok) {
      const merged = [
        ...s.liveSignals.filter((x) => x.targetId !== targetId),
        ...(res.signals || []),
      ];
      store.setState({
        liveSignals: merged,
        signalsOffline: false,
        signalToast: tCommute(lang(), "signalSubmitted"),
      });
      setTimeout(() => store.setState({ signalToast: "" }), 3200);
    } else if (res.offline) {
      store.setState({
        signalsOffline: true,
        signalToast: tCommute(lang(), "signalsOfflineNote"),
      });
    } else {
      store.setState({ signalToast: res.error || tCommute(lang(), "signalRateLimited") });
      setTimeout(() => store.setState({ signalToast: "" }), 3200);
    }
  }

  function handleGeolocate() {
    if (!navigator.geolocation) {
      store.setState({ statusNote: tCommute(lang(), "locationDenied") });
      return;
    }
    store.setState({ locating: true, statusNote: "" });
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const lat = Number(pos.coords.latitude.toFixed(5));
        const lon = Number(pos.coords.longitude.toFixed(5));
        store.setState({
          anchorLat: lat,
          anchorLon: lon,
          anchorLabel: lang() === "ta" ? "என் இடம் (GPS)" : "My Location (GPS)",
          locating: false,
          subView: "near_me",
        });
        const map = getMap();
        if (map) map.setView([lat, lon], Math.max(map.getZoom(), 14));
      },
      () => {
        store.setState({
          locating: false,
          statusNote: tCommute(lang(), "locationDenied"),
        });
      },
      { enableHighAccuracy: true, timeout: 8000, maximumAge: 30000 }
    );
  }

  function buildTripShareUrl(st) {
    const u = new URL(window.location.href);
    for (const k of ["tab", "window", "radius", "zone", "ward", "area", "compare"]) u.searchParams.delete(k);
    u.searchParams.set("mode", "commute");
    u.searchParams.set("sub", "trip");
    if (st.tripFrom && st.tripTo) {
      u.searchParams.set(
        "trip",
        `${Number(st.tripFrom.lat).toFixed(5)},${Number(st.tripFrom.lon).toFixed(5)},${Number(st.tripTo.lat).toFixed(5)},${Number(st.tripTo.lon).toFixed(5)}`
      );
      if (st.tripFrom.label) u.searchParams.set("from", st.tripFrom.label);
      if (st.tripTo.label) u.searchParams.set("to", st.tripTo.label);
    }
    if (st.tripWindow && st.tripWindow !== "now") u.searchParams.set("tw", st.tripWindow);
    else u.searchParams.delete("tw");
    return u.toString();
  }

  function recomputeTrip(patch = {}, resetSelection = true) {
    const prev = store.getState();
    const next = { ...prev, ...patch };
    if (!next.catalog || !next.tripFrom || !next.tripTo) {
      store.setState({ ...patch, tripResult: null, selectedItineraryIdx: 0 });
      return;
    }
    const liveCache = getLiveOpsCache ? getLiveOpsCache() : null;
    const liveBuses = Array.isArray(liveCache?.buses) ? liveCache.buses : [];
    const res = planMultiModalTrip({
      fromLat: next.tripFrom.lat,
      fromLon: next.tripFrom.lon,
      toLat: next.tripTo.lat,
      toLon: next.tripTo.lon,
      catalog: next.catalog,
      catalogIndex: next.catalogIndex,
      liveBuses,
      bottlenecks: Array.isArray(liveCache?.bottlenecks) ? liveCache.bottlenecks : [],
      alerts: Array.isArray(liveCache?.alerts) ? liveCache.alerts : [],
      liveSignals: Array.isArray(next.liveSignals) ? next.liveSignals : [],
      transferGraph: next.transferGraph || null,
      modeFilter: next.tripModeFilter || "",
      departureWindow: next.tripWindow || "now",
      vetriPayanam: Boolean(next.vetriPayanam),
    });
    store.setState({
      ...patch,
      tripResult: res,
      selectedItineraryIdx: resetSelection ? 0 : Math.min(next.selectedItineraryIdx || 0, Math.max(0, res.itineraries.length - 1)),
    });

    // Lazily fetch live rider signals once per distinct itinerary leg target set
    const targetIds = [
      ...new Set(
        res.itineraries.flatMap((it) =>
          (it.legs || []).flatMap((lg) => [lg.routeId, lg.boardStop?.id].filter(Boolean))
        )
      ),
    ].sort();
    const signalKey = targetIds.join(",");
    if (targetIds.length && signalKey !== lastTripSignalKey) {
      lastTripSignalKey = signalKey;
      fetchLiveSignals(targetIds).then((sigRes) => {
        if (!sigRes.available || !Array.isArray(sigRes.signals) || !sigRes.signals.length) return;
        const cur = store.getState();
        const existingMap = new Map(
          (cur.liveSignals || []).map((x) => [`${x.targetId}::${x.signalType}`, x])
        );
        for (const sig of sigRes.signals) {
          existingMap.set(`${sig.targetId}::${sig.signalType}`, sig);
        }
        const merged = [...existingMap.values()];
        const refreshed = planMultiModalTrip({
          fromLat: cur.tripFrom?.lat,
          fromLon: cur.tripFrom?.lon,
          toLat: cur.tripTo?.lat,
          toLon: cur.tripTo?.lon,
          catalog: cur.catalog,
          catalogIndex: cur.catalogIndex,
          liveBuses,
          bottlenecks: Array.isArray(liveCache?.bottlenecks) ? liveCache.bottlenecks : [],
          alerts: Array.isArray(liveCache?.alerts) ? liveCache.alerts : [],
          liveSignals: merged,
          transferGraph: cur.transferGraph || null,
          modeFilter: cur.tripModeFilter || "",
          departureWindow: cur.tripWindow || "now",
          vetriPayanam: Boolean(cur.vetriPayanam),
        });
        store.setState({
          liveSignals: merged,
          signalsOffline: false,
          tripResult: refreshed,
        });
      });
    }
  }

  function openRouteStrip(routeId) {
    const s = store.getState();
    if (!s.catalog) return;
    const route = s.catalog.routes.find((r) => r.id === routeId);
    if (!route) return;
    store.setState({
      subView: "route_strip",
      selectedRouteId: route.id,
      sheetDetent: s.sheetDetent === "peek" ? "half" : s.sheetDetent,
    });
    if (typeof plotRouteStops === "function" && Array.isArray(route.ordered_stops) && route.ordered_stops.length) {
      plotRouteStops(route.ordered_stops);
    }
    refreshSignalsForTargets([route.id]);
  }

  function renderDrawer() {
    if (!drawerEl) return;
    const s = store.getState();
    if (s.appMode !== "commute") return;

    const l = lang();
    const liveCache = getLiveOpsCache ? getLiveOpsCache() : null;
    const liveBuses = Array.isArray(liveCache?.buses) ? liveCache.buses : [];

    // Header & quick controls
    const hubsHtml = CHENNAI_QUICK_HUBS.map(
      (h) =>
        `<button type="button" class="hub-chip${
          Math.abs(s.anchorLat - h.lat) < 0.002 && Math.abs(s.anchorLon - h.lon) < 0.002
            ? " active"
            : ""
        }" data-hub-id="${h.id}">${escapeHtml(l === "ta" ? h.labelTa : h.label)}</button>`
    ).join("");

    let bodyHtml = "";
    let nearbyForMap = null;
    const saved = s.saved || { stops: [], routes: [], trips: [] };
    const savedTotal = saved.stops.length + saved.routes.length + (saved.trips?.length || 0);

    // Unified Smart Search bar + dropdown (routes, stops, Chennai nicknames/Tamil, wards)
    const smartHits =
      s.smartQuery.trim().length > 0
        ? searchUnified({
            query: s.smartQuery,
            catalog: s.catalog,
            localities: typeof getLocalities === "function" ? getLocalities() : [],
            wards: typeof getWards === "function" ? getWards() : [],
            limit: 8,
          })
        : [];
    const smartResultsHtml =
      s.smartQuery.trim().length > 0
        ? `<div class="smart-results" role="listbox">${
            smartHits.length
              ? smartHits
                  .map((hit) => {
                    const kindLabel =
                      hit.type === "route"
                        ? hit.operator === "CMRL_P1"
                          ? "METRO"
                          : hit.operator === "SRR"
                            ? "RAIL"
                            : "BUS"
                        : hit.type === "ward"
                          ? "WARD"
                          : hit.type === "stop"
                            ? "STOP"
                            : "PLACE";
                    return `<button type="button" class="smart-hit-btn" data-smart-type="${escapeHtml(hit.type)}" data-smart-id="${escapeHtml(hit.id)}" data-smart-lat="${hit.lat ?? ""}" data-smart-lon="${hit.lon ?? ""}" data-smart-title="${escapeHtml(hit.title)}" data-smart-ward="${hit.wardNo ?? ""}">
                      <span class="smart-kind ${escapeHtml(hit.type)}">${escapeHtml(kindLabel)}</span>
                      <span class="smart-hit-text"><strong>${escapeHtml(hit.title)}</strong><span>${escapeHtml(hit.subtitle || "")}</span></span>
                    </button>`;
                  })
                  .join("")
              : `<div class="smart-empty">${escapeHtml(tCommute(l, "noSearchMatches"))}</div>`
          }</div>`
        : "";

    const smartSearchBarHtml = `
      <div class="smart-search-wrap">
        <div class="search-pill-bar">
          <span class="search-leading-icon">${ICONS.search}</span>
          <input id="commuteSmartSearch" class="commute-search" type="search" value="${escapeHtml(s.smartQuery)}" placeholder="${escapeHtml(tCommute(l, "smartSearchPh"))}" autocomplete="off" />
          ${
            s.subView === "near_me"
              ? `<div class="search-pill-actions">
                  <button type="button" class="search-icon-btn${s.locating ? " is-busy" : ""}" id="commuteLocateBtn" title="${escapeHtml(tCommute(l, "useMyLocation"))}" aria-label="${escapeHtml(s.locating ? tCommute(l, "locating") : tCommute(l, "useMyLocation"))}">${ICONS.gps}</button>
                  <button type="button" class="search-icon-btn" id="commuteRefreshBtn" title="${escapeHtml(tCommute(l, "refreshBtn"))}" aria-label="${escapeHtml(tCommute(l, "refreshBtn"))}">${ICONS.refresh}</button>
                </div>`
              : ""
          }
        </div>
        ${smartResultsHtml}
      </div>
      <div class="commute-subtabs" role="tablist">
        <button type="button" data-commute-subtab="near_me" aria-pressed="${s.subView === "near_me"}">${ICONS.nearMe}<span>${escapeHtml(tCommute(l, "tabNearMe"))}</span></button>
        <button type="button" data-commute-subtab="trip" aria-pressed="${s.subView === "trip"}">${ICONS.trip}<span>${escapeHtml(tCommute(l, "tabTrip"))}</span></button>
        <button type="button" data-commute-subtab="saved" aria-pressed="${s.subView === "saved"}">${ICONS.saved}<span>${escapeHtml(tCommute(l, "tabSaved"))}${savedTotal ? ` (${savedTotal})` : ""}</span></button>
      </div>
    `;

    // Evaluate active In-App Watch Alert
    let watchBannerHtml = "";
    if (s.activeWatch && s.catalog) {
      const watchRoute = s.catalog.routes.find((r) => r.id === s.activeWatch.routeId);
      const watchStrip = watchRoute
        ? buildRouteStripModel({ route: watchRoute, stopsById: s.catalogIndex?.stopsById, liveBuses })
        : null;
      const evalRes = evaluateWatchAlert({ watch: s.activeWatch, routeStripModel: watchStrip });
      if (evalRes.triggered && !s.activeWatch.notified) {
        s.activeWatch.notified = true;
        triggerHapticAlert();
      }
      const watchText = evalRes.triggered
        ? tCommute(l, "watchBannerTriggered", {
            route: s.activeWatch.routeShortName,
            eta: evalRes.etaMin,
          })
        : tCommute(l, "watchBannerWaiting", {
            route: s.activeWatch.routeShortName,
            min: s.activeWatch.thresholdMin,
            eta: evalRes.etaMin != null ? `${evalRes.etaMin} min` : "—",
          });
      watchBannerHtml = `<div class="watch-banner${evalRes.triggered ? " triggered" : ""}" role="status">
        <span>${escapeHtml(watchText)}</span>
        <button type="button" class="brief-btn" id="dismissWatchBtn">${escapeHtml(tCommute(l, "watchStopBtn"))}</button>
      </div>`;
    }

    if (s.subView === "route_strip") {
      const route = s.catalog?.routes?.find((r) => r.id === s.selectedRouteId) || null;
      const stripModel = route
        ? buildRouteStripModel({
            route,
            stopsById: s.catalogIndex?.stopsById,
            liveBuses,
          })
        : null;

      // Quick route search suggestions
      const q = s.routeQuery.trim().toLowerCase();
      const matchingRoutes =
        q && s.catalog
          ? s.catalog.routes
              .filter((r) =>
                `${r.short_name} ${r.name} ${r.corridor || ""}`.toLowerCase().includes(q)
              )
              .slice(0, 8)
          : [];
      const suggestionsHtml = matchingRoutes.length
        ? `<div class="strip-suggestions">${matchingRoutes
            .map(
              (r) =>
                `<button type="button" class="strip-suggest-btn" data-open-route="${escapeHtml(r.id)}"><strong>${escapeHtml(
                  String(r.short_name || r.id).toUpperCase()
                )}</strong> <span>${escapeHtml(formatRouteDisplayName(r.name || r.corridor || ""))}</span></button>`
            )
            .join("")}</div>`
        : "";

      const routeSaved = route ? isRouteSaved(saved, route.id) : false;
      const isWatchingThis = Boolean(route && s.activeWatch && s.activeWatch.routeId === route.id);
      const stripActionsHtml = route
        ? `<div class="strip-actions-row">
            <button type="button" class="brief-btn${routeSaved ? " primary" : ""}" id="toggleSaveRouteBtn" data-route-id="${escapeHtml(route.id)}">${escapeHtml(
              tCommute(l, routeSaved ? "unpinRoute" : "pinRoute")
            )}</button>
            <button type="button" class="brief-btn${isWatchingThis ? " primary" : ""}" id="toggleWatchRouteBtn" data-route-id="${escapeHtml(route.id)}">${escapeHtml(
              tCommute(l, isWatchingThis ? "watchingRoute" : "watchRoute")
            )}</button>
          </div>`
        : "";

      const stripSignalRowHtml = route
        ? s.signalsOffline
          ? `<p class="signal-offline-note">${escapeHtml(tCommute(l, "signalsOfflineNote"))}</p>`
          : `<div class="signal-bar">
              <span class="signal-bar-label">${escapeHtml(tCommute(l, "reportRouteLabel"))}</span>
              <div class="signal-pills">${ROUTE_SIGNALS.map(
                (sig) =>
                  `<button type="button" class="signal-pill-btn" data-sig-type="route" data-sig-target="${escapeHtml(route.id)}" data-sig-route="${escapeHtml(route.short_name || route.id)}" data-sig-id="${sig.id}">${sig.icon} ${escapeHtml(l === "ta" ? sig.ta : sig.en)}</button>`
              ).join("")}</div>
              ${renderConsensusBadgesHtml(s.liveSignals, route.id, l)}
            </div>`
        : "";

      bodyHtml = `
        ${watchBannerHtml}
        ${s.signalToast ? `<div class="signal-toast" role="status">${escapeHtml(s.signalToast)}</div>` : ""}
        <div class="strip-nav-row">
          <button type="button" class="brief-btn" id="stripBackBtn">${escapeHtml(tCommute(l, "stripBack"))}</button>
          <input id="stripRouteSearch" class="commute-search" type="search" value="${escapeHtml(s.routeQuery)}" placeholder="${escapeHtml(tCommute(l, "stripSearchPh"))}" />
        </div>
        ${stripActionsHtml}
        ${stripSignalRowHtml}
        ${suggestionsHtml}
        <div class="strip-content">${renderRouteStripHtml(stripModel, l)}</div>
      `;
    } else if (s.subView === "trip") {
      const fromText = s.tripActiveField === "from"
        ? s.tripFromQuery
        : s.tripFrom
          ? (l === "ta" && s.tripFrom.labelTa ? s.tripFrom.labelTa : s.tripFrom.label)
          : "";
      const toText = s.tripActiveField === "to"
        ? s.tripToQuery
        : s.tripTo
          ? (l === "ta" && s.tripTo.labelTa ? s.tripTo.labelTa : s.tripTo.label)
          : "";
      const activeQ = s.tripActiveField === "from" ? s.tripFromQuery : s.tripActiveField === "to" ? s.tripToQuery : "";
      const tripHits =
        s.tripActiveField && activeQ.trim().length > 0
          ? searchPlacesAndStops({
              query: activeQ,
              catalog: s.catalog,
              localities: typeof getLocalities === "function" ? getLocalities() : [],
              limit: 7,
            })
          : [];
      const tripSuggestHtml =
        s.tripActiveField && activeQ.trim().length > 0
          ? `<div class="smart-results trip-results" role="listbox">${
              tripHits.length
                ? tripHits
                    .map((hit) => {
                      const kind = hit.type === "stop" ? (hit.operator === "CMRL_P1" ? "METRO" : hit.operator === "SRR" ? "RAIL" : "STOP") : "PLACE";
                      return `<button type="button" class="smart-hit-btn" data-trip-pick="${escapeHtml(s.tripActiveField)}" data-trip-lat="${hit.lat}" data-trip-lon="${hit.lon}" data-trip-label="${escapeHtml(hit.title)}" data-trip-ta="${escapeHtml(hit.subtitle || "")}">
                        <span class="smart-kind ${escapeHtml(hit.type)}">${escapeHtml(kind)}</span>
                        <span class="smart-hit-text"><strong>${escapeHtml(hit.title)}</strong><span>${escapeHtml(hit.subtitle || "")}</span></span>
                      </button>`;
                    })
                    .join("")
                : `<div class="smart-empty">${escapeHtml(tCommute(l, "noSearchMatches"))}</div>`
            }</div>`
          : "";

      const savedHomeStop = (saved.stops || []).find((st) => st.tag === "home");
      const savedWorkStop = (saved.stops || []).find((st) => st.tag === "work");
      const savedQuickChips = [
        savedHomeStop
          ? `<button type="button" class="hub-chip trip-saved-chip" data-trip-saved-dest="home">${escapeHtml(tCommute(l, "tripQuickHome"))} · ${escapeHtml(savedHomeStop.name)}</button>`
          : "",
        savedWorkStop
          ? `<button type="button" class="hub-chip trip-saved-chip" data-trip-saved-dest="work">${escapeHtml(tCommute(l, "tripQuickWork"))} · ${escapeHtml(savedWorkStop.name)}</button>`
          : "",
      ]
        .filter(Boolean)
        .join("");

      const popularHtml = savedQuickChips + POPULAR_CHENNAI_TRIPS.map(
        (pt) => `<button type="button" class="hub-chip trip-preset-chip" data-trip-preset="${escapeHtml(pt.id)}">${escapeHtml(l === "ta" ? pt.labelTa : pt.label)}</button>`
      ).join("");

      const modeBadgeForOp = (op) =>
        op === "CMRL_P1"
          ? `<span class="mode-pill metro">${escapeHtml(tCommute(l, "modeMetro"))}</span>`
          : op === "SRR"
            ? `<span class="mode-pill rail">${escapeHtml(tCommute(l, "modeRail"))}</span>`
            : `<span class="mode-pill mtc">${escapeHtml(tCommute(l, "modeMtc"))}</span>`;

      let resultsHtml = "";
      if (!s.tripTo) {
        resultsHtml = `<div class="saved-empty-card"><strong>${escapeHtml(tCommute(l, "tripTitle"))}</strong><p>${escapeHtml(tCommute(l, "tripEmptyPrompt"))}</p></div>`;
      } else if (s.tripResult?.samePoint) {
        resultsHtml = `<p class="commute-empty">${escapeHtml(tCommute(l, "tripSamePoint"))}</p>`;
      } else if (!s.tripResult || !s.tripResult.itineraries?.length) {
        const rUsed = s.tripResult?.searchRadiusUsedM || 900;
        resultsHtml = `<p class="commute-empty">${escapeHtml(tCommute(l, "tripNoRoutes", { radius: formatDistanceM(rUsed, l) }))}</p>`;
      } else {
        resultsHtml = s.tripResult.itineraries
          .map((it, idx) => {
            const active = idx === (s.selectedItineraryIdx || 0);
            const badges = it.modes.map(modeBadgeForOp).join(" ");
            const txTag = it.transfers === 0
              ? `<span class="trip-tx-badge direct">${escapeHtml(tCommute(l, "tripDirectBadge"))}</span>`
              : `<span class="trip-tx-badge">${escapeHtml(tCommute(l, "tripTransferBadge"))}</span>`;

            const legsHtml = it.legs
              .map((leg, legIdx) => {
                const isLive = leg.provenance === "LIVE_GPS";
                const prov = `<span class="prov-badge ${isLive ? "live" : "sched"}">${escapeHtml(tCommute(l, isLive ? "liveBadge" : "scheduledBadge"))}</span>`;
                const waitTxt = isLive && leg.etaMin != null
                  ? (leg.etaMin === 0 ? tCommute(l, "stripDueNow") : tCommute(l, "stripEtaMin", { min: leg.etaMin }))
                  : leg.headwayMin
                    ? tCommute(l, "stripEveryMin", { min: leg.headwayMin })
                    : tCommute(l, "scheduledBadge");
                const metaTxt = tCommute(l, "tripRideMeta", {
                  stops: leg.stopCount,
                  min: leg.rideMin,
                  wait: waitTxt,
                });
                const fareHtml = leg.fareInr?.label
                  ? `<span class="trip-fare-pill" title="${escapeHtml(leg.fareInr.note || "")}">${escapeHtml(leg.fareInr.label)}</span>`
                  : "";
                const txHubGuide =
                  legIdx === 0 && it.transferWalk
                    ? findInterchangeNear({
                        lat: it.transferWalk.fromLat,
                        lon: it.transferWalk.fromLon,
                        hubGuides: s.hubGuides,
                      })
                    : null;
                const txNote = legIdx === 0 && it.transferWalk
                  ? `<div class="trip-tx-hint">⇄ ${escapeHtml(
                      tCommute(l, "tripTransferHint", {
                        walk: formatDistanceM(it.transferWalk.distanceM, l),
                        fromStop: it.transferWalk.fromStopName,
                        toStop: it.transferWalk.toStopName,
                      })
                    )}</div>${txHubGuide ? renderInterchangeGuideHtml(txHubGuide, l, true) : ""}`
                  : "";
                const legWarningsHtml = Array.isArray(leg.warnings) && leg.warnings.length
                  ? `<div class="trip-warnings" aria-label="${escapeHtml(tCommute(l, "tripWarningsTitle"))}">${leg.warnings
                      .map((w) => {
                        if (w.type === "bottleneck") {
                          return `<span class="trip-warn-pill danger">${escapeHtml(tCommute(l, "tripWarnBottleneck", { from: w.fromStop, speed: w.speedNow }))}</span>`;
                        }
                        if (w.type === "police_alert") {
                          return `<span class="trip-warn-pill warn">${escapeHtml(tCommute(l, "tripWarnPolice", { place: w.place }))}</span>`;
                        }
                        if (w.type === "bunching") {
                          return `<span class="trip-warn-pill warn">${escapeHtml(tCommute(l, "tripWarnBunching", { count: w.count }))}</span>`;
                        }
                        if (w.type === "metro_closed") {
                          return `<span class="trip-warn-pill danger">${escapeHtml(tCommute(l, "tripWarnMetroClosed"))}</span>`;
                        }
                        if (w.type === "ending_soon") {
                          return `<span class="trip-warn-pill warn">${escapeHtml(tCommute(l, "lastServiceWarn", { time: w.lastTimeLabel || "" }))}</span>`;
                        }
                        if (w.type === "service_closed") {
                          return `<span class="trip-warn-pill danger">${escapeHtml(tCommute(l, "serviceEndedWarn"))}</span>`;
                        }
                        if (w.type === "rider_signal") {
                          return `<span class="trip-warn-pill rider"><span class="prov-badge rider">RIDER</span> ${escapeHtml(formatConsensusText(w, l))}</span>`;
                        }
                        return "";
                      })
                      .filter(Boolean)
                      .join("")}</div>`
                  : "";
                const legModeCls = leg.operator === "CMRL_P1" ? "metro" : leg.operator === "SRR" ? "rail" : "mtc";
                const legBusClassHtml =
                  leg.busClass && leg.busClass.showBadge
                    ? `<span class="bus-class-tag ${escapeHtml(leg.busClass.code)}">${escapeHtml(tCommute(l, leg.busClass.badgeKey))}</span>`
                    : "";
                const legProv = `<span class="prov-badge ${isLive ? "live" : "sched"}">${isLive ? `<span class="live-dot" aria-hidden="true"></span>` : ""}${escapeHtml(tCommute(l, isLive ? "liveBadge" : "scheduledBadge"))}</span>`;
                return `<div class="trip-leg">
                  <div class="trip-leg-head">
                    <span class="route-shield ${legModeCls}">${escapeHtml(leg.routeShortName)}</span>
                    ${modeBadgeForOp(leg.operator)}
                    ${legBusClassHtml}
                    ${legProv}
                    ${fareHtml}
                    <button type="button" class="brief-btn trip-strip-btn" data-open-route="${escapeHtml(leg.routeId)}">${escapeHtml(tCommute(l, "tripOpenStrip"))}</button>
                  </div>
                  <div class="trip-leg-stops">${escapeHtml(leg.boardStop.name)} → ${escapeHtml(leg.alightStop.name)}</div>
                  <div class="trip-leg-meta">${escapeHtml(metaTxt)}</div>
                  ${legWarningsHtml}
                </div>${txNote}`;
              })
              .join("");

            const walkFirst = it.walkToBoard
              ? `<div class="trip-walk-line">${ICONS.walk}<span>${escapeHtml(tCommute(l, "tripWalkMin", { min: it.walkToBoard.walkMin, dist: formatDistanceM(it.walkToBoard.distanceM, l) }))}${it.disclosures?.longWalkStart ? ` <span class="trip-long-walk-note">${escapeHtml(tCommute(l, "tripWarnLongWalk"))}</span>` : ""}</span></div>`
              : "";
            const walkLast = it.walkFromAlight
              ? `<div class="trip-walk-line">${ICONS.walk}<span>${escapeHtml(tCommute(l, "tripWalkMin", { min: it.walkFromAlight.walkMin, dist: formatDistanceM(it.walkFromAlight.distanceM, l) }))}${it.disclosures?.longWalkEnd ? ` <span class="trip-long-walk-note">${escapeHtml(tCommute(l, "tripWarnLongWalk"))}</span>` : ""}</span></div>`
              : "";
            const totalFareHtml = it.estFareInr?.label
              ? `<span class="trip-fare-total" title="${escapeHtml(tCommute(l, "tripFareEst"))}">${escapeHtml(it.estFareInr.label)}</span>`
              : "";

            return `<article class="stop-card trip-card${active ? " active" : ""}" data-select-itin="${idx}">
              <div class="trip-card-head">
                <div class="trip-card-modes">${badges} ${txTag}</div>
                <div class="trip-card-summary">${totalFareHtml}<strong class="trip-total-min">~${it.estTotalMin} ${l === "ta" ? "நிமி" : "min"}</strong></div>
              </div>
              ${renderJourneyBarHtml(it)}
              ${walkFirst}
              ${legsHtml}
              ${walkLast}
            </article>`;
          })
          .join("");
      }

      const curTripId = s.tripFrom && s.tripTo ? buildTripId(s.tripFrom, s.tripTo) : "";
      const tripSavedNow = curTripId ? isTripSaved(saved, curTripId) : false;
      const tripActionsHtml = s.tripFrom && s.tripTo
        ? `<div class="trip-actions-row">
            <button type="button" class="brief-btn" id="tripShareBtn">${escapeHtml(tCommute(l, s.tripShareCopied ? "tripShareCopied" : "tripShareBtn"))}</button>
            <button type="button" class="brief-btn${tripSavedNow ? " primary" : ""}" id="tripSaveBtn">${escapeHtml(tCommute(l, tripSavedNow ? "tripSavedBtn" : "tripSaveBtn"))}</button>
          </div>`
        : "";
      const pickBannerHtml = s.tripMapPickField
        ? `<div class="trip-pick-banner" role="status">${escapeHtml(tCommute(l, s.tripMapPickField === "from" ? "tripPickingA" : "tripPickingB"))}</div>`
        : "";

      bodyHtml = `
        <div class="commute-subtabs" role="tablist">
          <button type="button" data-commute-subtab="near_me" aria-pressed="false">${ICONS.nearMe}<span>${escapeHtml(tCommute(l, "tabNearMe"))}</span></button>
          <button type="button" data-commute-subtab="trip" aria-pressed="true">${ICONS.trip}<span>${escapeHtml(tCommute(l, "tabTrip"))}</span></button>
          <button type="button" data-commute-subtab="saved" aria-pressed="false">${ICONS.saved}<span>${escapeHtml(tCommute(l, "tabSaved"))}${savedTotal ? ` (${savedTotal})` : ""}</span></button>
        </div>
        <div class="trip-od-card">
          <div class="trip-od-grid">
            <div class="trip-od-rail" aria-hidden="true">
              <span class="trip-rail-dot from"></span>
              <span class="trip-rail-line"></span>
              <span class="trip-rail-dot to"></span>
            </div>
            <div class="trip-od-fields">
              <div class="trip-input-row">
                <input id="tripFromInput" class="commute-search" type="search" value="${escapeHtml(fromText)}" placeholder="${escapeHtml(tCommute(l, "tripFromPh"))}" autocomplete="off" />
                <button type="button" class="brief-btn trip-pick-btn${s.tripMapPickField === "from" ? " primary" : ""}" data-trip-map-pick="from" title="${escapeHtml(tCommute(l, "tripPickA"))}" aria-pressed="${s.tripMapPickField === "from"}">${ICONS.pinMap}</button>
                <button type="button" class="brief-btn trip-gps-btn" id="tripUseGpsBtn" title="${escapeHtml(tCommute(l, "tripUseGps"))}" aria-label="${escapeHtml(tCommute(l, "tripUseGps"))}">${ICONS.gps}</button>
              </div>
              <div class="trip-input-row">
                <input id="tripToInput" class="commute-search" type="search" value="${escapeHtml(toText)}" placeholder="${escapeHtml(tCommute(l, "tripToPh"))}" autocomplete="off" />
                <button type="button" class="brief-btn trip-pick-btn${s.tripMapPickField === "to" ? " primary" : ""}" data-trip-map-pick="to" title="${escapeHtml(tCommute(l, "tripPickB"))}" aria-pressed="${s.tripMapPickField === "to"}">${ICONS.pinMap}</button>
                <button type="button" class="brief-btn trip-swap-btn" id="tripSwapBtn" title="${escapeHtml(tCommute(l, "tripSwap"))}" aria-label="${escapeHtml(tCommute(l, "tripSwap"))}">${ICONS.swap}</button>
              </div>
            </div>
          </div>
          ${pickBannerHtml}
          ${tripSuggestHtml}
        </div>
        <div class="commute-hubs" aria-label="${escapeHtml(tCommute(l, "tripPopularLabel"))}">${popularHtml}</div>
        <div class="trip-controls-row">
          <div class="commute-mode-filters" role="group">
            <button type="button" data-trip-mode="" aria-pressed="${s.tripModeFilter === ""}">${escapeHtml(tCommute(l, "modeAll"))}</button>
            <button type="button" data-trip-mode="MTC" aria-pressed="${s.tripModeFilter === "MTC"}">${escapeHtml(tCommute(l, "modeMtc"))}</button>
            <button type="button" data-trip-mode="CMRL_P1" aria-pressed="${s.tripModeFilter === "CMRL_P1"}">${escapeHtml(tCommute(l, "modeMetro"))}</button>
            <button type="button" data-trip-mode="SRR" aria-pressed="${s.tripModeFilter === "SRR"}">${escapeHtml(tCommute(l, "modeRail"))}</button>
          </div>
          <div class="trip-win-vetri-row">
            <select id="tripWindowSelect" class="trip-window-select" aria-label="Departure time window">
              <option value="now"${s.tripWindow === "now" ? " selected" : ""}>${escapeHtml(tCommute(l, "tripWinNow"))}</option>
              <option value="weekday_am"${s.tripWindow === "weekday_am" ? " selected" : ""}>${escapeHtml(tCommute(l, "tripWinAm"))}</option>
              <option value="weekday_pm"${s.tripWindow === "weekday_pm" ? " selected" : ""}>${escapeHtml(tCommute(l, "tripWinPm"))}</option>
              <option value="saturday_midday"${s.tripWindow === "saturday_midday" ? " selected" : ""}>${escapeHtml(tCommute(l, "tripWinSat"))}</option>
              <option value="late_evening"${s.tripWindow === "late_evening" ? " selected" : ""}>${escapeHtml(tCommute(l, "tripWinEve"))}</option>
              <option value="night"${s.tripWindow === "night" ? " selected" : ""}>${escapeHtml(tCommute(l, "tripWinNight"))}</option>
            </select>
            <button type="button" class="vetri-toggle-btn" id="tripVetriToggle" aria-pressed="${Boolean(s.vetriPayanam)}">${escapeHtml(tCommute(l, "vetriToggleLabel"))}</button>
          </div>
          ${s.vetriPayanam ? `<p class="vetri-disclosure-note">${escapeHtml(tCommute(l, "vetriDisclosure"))}</p>` : ""}
        </div>
        ${tripActionsHtml}
        <div class="commute-stops-list">${resultsHtml}</div>
        <p class="commute-footnote">${escapeHtml(tCommute(l, "tripNote"))} ${escapeHtml(tCommute(l, "tripFareNote"))}</p>
      `;
    } else if (s.subView === "saved") {
      const alerts = Array.isArray(liveCache?.alerts) ? liveCache.alerts : [];
      const bottlenecks = Array.isArray(liveCache?.bottlenecks) ? liveCache.bottlenecks : [];

      const savedStopsHtml = saved.stops.length
        ? `<h3 class="saved-section-title">${escapeHtml(tCommute(l, "savedStopsHeading"))}</h3>` +
          saved.stops
            .map((st) => {
              const nearStop = s.catalog
                ? computeNearbyDepartures({
                    lat: st.lat,
                    lon: st.lon,
                    radiusM: 120,
                    catalog: s.catalog,
                    catalogIndex: s.catalogIndex,
                    liveBuses,
                    maxStops: 1,
                    maxDeparturesPerStop: 3,
                  }).stops[0]
                : null;
              const corr = findCorridorAlertsNear({
                lat: st.lat,
                lon: st.lon,
                alerts,
                bottlenecks,
              });
              const alertBadges = [
                corr.alerts.length
                  ? `<span class="corridor-badge warn">${escapeHtml(tCommute(l, "corridorAlertBadge", { count: corr.alerts.length }))}</span>`
                  : "",
                corr.bottlenecks.length
                  ? `<span class="corridor-badge slow">${escapeHtml(tCommute(l, "corridorSlowBadge", { speed: corr.bottlenecks[0].speedNow }))}</span>`
                  : "",
              ]
                .filter(Boolean)
                .join("");

              const depsMini = nearStop && nearStop.departures.length
                ? nearStop.departures
                    .map((dep) => {
                      const isLive = dep.provenance === "LIVE_GPS";
                      return `<button type="button" class="dep-row dep-row-btn" data-open-route="${escapeHtml(dep.routeId)}">
                        <div class="dep-left">
                          <span class="dep-route-code">${escapeHtml(dep.routeShortName)}</span>
                          <span class="prov-badge ${isLive ? "live" : "sched"}">${escapeHtml(
                            tCommute(l, isLive ? "liveBadge" : "scheduledBadge")
                          )}</span>
                        </div>
                        <div class="dep-right">
                          <span class="dep-eta ${isLive ? "live" : "sched"}">${escapeHtml(
                            isLive
                              ? dep.etaMin === 0
                                ? tCommute(l, "stripDueNow")
                                : tCommute(l, "stripEtaMin", { min: dep.etaMin })
                              : dep.headwayMin
                                ? tCommute(l, "stripEveryMin", { min: dep.headwayMin })
                                : "—"
                          )}</span>
                          <span class="dep-chevron">›</span>
                        </div>
                      </button>`;
                    })
                    .join("")
                : "";

              return `<article class="stop-card saved-card">
                <div class="stop-card-head">
                  <strong>${escapeHtml(st.name)}</strong>
                  <div class="saved-card-actions">
                    <button type="button" class="brief-btn" data-jump-saved-lat="${st.lat}" data-jump-saved-lon="${st.lon}" data-jump-saved-name="${escapeHtml(st.name)}">${escapeHtml(tCommute(l, "openOnMap"))}</button>
                    <button type="button" class="pin-btn pinned" data-unpin-stop="${escapeHtml(st.stopId)}" aria-label="Remove saved stop">★</button>
                  </div>
                </div>
                <div class="saved-tags-row">
                  ${["home", "work", "pinned"]
                    .map(
                      (tg) =>
                        `<button type="button" class="tag-chip${st.tag === tg ? " active" : ""}" data-set-stop-tag="${escapeHtml(st.stopId)}" data-tag-val="${tg}">${escapeHtml(
                          tCommute(l, tg === "home" ? "tagHome" : tg === "work" ? "tagWork" : "tagPinned")
                        )}</button>`
                    )
                    .join("")}
                </div>
                ${alertBadges ? `<div class="corridor-badges">${alertBadges}</div>` : ""}
                ${depsMini ? `<div class="dep-list">${depsMini}</div>` : ""}
              </article>`;
            })
            .join("")
        : "";

      const savedRoutesHtml = saved.routes.length
        ? `<h3 class="saved-section-title">${escapeHtml(tCommute(l, "savedRoutesHeading"))}</h3>` +
          saved.routes
            .map((rt) => {
              const fullRoute = s.catalog?.routes?.find((r) => r.id === rt.routeId);
              const strip = fullRoute
                ? buildRouteStripModel({ route: fullRoute, stopsById: s.catalogIndex?.stopsById, liveBuses })
                : null;
              const liveCnt = strip ? strip.matchedBuses.length : 0;
              const bunchedCnt = strip ? strip.bunchingPairs.length : 0;
              const rtModeCls = fullRoute?.operator === "CMRL_P1" ? "metro" : fullRoute?.operator === "SRR" ? "rail" : "mtc";
              return `<div class="saved-route-card">
                <button type="button" class="dep-row dep-row-btn" data-open-route="${escapeHtml(rt.routeId)}">
                  <div class="dep-left">
                    <span class="route-shield ${rtModeCls}">${escapeHtml(rt.shortName)}</span>
                    <span class="dep-route-sub">${escapeHtml(formatRouteDisplayName(rt.name))}</span>
                  </div>
                  <div class="dep-right">
                    <span class="prov-badge ${liveCnt > 0 ? "live" : "sched"}">${liveCnt > 0 ? `<span class="live-dot" aria-hidden="true"></span>` : ""}${liveCnt} live</span>
                    ${bunchedCnt ? `<span class="strip-bunched-tag">⚠</span>` : ""}
                    <span class="dep-chevron">›</span>
                  </div>
                </button>
              </div>`;
            })
            .join("")
        : "";

      const savedTripsHtml = saved.trips && saved.trips.length
        ? `<h3 class="saved-section-title">${escapeHtml(tCommute(l, "savedTripsHeading"))}</h3>` +
          saved.trips
            .map((tr) => {
              const fLbl = l === "ta" && tr.fromLabelTa ? tr.fromLabelTa : tr.fromLabel;
              const tLbl = l === "ta" && tr.toLabelTa ? tr.toLabelTa : tr.toLabel;
              return `<article class="stop-card saved-card">
                <div class="stop-card-head">
                  <strong>${escapeHtml(fLbl)} → ${escapeHtml(tLbl)}</strong>
                  <button type="button" class="pin-btn pinned" data-unpin-trip="${escapeHtml(tr.id)}" aria-label="Remove saved trip">★</button>
                </div>
                <div class="saved-card-actions">
                  <button type="button" class="brief-btn primary" data-plan-saved-trip="${escapeHtml(tr.id)}">${escapeHtml(tCommute(l, "savedTripPlan"))}</button>
                  <button type="button" class="brief-btn" data-rev-saved-trip="${escapeHtml(tr.id)}">${escapeHtml(tCommute(l, "savedTripReverse"))}</button>
                </div>
              </article>`;
            })
            .join("")
        : "";

      const emptySavedHtml =
        !saved.stops.length && !saved.routes.length && !(saved.trips && saved.trips.length)
          ? `<div class="saved-empty-card"><strong>${escapeHtml(tCommute(l, "savedEmptyTitle"))}</strong><p>${escapeHtml(
              tCommute(l, "savedEmptyBody")
            )}</p></div>`
          : "";

      if (!s.pushStatus) {
        getPushSupportStatus().then((st) => {
          store.setState({ pushStatus: st });
        });
      }
      const ps = s.pushStatus;
      const pushControlsHtml = !ps
        ? ""
        : !ps.supported || ps.offline || !ps.enabled
          ? `<p class="item-sub" style="margin:6px 0 0;">${escapeHtml(tCommute(l, "pushUnavailableNote"))}</p>`
          : `<div class="push-controls-row">
              <select id="pushWindowSelect" aria-label="Alert window">
                <option value="both"${s.pushPeakWindow === "both" ? " selected" : ""}>${escapeHtml(tCommute(l, "pushWindowBoth"))}</option>
                <option value="am"${s.pushPeakWindow === "am" ? " selected" : ""}>${escapeHtml(tCommute(l, "pushWindowAm"))}</option>
                <option value="pm"${s.pushPeakWindow === "pm" ? " selected" : ""}>${escapeHtml(tCommute(l, "pushWindowPm"))}</option>
              </select>
              ${
                ps.subscribed
                  ? `<button type="button" class="brief-btn" id="pushUnsubBtn">${escapeHtml(tCommute(l, "pushDisableBtn"))}</button>`
                  : `<button type="button" class="brief-btn primary" id="pushSubBtn">${escapeHtml(tCommute(l, "pushEnableBtn"))}</button>`
              }
            </div>
            ${
              ps.subscribed
                ? `<p class="item-sub" style="margin:5px 0 0;color:#34d399;">${escapeHtml(
                    tCommute(l, "pushEnabledNote", { count: saved.stops.length })
                  )}</p>`
                : ""
            }`;
      const pushCardHtml = `<article class="stop-card push-alerts-card">
        <div class="stop-card-head">
          <strong>🔔 ${escapeHtml(tCommute(l, "pushCardTitle"))}</strong>
        </div>
        <p class="item-sub" style="margin:0;">${escapeHtml(tCommute(l, "pushCardDesc"))}</p>
        ${s.pushToast ? `<div class="signal-toast" style="margin-top:6px;">${escapeHtml(s.pushToast)}</div>` : ""}
        ${pushControlsHtml}
      </article>`;

      const vetriCardHtml = `<article class="stop-card vetri-prefs-card">
        <div class="stop-card-head">
          <strong>${escapeHtml(tCommute(l, "vetriPrefsHeading"))}</strong>
          <button type="button" class="vetri-toggle-btn" id="savedVetriToggle" aria-pressed="${Boolean(s.vetriPayanam)}">${escapeHtml(tCommute(l, "vetriToggleLabel"))}</button>
        </div>
        <p class="item-sub" style="margin:0;">${escapeHtml(tCommute(l, "vetriPrefsDesc"))}</p>
      </article>`;

      bodyHtml = `
        ${smartSearchBarHtml}
        ${watchBannerHtml}
        <div class="commute-stops-list">
          ${vetriCardHtml}
          ${pushCardHtml}
          ${emptySavedHtml}
          ${savedTripsHtml}
          ${savedStopsHtml}
          ${savedRoutesHtml}
        </div>
      `;
    } else {
      // Near Me Departure Board
      const computed = s.catalog
        ? computeNearbyDepartures({
            lat: s.anchorLat,
            lon: s.anchorLon,
            radiusM: s.radiusM,
            modeFilter: s.modeFilter,
            nightOnly: Boolean(s.nightOnly),
            catalog: s.catalog,
            catalogIndex: s.catalogIndex,
            liveBuses,
          })
        : { stops: [], totalNearbyStops: 0, liveTrackedCount: 0 };

      nearbyForMap = computed.stops;

      const stopsHtml = s.loading && !s.catalog
        ? `<p class="commute-empty">${escapeHtml(tCommute(l, "loadingStops"))}</p>`
        : !computed.stops.length
          ? `<p class="commute-empty">${escapeHtml(
              tCommute(l, "noStopsFound", { radius: formatDistanceM(s.radiusM, l) })
            )}</p>`
          : computed.stops
              .map((item) => {
                const opClass =
                  item.stop.operator === "CMRL_P1"
                    ? "metro"
                    : item.stop.operator === "SRR"
                      ? "rail"
                      : "mtc";
                const opLabel =
                  item.stop.operator === "CMRL_P1"
                    ? tCommute(l, "modeMetro")
                    : item.stop.operator === "SRR"
                      ? tCommute(l, "modeRail")
                      : tCommute(l, "modeMtc");

                const depsHtml = item.departures.length
                  ? item.departures
                      .map((dep) => {
                        const depModeCls =
                          (dep.operator || item.stop.operator) === "CMRL_P1"
                            ? "metro"
                            : (dep.operator || item.stop.operator) === "SRR"
                              ? "rail"
                              : "mtc";
                        const isLive = dep.provenance === "LIVE_GPS";
                        const provLabel = tCommute(l, isLive ? "liveBadge" : "scheduledBadge");
                        const etaValTxt = isLive
                          ? dep.etaMin === 0
                            ? tCommute(l, "stripDueNow")
                            : tCommute(l, "stripEtaMin", { min: dep.etaMin })
                          : dep.headwayMin
                            ? tCommute(l, "stripEveryMin", { min: dep.headwayMin })
                            : tCommute(l, "noDeparturesYet");
                        const depClassHtml =
                          dep.busClass && dep.busClass.showBadge
                            ? `<span class="bus-class-tag ${escapeHtml(dep.busClass.code)}">${escapeHtml(tCommute(l, dep.busClass.badgeKey))}</span>`
                            : "";
                        const cutoffHtml =
                          dep.serviceStatus?.status === "ending_soon"
                            ? `<span class="dep-cutoff-tag warn">${escapeHtml(tCommute(l, "lastServiceWarn", { time: dep.serviceStatus.lastTimeLabel || "" }))}</span>`
                            : dep.serviceStatus?.status === "closed"
                              ? `<span class="dep-cutoff-tag danger">${escapeHtml(tCommute(l, "serviceEndedWarn"))}</span>`
                              : "";
                        return `<button type="button" class="dep-row dep-row-btn" data-open-route="${escapeHtml(dep.routeId)}" aria-label="${escapeHtml(dep.routeShortName)} ${escapeHtml(tCommute(l, "trackRoute"))}">
                          <div class="dep-left">
                            <span class="route-shield ${depModeCls}">${escapeHtml(dep.routeShortName)}</span>
                            <span class="dep-route-sub">${escapeHtml(dep.corridor || formatRouteDisplayName(dep.routeName))}</span>
                            ${depClassHtml}
                            ${cutoffHtml}
                          </div>
                          <div class="dep-right">
                            <div class="dep-eta-stack ${isLive ? "live" : "sched"}">
                              <span class="dep-eta-val">${isLive ? `<span class="live-dot" aria-hidden="true"></span>` : ""}${escapeHtml(etaValTxt)}</span>
                              <span class="dep-prov-micro">${escapeHtml(provLabel)}</span>
                            </div>
                            <span class="dep-chevron" aria-hidden="true">›</span>
                          </div>
                        </button>`;
                      })
                      .join("")
                  : `<p class="dep-none">${escapeHtml(tCommute(l, "noDeparturesYet"))}</p>`;

                const pinned = isStopSaved(saved, item.stop.id);
                const stopConsensusHtml = renderConsensusBadgesHtml(s.liveSignals, item.stop.id, l);
                const stopSignalsHtml = !s.signalsOffline
                  ? `<details class="stop-signal-drawer"><summary>${escapeHtml(tCommute(l, "reportStopLabel"))}</summary><div class="signal-pills">${STOP_SIGNALS.map(
                      (sig) =>
                        `<button type="button" class="signal-pill-btn" data-sig-type="stop" data-sig-target="${escapeHtml(item.stop.id)}" data-sig-stop="${escapeHtml(item.stop.id)}" data-sig-lat="${item.stop.lat}" data-sig-lon="${item.stop.lon}" data-sig-id="${sig.id}">${sig.icon} ${escapeHtml(l === "ta" ? sig.ta : sig.en)}</button>`
                    ).join("")}</div></details>`
                  : "";
                const dirText =
                  item.directionInfo?.isPaired || item.directionInfo?.destinations?.length
                    ? formatStopDirectionLabel(item.directionInfo, l, tCommute)
                    : "";
                return `<article class="stop-card">
                  <div class="stop-card-head">
                    <div class="stop-title-wrap">
                      <button type="button" class="stop-title-btn" data-focus-lat="${item.stop.lat}" data-focus-lon="${item.stop.lon}">
                        <span class="mode-pill ${opClass}">${escapeHtml(opLabel)}</span>
                        <strong>${escapeHtml(item.stop.name)}</strong>
                      </button>
                      ${dirText ? `<span class="stop-dir-sub">${escapeHtml(dirText)}</span>` : ""}
                    </div>
                    <div class="stop-head-right">
                      <span class="stop-dist">${escapeHtml(formatDistanceM(item.distanceM, l))} · ${escapeHtml(
                  tCommute(l, "walkEst", { min: item.walkMin })
                )}</span>
                      <button type="button" class="pin-btn${pinned ? " pinned" : ""}" data-pin-stop="${escapeHtml(item.stop.id)}" aria-label="${escapeHtml(tCommute(l, pinned ? "unpinStop" : "pinStop"))}" title="${escapeHtml(tCommute(l, pinned ? "unpinStop" : "pinStop"))}">${pinned ? "★" : "☆"}</button>
                    </div>
                  </div>
                  ${stopConsensusHtml}
                  <div class="dep-list">${depsHtml}</div>
                  ${stopSignalsHtml}
                </article>`;
              })
              .join("");

      const feedMeta = s.liveFetchedAt
        ? `<span class="commute-freshness">${escapeHtml(
            tCommute(l, "updatedAt", { time: s.liveFetchedAt })
          )}</span>`
        : `<span class="commute-freshness warn">${escapeHtml(
            tCommute(l, "liveFeedUnavailable")
          )}</span>`;

      const activeHubObj = CHENNAI_QUICK_HUBS.find(
        (h) => Math.abs(s.anchorLat - h.lat) < 0.002 && Math.abs(s.anchorLon - h.lon) < 0.002
      );
      const displayAnchor = activeHubObj ? (l === "ta" ? activeHubObj.labelTa : activeHubObj.label) : s.anchorLabel;
      const nearInterchange = findInterchangeNear({
        lat: s.anchorLat,
        lon: s.anchorLon,
        hubGuides: s.hubGuides,
      });
      const nearInterchangeHtml = nearInterchange
        ? renderInterchangeGuideHtml(nearInterchange, l, false)
        : "";
      bodyHtml = `
        ${smartSearchBarHtml}
        ${watchBannerHtml}
        ${s.signalToast ? `<div class="signal-toast" role="status">${escapeHtml(s.signalToast)}</div>` : ""}
        ${s.statusNote ? `<p class="commute-status-note">${escapeHtml(s.statusNote)}</p>` : ""}
        <div class="commute-hubs" aria-label="${escapeHtml(tCommute(l, "hubPresetsLabel"))}">${hubsHtml}</div>
        <div class="commute-filter-strip">
          <div class="commute-mode-filters" role="group">
            <button type="button" data-commute-mode="" aria-pressed="${s.modeFilter === ""}">${escapeHtml(tCommute(l, "modeAll"))}</button>
            <button type="button" data-commute-mode="MTC" aria-pressed="${s.modeFilter === "MTC"}">${escapeHtml(tCommute(l, "modeMtc"))}</button>
            <button type="button" data-commute-mode="CMRL_P1" aria-pressed="${s.modeFilter === "CMRL_P1"}">${escapeHtml(tCommute(l, "modeMetro"))}</button>
            <button type="button" data-commute-mode="SRR" aria-pressed="${s.modeFilter === "SRR"}">${escapeHtml(tCommute(l, "modeRail"))}</button>
          </div>
          <select id="commuteRadiusSelect" aria-label="Walk radius">
            <option value="400"${s.radiusM === 400 ? " selected" : ""}>${escapeHtml(tCommute(l, "radius400"))}</option>
            <option value="800"${s.radiusM === 800 ? " selected" : ""}>${escapeHtml(tCommute(l, "radius800"))}</option>
            <option value="1200"${s.radiusM === 1200 ? " selected" : ""}>${escapeHtml(tCommute(l, "radius1200"))}</option>
          </select>
        </div>
        <div class="commute-meta-strip">
          <span>${escapeHtml(tCommute(l, "anchorLabel"))} <strong>${escapeHtml(displayAnchor)}</strong></span>
          ${
            isNightClockIst() || s.nightOnly
              ? `<button type="button" class="night-chip-btn" id="commuteNightToggle" aria-pressed="${Boolean(s.nightOnly)}">${escapeHtml(tCommute(l, "nightFilterChip"))}</button>`
              : ""
          }
          ${feedMeta}
        </div>
        ${nearInterchangeHtml}
        <div class="commute-stops-list">${stopsHtml}</div>
        <p class="commute-footnote">${escapeHtml(tCommute(l, "provenanceNote"))} ${escapeHtml(tCommute(l, "straightLineNote"))} ${escapeHtml(tCommute(l, "tapMapHint"))}</p>
      `;
    }

    const firstStop = Array.isArray(nearbyForMap) && nearbyForMap.length ? nearbyForMap[0] : null;
    const firstDep = firstStop && firstStop.departures.length ? firstStop.departures[0] : null;
    const peekSummary = firstStop
      ? `${firstStop.stop.name}${
          firstDep
            ? ` · ${firstDep.routeShortName} ${
                firstDep.provenance === "LIVE_GPS"
                  ? firstDep.etaMin === 0
                    ? tCommute(l, "stripDueNow")
                    : tCommute(l, "stripEtaMin", { min: firstDep.etaMin })
                  : firstDep.headwayMin
                    ? tCommute(l, "stripEveryMin", { min: firstDep.headwayMin })
                    : ""
              }`
            : ""
        }`
      : tCommute(l, "commuteSubtitle");

    drawerEl.classList.toggle("is-collapsed", Boolean(s.collapsed));
    drawerEl.dataset.detent = s.sheetDetent || "half";
    if (civicMain) {
      civicMain.classList.toggle("commute-collapsed", Boolean(s.collapsed));
      civicMain.dataset.sheetDetent = s.sheetDetent || "half";
    }
    const mapForResize = getMap();
    if (mapForResize) setTimeout(() => mapForResize.invalidateSize(), 80);
    drawerEl.innerHTML = `
      <div class="sheet-handle-bar" id="sheetHandle" role="button" tabindex="0" aria-label="Resize bottom sheet">
        <span class="sheet-handle-pill"></span>
      </div>
      <div class="commute-head" id="commuteHead">
        <div class="commute-head-text">
          <h2>${escapeHtml(
            s.subView === "route_strip"
              ? tCommute(l, "stripTitle")
              : s.subView === "trip"
                ? tCommute(l, "tripTitle")
                : tCommute(l, "commuteTitle")
          )}</h2>
          <p class="commute-sub">${escapeHtml(
            s.sheetDetent === "peek" && s.subView === "near_me"
              ? peekSummary
              : tCommute(l, "commuteSubtitle")
          )}</p>
        </div>
        <div class="commute-head-actions">
          <button type="button" class="brief-btn mobile-refresh-btn" id="commuteHeadRefreshBtn" aria-label="Refresh live feed">${ICONS.refresh}</button>
          <button type="button" class="brief-btn desktop-collapse-btn" id="commuteCollapseBtn" aria-label="Toggle commute panel">${s.collapsed ? "▲" : "▼"}</button>
        </div>
      </div>
      <div class="commute-body"${s.collapsed ? " hidden" : ""}>${bodyHtml}</div>
    `;

    renderMapOverlay(nearbyForMap);
    bindDrawerEvents();
  }

  function bindDrawerEvents() {
    if (!drawerEl) return;
    const locateBtn = drawerEl.querySelector("#commuteLocateBtn");
    if (locateBtn) locateBtn.onclick = handleGeolocate;

    const refreshBtn = drawerEl.querySelector("#commuteRefreshBtn");
    if (refreshBtn) refreshBtn.onclick = () => ensureCommuteDataLoaded(true);

    const headRefreshBtn = drawerEl.querySelector("#commuteHeadRefreshBtn");
    if (headRefreshBtn) headRefreshBtn.onclick = () => ensureCommuteDataLoaded(true);

    // Unified Smart Search input & result selection
    const smartInp = drawerEl.querySelector("#commuteSmartSearch");
    if (smartInp) {
      smartInp.oninput = (e) => {
        const val = e.target.value;
        store.setState({ smartQuery: val });
        const el = drawerEl.querySelector("#commuteSmartSearch");
        if (el) {
          el.focus();
          el.setSelectionRange(val.length, val.length);
        }
      };
    }

    drawerEl.querySelectorAll("[data-smart-type]").forEach((btn) => {
      btn.onclick = () => {
        const type = btn.dataset.smartType;
        const id = btn.dataset.smartId;
        const title = btn.dataset.smartTitle || "";
        if (type === "route") {
          store.setState({ smartQuery: "" });
          openRouteStrip(id);
        } else if (type === "ward") {
          const wardNo = Number(btn.dataset.smartWard);
          store.setState({ smartQuery: "", appMode: "equity" });
          if (typeof selectWardByNo === "function" && Number.isFinite(wardNo)) {
            setTimeout(() => selectWardByNo(wardNo), 60);
          }
        } else {
          const lat = Number(btn.dataset.smartLat);
          const lon = Number(btn.dataset.smartLon);
          if (Number.isFinite(lat) && Number.isFinite(lon)) {
            store.setState({
              smartQuery: "",
              subView: "near_me",
              anchorLat: lat,
              anchorLon: lon,
              anchorLabel: title,
              statusNote: "",
            });
            const map = getMap();
            if (map) map.setView([lat, lon], 14);
          }
        }
      };
    });

    // Commute subtabs (Near Me | My Commute)
    drawerEl.querySelectorAll("[data-commute-subtab]").forEach((btn) => {
      btn.onclick = () => {
        if (typeof plotRouteStops === "function") plotRouteStops([]);
        store.setState({ subView: btn.dataset.commuteSubtab || "near_me" });
      };
    });

    // Pin / Unpin stop from Near Me
    drawerEl.querySelectorAll("[data-pin-stop]").forEach((btn) => {
      btn.onclick = () => {
        const sid = btn.dataset.pinStop;
        const stop = store.getState().catalogIndex?.stopsById?.get(sid);
        if (!stop) return;
        const nextSaved = toggleSavedStop(stop, "pinned");
        store.setState({ saved: nextSaved });
      };
    });

    // Unpin stop from My Commute
    drawerEl.querySelectorAll("[data-unpin-stop]").forEach((btn) => {
      btn.onclick = () => {
        const sid = btn.dataset.unpinStop;
        const nextSaved = toggleSavedStop({ id: sid });
        store.setState({ saved: nextSaved });
      };
    });

    // Change Home / Work / Pinned tag on saved stop
    drawerEl.querySelectorAll("[data-set-stop-tag]").forEach((btn) => {
      btn.onclick = () => {
        const nextSaved = setSavedStopTag(btn.dataset.setStopTag, btn.dataset.tagVal);
        store.setState({ saved: nextSaved });
      };
    });

    // Jump from My Commute card to Near Me at that stop
    drawerEl.querySelectorAll("[data-jump-saved-lat]").forEach((btn) => {
      btn.onclick = () => {
        const lat = Number(btn.dataset.jumpSavedLat);
        const lon = Number(btn.dataset.jumpSavedLon);
        const name = btn.dataset.jumpSavedName || "Saved Stop";
        if (Number.isFinite(lat) && Number.isFinite(lon)) {
          store.setState({
            subView: "near_me",
            anchorLat: lat,
            anchorLon: lon,
            anchorLabel: name,
          });
          const map = getMap();
          if (map) map.setView([lat, lon], 15);
        }
      };
    });

    // Save / Unsave route in Route Strip
    const saveRouteBtn = drawerEl.querySelector("#toggleSaveRouteBtn");
    if (saveRouteBtn) {
      saveRouteBtn.onclick = () => {
        const rid = saveRouteBtn.dataset.routeId;
        const route = store.getState().catalog?.routes?.find((r) => r.id === rid);
        if (!route) return;
        const nextSaved = toggleSavedRoute(route);
        store.setState({ saved: nextSaved });
      };
    }

    // In-App Watch Alert toggle in Route Strip
    const watchRouteBtn = drawerEl.querySelector("#toggleWatchRouteBtn");
    if (watchRouteBtn) {
      watchRouteBtn.onclick = () => {
        const sNow = store.getState();
        const rid = watchRouteBtn.dataset.routeId;
        if (sNow.activeWatch && sNow.activeWatch.routeId === rid) {
          syncWatchPoller(null);
          store.setState({ activeWatch: null });
          return;
        }
        const route = sNow.catalog?.routes?.find((r) => r.id === rid);
        if (!route) return;
        const watch = createWatchAlert({
          routeId: route.id,
          routeShortName: route.short_name || route.id,
          thresholdMin: 5,
        });
        syncWatchPoller(watch);
        store.setState({ activeWatch: watch });
      };
    }

    // Dismiss active watch banner
    const dismissWatchBtn = drawerEl.querySelector("#dismissWatchBtn");
    if (dismissWatchBtn) {
      dismissWatchBtn.onclick = () => {
        syncWatchPoller(null);
        store.setState({ activeWatch: null });
      };
    }

    // Background Web Push controls (My Commute)
    const pushWinSel = drawerEl.querySelector("#pushWindowSelect");
    if (pushWinSel) {
      pushWinSel.onchange = (e) => store.setState({ pushPeakWindow: e.target.value || "both" });
    }
    const pushSubBtn = drawerEl.querySelector("#pushSubBtn");
    if (pushSubBtn) {
      pushSubBtn.onclick = async () => {
        const st = store.getState();
        const savedData = st.saved || { stops: [], routes: [] };
        const corridors = (savedData.stops || []).map((x) => ({ name: x.name, lat: x.lat, lon: x.lon }));
        const routes = (savedData.routes || []).map((r) => r.shortName || r.routeId);
        const res = await subscribeToCommuteAlerts({
          vapidPublicKey: st.pushStatus?.vapidPublicKey,
          routes,
          corridors,
          peakWindow: st.pushPeakWindow || "both",
          lang: lang(),
        });
        if (res.ok) {
          store.setState({
            pushStatus: { ...(st.pushStatus || {}), subscribed: true },
            pushToast: tCommute(lang(), "pushStatusSaved"),
          });
        } else {
          store.setState({ pushToast: res.error || tCommute(lang(), "pushStatusError") });
        }
        setTimeout(() => store.setState({ pushToast: "" }), 3400);
      };
    }
    const pushUnsubBtn = drawerEl.querySelector("#pushUnsubBtn");
    if (pushUnsubBtn) {
      pushUnsubBtn.onclick = async () => {
        const st = store.getState();
        const res = await unsubscribeFromCommuteAlerts();
        if (res.ok) {
          store.setState({
            pushStatus: { ...(st.pushStatus || {}), subscribed: false },
            pushToast: tCommute(lang(), "pushStatusDisabled"),
          });
        } else {
          store.setState({ pushToast: res.error || tCommute(lang(), "pushStatusError") });
        }
        setTimeout(() => store.setState({ pushToast: "" }), 3400);
      };
    }

    // 1-Tap Crowdsourced Rider Signal submission
    drawerEl.querySelectorAll("[data-sig-id]").forEach((btn) => {
      btn.onclick = () => {
        handleSubmitSignal({
          targetType: btn.dataset.sigType,
          targetId: btn.dataset.sigTarget,
          routeId: btn.dataset.sigRoute || null,
          stopId: btn.dataset.sigStop || null,
          signalType: btn.dataset.sigId,
          targetLat: btn.dataset.sigLat ? Number(btn.dataset.sigLat) : null,
          targetLon: btn.dataset.sigLon ? Number(btn.dataset.sigLon) : null,
        });
      };
    });

    // Mobile 3-detent bottom sheet tap & swipe gestures
    const handleEl = drawerEl.querySelector("#sheetHandle");
    const headEl = drawerEl.querySelector("#commuteHead");
    const cycleDetent = () => {
      const cur = store.getState().sheetDetent || "half";
      const next = cur === "half" ? "full" : cur === "full" ? "peek" : "half";
      store.setState({ sheetDetent: next });
    };
    if (handleEl) {
      handleEl.onclick = cycleDetent;
      handleEl.onkeydown = (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          cycleDetent();
        }
      };
    }
    let touchStartY = null;
    const onTouchStart = (e) => {
      if (e.touches && e.touches.length === 1) touchStartY = e.touches[0].clientY;
    };
    const onTouchEnd = (e) => {
      if (touchStartY == null || !e.changedTouches || !e.changedTouches.length) return;
      const dy = e.changedTouches[0].clientY - touchStartY;
      touchStartY = null;
      if (Math.abs(dy) < 32) return;
      const cur = store.getState().sheetDetent || "half";
      if (dy < 0) {
        // Swipe up -> expand
        store.setState({ sheetDetent: cur === "peek" ? "half" : "full" });
      } else {
        // Swipe down -> collapse
        store.setState({ sheetDetent: cur === "full" ? "half" : "peek" });
      }
    };
    for (const dragTarget of [handleEl, headEl]) {
      if (!dragTarget) continue;
      dragTarget.addEventListener("touchstart", onTouchStart, { passive: true });
      dragTarget.addEventListener("touchend", onTouchEnd, { passive: true });
    }

    const collapseBtn = drawerEl.querySelector("#commuteCollapseBtn");
    if (collapseBtn) {
      collapseBtn.onclick = () =>
        store.setState((prev) => ({ collapsed: !prev.collapsed }));
    }

    const radiusSel = drawerEl.querySelector("#commuteRadiusSelect");
    if (radiusSel) {
      radiusSel.onchange = (e) =>
        store.setState({ radiusM: Number(e.target.value) || 800 });
    }

    drawerEl.querySelectorAll("[data-hub-id]").forEach((btn) => {
      btn.onclick = () => {
        const hub = CHENNAI_QUICK_HUBS.find((h) => h.id === btn.dataset.hubId);
        if (!hub) return;
        store.setState({
          anchorLat: hub.lat,
          anchorLon: hub.lon,
          anchorLabel: lang() === "ta" ? hub.labelTa : hub.label,
          subView: "near_me",
          statusNote: "",
        });
        const map = getMap();
        if (map) map.setView([hub.lat, hub.lon], 14);
      };
    });

    drawerEl.querySelectorAll("[data-commute-mode]").forEach((btn) => {
      btn.onclick = () =>
        store.setState({ modeFilter: btn.dataset.commuteMode || "" });
    });

    drawerEl.querySelectorAll("[data-open-route]").forEach((btn) => {
      btn.onclick = () => openRouteStrip(btn.dataset.openRoute);
    });

    drawerEl.querySelectorAll("[data-focus-lat]").forEach((btn) => {
      btn.onclick = () => {
        const lat = Number(btn.dataset.focusLat);
        const lon = Number(btn.dataset.focusLon);
        const map = getMap();
        if (map && Number.isFinite(lat) && Number.isFinite(lon)) {
          map.setView([lat, lon], Math.max(map.getZoom(), 15));
        }
      };
    });

    const backBtn = drawerEl.querySelector("#stripBackBtn");
    if (backBtn) {
      backBtn.onclick = () => {
        if (typeof plotRouteStops === "function") plotRouteStops([]);
        const st = store.getState();
        store.setState({ subView: "near_me" });
        const map = getMap();
        if (map && Number.isFinite(st.anchorLat) && Number.isFinite(st.anchorLon)) {
          map.setView([st.anchorLat, st.anchorLon], 14);
        }
      };
    }

    // Trip Planner events
    const tripFromInp = drawerEl.querySelector("#tripFromInput");
    if (tripFromInp) {
      tripFromInp.onfocus = () => tripFromInp.select();
      tripFromInp.oninput = (e) => {
        const val = e.target.value;
        store.setState({ tripActiveField: "from", tripFromQuery: val });
        const el = drawerEl.querySelector("#tripFromInput");
        if (el) { el.focus(); el.setSelectionRange(val.length, val.length); }
      };
    }
    const tripToInp = drawerEl.querySelector("#tripToInput");
    if (tripToInp) {
      tripToInp.onfocus = () => tripToInp.select();
      tripToInp.oninput = (e) => {
        const val = e.target.value;
        store.setState({ tripActiveField: "to", tripToQuery: val });
        const el = drawerEl.querySelector("#tripToInput");
        if (el) { el.focus(); el.setSelectionRange(val.length, val.length); }
      };
    }
    drawerEl.querySelectorAll("[data-trip-pick]").forEach((btn) => {
      btn.onclick = () => {
        const field = btn.dataset.tripPick;
        const point = {
          label: btn.dataset.tripLabel || "Selected",
          labelTa: btn.dataset.tripTa || btn.dataset.tripLabel || "Selected",
          lat: Number(btn.dataset.tripLat),
          lon: Number(btn.dataset.tripLon),
        };
        if (field === "from") {
          recomputeTrip({ tripFrom: point, tripFromQuery: "", tripActiveField: null });
        } else {
          recomputeTrip({ tripTo: point, tripToQuery: "", tripActiveField: null });
        }
      };
    });
    drawerEl.querySelectorAll("[data-trip-saved-dest]").forEach((btn) => {
      btn.onclick = () => {
        const st = store.getState();
        const tag = btn.dataset.tripSavedDest;
        const stop = (st.saved?.stops || []).find((x) => x.tag === tag);
        if (!stop) return;
        const fromPoint = st.tripFrom || { label: st.anchorLabel, lat: st.anchorLat, lon: st.anchorLon };
        recomputeTrip({
          tripFrom: fromPoint,
          tripTo: { label: stop.name, labelTa: stop.name, lat: stop.lat, lon: stop.lon },
          tripFromQuery: "",
          tripToQuery: "",
          tripActiveField: null,
        });
      };
    });
    drawerEl.querySelectorAll("[data-trip-preset]").forEach((btn) => {
      btn.onclick = () => {
        const pt = POPULAR_CHENNAI_TRIPS.find((p) => p.id === btn.dataset.tripPreset);
        if (!pt) return;
        recomputeTrip({
          tripFrom: { ...pt.from },
          tripTo: { ...pt.to },
          tripFromQuery: "",
          tripToQuery: "",
          tripActiveField: null,
        });
      };
    });
    const tripSwapBtn = drawerEl.querySelector("#tripSwapBtn");
    if (tripSwapBtn) {
      tripSwapBtn.onclick = () => {
        const st = store.getState();
        recomputeTrip({
          tripFrom: st.tripTo ? { ...st.tripTo } : st.tripFrom,
          tripTo: st.tripFrom ? { ...st.tripFrom } : null,
          tripActiveField: null,
        });
      };
    }
    const tripGpsBtn = drawerEl.querySelector("#tripUseGpsBtn");
    if (tripGpsBtn) {
      tripGpsBtn.onclick = () => {
        const st = store.getState();
        recomputeTrip({
          tripFrom: { label: st.anchorLabel, lat: st.anchorLat, lon: st.anchorLon },
          tripFromQuery: "",
          tripActiveField: null,
        });
      };
    }
    drawerEl.querySelectorAll("[data-trip-mode]").forEach((btn) => {
      btn.onclick = () => recomputeTrip({ tripModeFilter: btn.dataset.tripMode || "" });
    });
    const tripWinSel = drawerEl.querySelector("#tripWindowSelect");
    if (tripWinSel) {
      tripWinSel.onchange = (e) => recomputeTrip({ tripWindow: e.target.value || "now" });
    }
    const handleVetriToggle = () => {
      const nextVal = !store.getState().vetriPayanam;
      saveVetriPayanamPref(nextVal);
      if (store.getState().tripTo) {
        recomputeTrip({ vetriPayanam: nextVal }, false);
      } else {
        store.setState({ vetriPayanam: nextVal });
      }
    };
    const tripVetriBtn = drawerEl.querySelector("#tripVetriToggle");
    if (tripVetriBtn) tripVetriBtn.onclick = handleVetriToggle;
    const savedVetriBtn = drawerEl.querySelector("#savedVetriToggle");
    if (savedVetriBtn) savedVetriBtn.onclick = handleVetriToggle;
    const nightToggleBtn = drawerEl.querySelector("#commuteNightToggle");
    if (nightToggleBtn) {
      nightToggleBtn.onclick = () => store.setState((prev) => ({ nightOnly: !prev.nightOnly }));
    }
    drawerEl.querySelectorAll("[data-trip-map-pick]").forEach((btn) => {
      btn.onclick = () => {
        const fld = btn.dataset.tripMapPick;
        store.setState((prev) => ({
          tripMapPickField: prev.tripMapPickField === fld ? null : fld,
          tripActiveField: null,
        }));
      };
    });
    const tripShareBtn = drawerEl.querySelector("#tripShareBtn");
    if (tripShareBtn) {
      tripShareBtn.onclick = () => {
        const url = buildTripShareUrl(store.getState());
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(url).catch(() => {});
        }
        try {
          window.history.replaceState(null, "", url);
        } catch (_) {}
        store.setState({ tripShareCopied: true });
        setTimeout(() => store.setState({ tripShareCopied: false }), 2400);
      };
    }
    const tripSaveBtn = drawerEl.querySelector("#tripSaveBtn");
    if (tripSaveBtn) {
      tripSaveBtn.onclick = () => {
        const st = store.getState();
        if (!st.tripFrom || !st.tripTo) return;
        const nextSaved = toggleSavedTrip({
          from: st.tripFrom,
          to: st.tripTo,
          modeFilter: st.tripModeFilter || "",
        });
        store.setState({ saved: nextSaved });
      };
    }
    drawerEl.querySelectorAll("[data-unpin-trip]").forEach((btn) => {
      btn.onclick = () => {
        const nextSaved = removeSavedTrip(btn.dataset.unpinTrip);
        store.setState({ saved: nextSaved });
      };
    });
    drawerEl.querySelectorAll("[data-plan-saved-trip], [data-rev-saved-trip]").forEach((btn) => {
      btn.onclick = () => {
        const isRev = Boolean(btn.dataset.revSavedTrip);
        const id = btn.dataset.revSavedTrip || btn.dataset.planSavedTrip;
        const st = store.getState();
        const tr = st.saved?.trips?.find((x) => x.id === id);
        if (!tr) return;
        const pA = { label: tr.fromLabel, labelTa: tr.fromLabelTa || tr.fromLabel, lat: tr.fromLat, lon: tr.fromLon };
        const pB = { label: tr.toLabel, labelTa: tr.toLabelTa || tr.toLabel, lat: tr.toLat, lon: tr.toLon };
        recomputeTrip({
          subView: "trip",
          tripFrom: isRev ? pB : pA,
          tripTo: isRev ? pA : pB,
          tripModeFilter: tr.modeFilter || "",
          tripActiveField: null,
          tripMapPickField: null,
        });
      };
    });
    drawerEl.querySelectorAll("[data-select-itin]").forEach((card) => {
      card.onclick = (e) => {
        if (e.target.closest("[data-open-route]")) return;
        store.setState({ selectedItineraryIdx: Number(card.dataset.selectItin) || 0 });
      };
    });

    const stripSearch = drawerEl.querySelector("#stripRouteSearch");
    if (stripSearch) {
      stripSearch.oninput = (e) => {
        const val = e.target.value;
        store.setState({ routeQuery: val });
        const el = drawerEl.querySelector("#stripRouteSearch");
        if (el) {
          el.focus();
          el.setSelectionRange(val.length, val.length);
        }
      };
    }

    drawerEl.querySelectorAll("[data-strip-stop-id]").forEach((btn) => {
      btn.onclick = () => {
        const lat = Number(btn.dataset.stripLat);
        const lon = Number(btn.dataset.stripLon);
        const map = getMap();
        if (map && Number.isFinite(lat) && Number.isFinite(lon)) {
          map.setView([lat, lon], Math.max(map.getZoom(), 15));
        }
      };
    });

    drawerEl.querySelectorAll("[data-strip-bus-lat]").forEach((btn) => {
      btn.onclick = () => {
        const lat = Number(btn.dataset.stripBusLat);
        const lon = Number(btn.dataset.stripBusLon);
        if (typeof focusLivePoint === "function" && Number.isFinite(lat) && Number.isFinite(lon)) {
          focusLivePoint(lat, lon);
        } else {
          const map = getMap();
          if (map && Number.isFinite(lat) && Number.isFinite(lon)) {
            map.setView([lat, lon], 16);
          }
        }
      };
    });
  }

  // Mobile header overflow menu toggle
  const mobileMenuBtn = document.getElementById("mobileMenuBtn");
  const headerActionsMenu = document.getElementById("headerActionsMenu");
  if (mobileMenuBtn && headerActionsMenu) {
    mobileMenuBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const open = headerActionsMenu.classList.toggle("is-open");
      mobileMenuBtn.setAttribute("aria-expanded", String(open));
    });
    headerActionsMenu.addEventListener("click", () => {
      headerActionsMenu.classList.remove("is-open");
      mobileMenuBtn.setAttribute("aria-expanded", "false");
    });
    document.addEventListener("click", (e) => {
      if (!headerActionsMenu.contains(e.target) && e.target !== mobileMenuBtn) {
        headerActionsMenu.classList.remove("is-open");
        mobileMenuBtn.setAttribute("aria-expanded", "false");
      }
    });
  }

  // Bind top-level mode switcher
  modeSwitchBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const next = btn.dataset.appMode === "equity" ? "equity" : "commute";
      if (next === "commute") {
        try {
          const url = new URL(window.location.href);
          for (const k of ["tab", "window", "radius", "zone", "ward"]) url.searchParams.delete(k);
          url.searchParams.delete("mode");
          window.history.replaceState(null, "", url.pathname + url.search);
        } catch (_) {}
      }
      store.setState({ appMode: next });
    });
  });

  // React to Escape key to cancel active map-pick mode in Trip Planner
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && store.getState().tripMapPickField) {
      store.setState({ tripMapPickField: null });
    }
  });

  // React to language toggle
  document.getElementById("langToggle")?.addEventListener("click", () => {
    setTimeout(() => {
      syncBodyMode(store.getState().appMode);
      renderDrawer();
    }, 0);
  });

  store.subscribe((next, prev) => {
    if (next.appMode !== prev.appMode) {
      syncBodyMode(next.appMode);
    }
    if (next.appMode === "commute") {
      renderDrawer();
    }
  });

  // Expose Civic Equity Rider-Reported rollup & memo addendum hooks
  window._arugilRenderWardRiderRollup = (wardNo) => {
    const summary = buildWardRiderSummary(store.getState().civicRollup, wardNo);
    return renderWardRiderBadgeHtml(summary, lang());
  };
  window._arugilRiderMemoAddendum = (wardNo) => {
    const summary = buildWardRiderSummary(store.getState().civicRollup, wardNo);
    return formatRiderMemoAddendum(summary);
  };
  window._arugilRenderAreaRiderRollup = (areaId) => {
    const summary = buildAreaRiderSummary(store.getState().civicRollup, areaId);
    return renderWardRiderBadgeHtml(summary, lang());
  };
  window._arugilAreaRiderMemoAddendum = (areaId) => {
    const summary = buildAreaRiderSummary(store.getState().civicRollup, areaId);
    return formatRiderMemoAddendum(summary);
  };

  // Initial sync
  syncBodyMode(store.getState().appMode);
  if (store.getState().appMode === "commute") {
    renderDrawer();
  }

  return {
    store,
    setMode(mode) {
      store.setState({ appMode: mode === "equity" ? "equity" : "commute" });
    },
    openRouteStrip,
    refresh: () => ensureCommuteDataLoaded(true),
  };
}
