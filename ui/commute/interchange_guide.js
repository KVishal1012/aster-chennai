/**
 * City-agnostic Hub Interchange & Exit Guide matcher + renderer for Arugil V2.3.
 *
 * Matches curated station/hub guides (subways, FOBs, walkways, accessibility)
 * near a user's anchor or a Trip Planner transfer point.
 */

import { escapeHtml, haversineMeters } from "../core/store.js";
import { tCommute } from "../core/i18n.js";

/**
 * Find the closest curated interchange guide within radius of (lat, lon).
 */
export function findInterchangeNear({ lat, lon, hubGuides = [], maxRadiusM = 450 }) {
  const pLat = Number(lat);
  const pLon = Number(lon);
  if (!Number.isFinite(pLat) || !Number.isFinite(pLon) || !Array.isArray(hubGuides) || !hubGuides.length) {
    return null;
  }

  let best = null;
  let bestDist = Infinity;
  for (const hub of hubGuides) {
    if (!hub || !Number.isFinite(Number(hub.lat)) || !Number.isFinite(Number(hub.lon))) continue;
    const limit = Math.max(200, Number(hub.radius_m || maxRadiusM));
    const d = haversineMeters(pLat, pLon, Number(hub.lat), Number(hub.lon));
    if (d <= limit && d < bestDist) {
      bestDist = d;
      best = { ...hub, distanceM: Math.round(d) };
    }
  }
  return best;
}

/**
 * Render an interchange guide card (compact inline for Trip Planner or collapsible for Near Me).
 */
export function renderInterchangeGuideHtml(hub, lang = "en", compact = false) {
  if (!hub) return "";
  const isTa = lang === "ta";
  const name = isTa && hub.name_local ? hub.name_local : hub.name;
  const tip = isTa && hub.tip_ta ? hub.tip_ta : hub.tip_en;
  const acc = isTa && hub.accessibility_ta ? hub.accessibility_ta : hub.accessibility_en;
  const walkLabel = hub.walk_min_range
    ? tCommute(lang, "interchangeWalkTime", { range: hub.walk_min_range })
    : "";

  if (compact) {
    return `<div class="interchange-inline">
      <div class="interchange-inline-head">
        <strong>🧭 ${escapeHtml(name)}</strong>
        ${walkLabel ? `<span class="interchange-time-pill">${escapeHtml(walkLabel)}</span>` : ""}
      </div>
      <p class="interchange-tip">${escapeHtml(tip || "")}</p>
    </div>`;
  }

  return `<details class="interchange-card">
    <summary>
      <span>🧭 <strong>${escapeHtml(tCommute(lang, "interchangeTitle"))}:</strong> ${escapeHtml(name)}</span>
      ${walkLabel ? `<span class="interchange-time-pill">${escapeHtml(walkLabel)}</span>` : ""}
    </summary>
    <div class="interchange-body">
      <p>${escapeHtml(tip || "")}</p>
      ${acc ? `<p class="interchange-acc">♿ ${escapeHtml(acc)}</p>` : ""}
    </div>
  </details>`;
}
