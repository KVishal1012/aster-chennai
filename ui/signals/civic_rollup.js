/**
 * Civic Evidence Flywheel: 7/30-day anonymized Rider-Reported ward & route rollups
 * and copy-ready CUMTA / MTC / GCC memo addendum formatter.
 *
 * Strictly separated from official GTFS timetables and MTC GPS telemetry.
 */

import { escapeHtml } from "../core/store.js";
import { formatSignalLabel } from "./signals_client.js";

export async function fetchCivicRollup(days = 30, fetchImpl = null) {
  const fn = fetchImpl || (typeof fetch === "function" ? fetch : null);
  if (!fn) return null;
  try {
    const resp = await fn(`/api/signals?mode=rollup&days=${Number(days) || 30}`, {
      headers: { Accept: "application/json" },
    });
    if (!resp.ok) return null;
    const data = await resp.json();
    if (data?.schema_version !== "arugil-rider-rollup/v1") return null;
    return data;
  } catch (_) {
    return null;
  }
}

export function buildWardRiderSummary(rollup, wardNo) {
  if (!rollup || !rollup.by_ward) {
    return { hasData: false, totalReports: 0, windowDays: 30, topIssues: [], topRoutes: [] };
  }
  const entry = rollup.by_ward[String(wardNo)];
  return _summarizeRollupEntry(entry, rollup.window_days || 30);
}

export function buildAreaRiderSummary(rollup, areaId) {
  if (!rollup || !rollup.by_area || !areaId) {
    return { hasData: false, totalReports: 0, windowDays: 30, topIssues: [], topRoutes: [] };
  }
  const entry = rollup.by_area[String(areaId).toLowerCase()];
  return _summarizeRollupEntry(entry, rollup.window_days || 30);
}

function _summarizeRollupEntry(entry, windowDays) {
  if (!entry || !entry.total) {
    return {
      hasData: false,
      totalReports: 0,
      windowDays,
      topIssues: [],
      topRoutes: [],
    };
  }
  const topIssues = Object.entries(entry.by_type || {})
    .map(([signalType, count]) => ({ signalType, count: Number(count) }))
    .sort((a, b) => b.count - a.count);
  const topRoutes = Object.entries(entry.routes || {})
    .map(([routeId, count]) => ({ routeId, count: Number(count) }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 4);

  return {
    hasData: true,
    totalReports: Number(entry.total),
    windowDays,
    topIssues,
    topRoutes,
  };
}

export function renderWardRiderBadgeHtml(summary, lang = "en") {
  if (!summary || !summary.hasData) return "";
  const title =
    lang === "ta"
      ? `பயணிகள் பதிவு (${summary.windowDays} நாட்கள் · ${summary.totalReports})`
      : `Rider-Reported Signals (${summary.windowDays}-day · ${summary.totalReports} reports)`;
  const disclosure =
    lang === "ta"
      ? "பயணிகள் பகிர்ந்த நேரடி புகார்கள் — அதிகாரப்பூர்வ GTFS/GPS மதிப்பெண்களிலிருந்து தனிப்பட்டது."
      : "Crowdsourced rider reports — strictly separated from official GTFS & GPS telemetry.";

  const chips = summary.topIssues
    .slice(0, 4)
    .map(
      (i) =>
        `<span class="rider-rollup-chip">${escapeHtml(formatSignalLabel(i.signalType, lang))} ×${i.count}</span>`
    )
    .join("");

  return `<div class="rider-rollup-box">
    <div class="rider-rollup-head"><span class="prov-badge rider">RIDER-REPORTED</span> <strong>${escapeHtml(title)}</strong></div>
    <div class="rider-rollup-chips">${chips}</div>
    <p class="item-sub" style="margin:4px 0 0;">${escapeHtml(disclosure)}</p>
  </div>`;
}

/**
 * Format recurring ward rider reports as a strictly labeled addendum for
 * CUMTA / MTC / GCC memos and printable Ward Transit Briefs.
 */
export function formatRiderMemoAddendum(summary) {
  if (!summary || !summary.hasData) return "";
  const issueParts = summary.topIssues
    .slice(0, 4)
    .map((i) => `${i.count}× ${formatSignalLabel(i.signalType, "en")}`);
  const routePart = summary.topRoutes.length
    ? ` (flagged routes: ${summary.topRoutes.map((r) => r.routeId).join(", ")})`
    : "";
  return (
    `\n• Rider-Reported Field Signals (${summary.windowDays}-day crowdsourced, strictly separate from GTFS/GPS): ` +
    `${summary.totalReports} total reports — ${issueParts.join(", ")}${routePart}.`
  );
}
