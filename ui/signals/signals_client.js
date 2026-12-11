/**
 * Client for 1-tap anonymous Crowdsourced Rider Signals (/api/signals).
 *
 * Gracefully degrades to read-only / offline mode on static mirrors
 * (e.g., GitHub Pages or offline PWA) without throwing errors.
 */

import { escapeHtml } from "../core/store.js";

export const DEVICE_TOKEN_KEY = "arugil_anon_device_v2";

export const ROUTE_SIGNALS = [
  { id: "crowded", icon: "👥", en: "Crowded", ta: "கூட்டம்" },
  { id: "ghost_bus", icon: "👻", en: "Ghost bus", ta: "பேருந்து வரவில்லை" },
  { id: "ac_working", icon: "❄️", en: "AC on", ta: "AC உள்ளது" },
  { id: "ac_off", icon: "🔥", en: "No AC", ta: "AC இல்லை" },
];

export const STOP_SIGNALS = [
  { id: "stop_blocked", icon: "🚧", en: "Blocked", ta: "தடை" },
  { id: "no_shelter", icon: "☂️", en: "No shelter", ta: "நிழற்கூரை இல்லை" },
  { id: "unsafe_lighting", icon: "💡", en: "Dark", ta: "வெளிச்சம் இல்லை" },
  { id: "waterlogged", icon: "🌊", en: "Flooded", ta: "நீர் தேக்கம்" },
];

export const ALL_SIGNALS_BY_ID = Object.fromEntries(
  [...ROUTE_SIGNALS, ...STOP_SIGNALS].map((s) => [s.id, s])
);

export function getOrCreateAnonDeviceToken(customStorage = null) {
  let store = customStorage;
  if (!store) {
    try {
      if (typeof window !== "undefined" && window.localStorage) {
        store = window.localStorage;
      }
    } catch (_) {}
  }
  if (store) {
    try {
      const existing = store.getItem(DEVICE_TOKEN_KEY);
      if (existing) return existing;
    } catch (_) {}
  }
  const token = `dev-${Math.random().toString(36).slice(2, 10)}-${Date.now().toString(36)}`;
  if (store) {
    try {
      store.setItem(DEVICE_TOKEN_KEY, token);
    } catch (_) {}
  }
  return token;
}

export function formatSignalLabel(signalType, lang = "en") {
  const meta = ALL_SIGNALS_BY_ID[signalType];
  if (!meta) return signalType;
  return `${meta.icon} ${lang === "ta" ? meta.ta : meta.en}`;
}

export function formatConsensusText(sig, lang = "en") {
  const lbl = formatSignalLabel(sig.signalType, lang);
  const count = Number(sig.count || 1);
  const ageMin = Number(sig.ageMin || 0);
  if (lang === "ta") {
    const timeStr = ageMin <= 1 ? "இப்போது" : `${ageMin} நி முன்பு`;
    return `${lbl} · ${count} பயணி${count > 1 ? "கள்" : ""} · ${timeStr}`;
  }
  const timeStr = ageMin <= 1 ? "just now" : `${ageMin}m ago`;
  return `${lbl} · ${count} rider${count > 1 ? "s" : ""} · ${timeStr}`;
}

export async function fetchLiveSignals(targetIds = [], fetchImpl = null) {
  const fn = fetchImpl || (typeof fetch === "function" ? fetch : null);
  if (!fn || !Array.isArray(targetIds) || !targetIds.length) {
    return { available: false, offline: true, signals: [] };
  }
  try {
    const qs = encodeURIComponent(targetIds.slice(0, 30).join(","));
    const resp = await fn(`/api/signals?mode=live&targets=${qs}`, {
      headers: { Accept: "application/json" },
    });
    if (!resp.ok) return { available: false, offline: true, signals: [] };
    const data = await resp.json();
    if (data?.schema_version !== "arugil-live-signals/v1") {
      return { available: false, offline: true, signals: [] };
    }
    return {
      available: true,
      offline: false,
      storageMode: data.storage_mode || "",
      signals: Array.isArray(data.signals) ? data.signals : [],
    };
  } catch (_) {
    return { available: false, offline: true, signals: [] };
  }
}

export async function submitRiderSignal(payload, fetchImpl = null, customStorage = null) {
  const fn = fetchImpl || (typeof fetch === "function" ? fetch : null);
  if (!fn) return { ok: false, offline: true, error: "Offline" };
  try {
    const resp = await fn("/api/signals", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({
        ...payload,
        deviceToken: getOrCreateAnonDeviceToken(customStorage),
      }),
    });
    const data = await resp.json().catch(() => null);
    if (!resp.ok) {
      return {
        ok: false,
        offline: resp.status === 404 || resp.status === 405,
        rateLimited: resp.status === 429,
        error: data?.error || `HTTP ${resp.status}`,
      };
    }
    return {
      ok: true,
      offline: false,
      proximity: data?.proximity || "remote",
      signals: Array.isArray(data?.signals) ? data.signals : [],
    };
  } catch (_) {
    return { ok: false, offline: true, error: "Offline / Read-only" };
  }
}

export function renderConsensusBadgesHtml(signals, targetId, lang = "en") {
  const items = (signals || []).filter((s) => s.targetId === targetId);
  if (!items.length) return "";
  return `<div class="signal-consensus-row">${items
    .slice(0, 3)
    .map(
      (s) =>
        `<span class="signal-consensus-pill"><span class="prov-badge rider">RIDER</span> ${escapeHtml(
          formatConsensusText(s, lang)
        )}</span>`
    )
    .join("")}</div>`;
}
