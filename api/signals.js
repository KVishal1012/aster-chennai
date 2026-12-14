/**
 * Vercel Serverless Function: GET / POST /api/signals
 *
 * Frictionless anonymous crowdsourced rider signals for Arugil V2.0:
 *  - Route signals (15-30 min TTL): crowded, ghost_bus, ac_working, ac_off
 *  - Stop signals  (2-6 hr TTL):    stop_blocked, no_shelter, unsafe_lighting, waterlogged
 *  - Soft GPS proximity (~500 m) + hashed anonymous device token + rate limiting
 *  - Upstash Redis / Vercel KV REST backing when configured, with ephemeral memory fallback
 *  - 7/30-day anonymized ward & route civic rollups (strictly RIDER_REPORTED provenance)
 *
 * Strict Public Edition boundary: zero Lab imports, zero PII stored.
 */

import crypto from "node:crypto";

export const SIGNAL_DEFINITIONS = {
  // Route / bus signals (short TTL)
  crowded: { targetType: "route", ttlSec: 20 * 60, label: "Crowded" },
  ghost_bus: { targetType: "route", ttlSec: 30 * 60, label: "Ghost bus" },
  ac_working: { targetType: "route", ttlSec: 30 * 60, label: "AC working" },
  ac_off: { targetType: "route", ttlSec: 30 * 60, label: "AC not working" },
  // Stop signals (longer TTL)
  stop_blocked: { targetType: "stop", ttlSec: 4 * 3600, label: "Stop blocked" },
  no_shelter: { targetType: "stop", ttlSec: 6 * 3600, label: "No shelter" },
  unsafe_lighting: { targetType: "stop", ttlSec: 6 * 3600, label: "Poor lighting" },
  waterlogged: { targetType: "stop", ttlSec: 4 * 3600, label: "Waterlogged" },
};

export const PROXIMITY_RADIUS_M = 500;
const DEDUP_WINDOW_SEC = 10 * 60;
const HOURLY_DEVICE_LIMIT = 12;

function haversineMeters(lat1, lon1, lat2, lon2) {
  const a1 = Number(lat1);
  const o1 = Number(lon1);
  const a2 = Number(lat2);
  const o2 = Number(lon2);
  if (![a1, o1, a2, o2].every(Number.isFinite)) return null;
  const toRad = (d) => (d * Math.PI) / 180;
  const dLat = toRad(a2 - a1);
  const dLon = toRad(o2 - o1);
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(a1)) * Math.cos(toRad(a2)) * Math.sin(dLon / 2) ** 2;
  return 2 * 6371000 * Math.asin(Math.min(1, Math.sqrt(h)));
}

export function hashDeviceToken(rawToken, nowMs = Date.now()) {
  const daySalt = new Date(nowMs).toISOString().slice(0, 10);
  const secret = process.env.ARUGIL_SIGNAL_SALT || "arugil-public-anon-v2";
  return crypto
    .createHash("sha256")
    .update(`${secret}:${daySalt}:${String(rawToken || "anon")}`)
    .digest("hex")
    .slice(0, 24);
}

/**
 * In-memory TTL + rollup store (used for local dev, unit tests, and zero-config fallback).
 */
export function createMemorySignalStore() {
  const liveEntries = []; // { id, targetType, targetId, routeId, stopId, wardNo, signalType, deviceHash, proximity, createdAtMs, expiresAtMs }
  const rollupEntries = []; // retained up to 30 days in memory
  const deviceHits = new Map(); // deviceHash -> [timestampMs, ...]

  function prune(nowMs) {
    for (let i = liveEntries.length - 1; i >= 0; i -= 1) {
      if (liveEntries[i].expiresAtMs <= nowMs) liveEntries.splice(i, 1);
    }
    const cutoff30d = nowMs - 30 * 86400 * 1000;
    for (let i = rollupEntries.length - 1; i >= 0; i -= 1) {
      if (rollupEntries[i].createdAtMs < cutoff30d) rollupEntries.splice(i, 1);
    }
  }

  return {
    mode: "ephemeral_memory",
    async checkRateLimit(deviceHash, targetId, signalType, nowMs) {
      prune(nowMs);
      const hourCutoff = nowMs - 3600 * 1000;
      const hits = (deviceHits.get(deviceHash) || []).filter((ts) => ts >= hourCutoff);
      deviceHits.set(deviceHash, hits);
      if (hits.length >= HOURLY_DEVICE_LIMIT) {
        return { allowed: false, reason: "Hourly device limit reached (max 12 reports/hr)." };
      }
      const dedupCutoff = nowMs - DEDUP_WINDOW_SEC * 1000;
      const dup = liveEntries.some(
        (e) =>
          e.deviceHash === deviceHash &&
          e.targetId === targetId &&
          e.signalType === signalType &&
          e.createdAtMs >= dedupCutoff
      );
      if (dup) {
        return { allowed: false, reason: "Already reported this signal recently." };
      }
      return { allowed: true };
    },
    async saveSignal(entry, nowMs) {
      prune(nowMs);
      liveEntries.push(entry);
      rollupEntries.push({
        wardNo: entry.wardNo,
        areaId: entry.areaId || null,
        routeId: entry.routeId,
        stopId: entry.stopId,
        signalType: entry.signalType,
        proximity: entry.proximity,
        createdAtMs: entry.createdAtMs,
      });
      const hits = deviceHits.get(entry.deviceHash) || [];
      hits.push(nowMs);
      deviceHits.set(entry.deviceHash, hits);
    },
    async getLiveSignals(targetIds, nowMs) {
      prune(nowMs);
      const filterSet = Array.isArray(targetIds) && targetIds.length ? new Set(targetIds) : null;
      const matching = filterSet
        ? liveEntries.filter((e) => filterSet.has(e.targetId))
        : liveEntries;
      return aggregateLiveConsensus(matching, nowMs);
    },
    async getCivicRollup(days, nowMs) {
      prune(nowMs);
      const d = Math.max(1, Math.min(30, Number(days) || 30));
      const cutoff = nowMs - d * 86400 * 1000;
      const recent = rollupEntries.filter((e) => e.createdAtMs >= cutoff);
      return buildCivicRollupPayload(recent, d, nowMs);
    },
  };
}

/**
 * Upstash Redis / Vercel KV REST backing store (activated automatically via env vars).
 */
function createUpstashSignalStore(url, token) {
  const baseUrl = url.replace(/\/+$/, "");

  async function redisCmd(args) {
    const resp = await fetch(baseUrl, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(args),
    });
    if (!resp.ok) throw new Error(`Upstash HTTP ${resp.status}`);
    const data = await resp.json();
    return data.result;
  }

  return {
    mode: "upstash_redis",
    async checkRateLimit(deviceHash, targetId, signalType) {
      const hourKey = `arugil:rl:hr:${deviceHash}`;
      const dedupKey = `arugil:rl:dup:${deviceHash}:${targetId}:${signalType}`;
      const [hrCount, dupVal] = await Promise.all([
        redisCmd(["GET", hourKey]),
        redisCmd(["GET", dedupKey]),
      ]);
      if (Number(hrCount || 0) >= HOURLY_DEVICE_LIMIT) {
        return { allowed: false, reason: "Hourly device limit reached (max 12 reports/hr)." };
      }
      if (dupVal) {
        return { allowed: false, reason: "Already reported this signal recently." };
      }
      return { allowed: true };
    },
    async saveSignal(entry, nowMs) {
      const ttlSec = Math.max(60, Math.round((entry.expiresAtMs - nowMs) / 1000));
      const liveKey = `arugil:sig:live:${entry.targetId}:${entry.id}`;
      const hourKey = `arugil:rl:hr:${entry.deviceHash}`;
      const dedupKey = `arugil:rl:dup:${entry.deviceHash}:${entry.targetId}:${entry.signalType}`;
      const rollupKey = "arugil:sig:rollup";

      await Promise.all([
        redisCmd(["SET", liveKey, JSON.stringify(entry), "EX", String(ttlSec)]),
        redisCmd(["INCR", hourKey]),
        redisCmd(["EXPIRE", hourKey, "3600"]),
        redisCmd(["SET", dedupKey, "1", "EX", String(DEDUP_WINDOW_SEC)]),
        redisCmd([
          "ZADD",
          rollupKey,
          String(entry.createdAtMs),
          JSON.stringify({
            id: entry.id,
            wardNo: entry.wardNo,
            areaId: entry.areaId || null,
            routeId: entry.routeId,
            stopId: entry.stopId,
            signalType: entry.signalType,
            proximity: entry.proximity,
            createdAtMs: entry.createdAtMs,
          }),
        ]),
      ]);
    },
    async getLiveSignals(targetIds, nowMs) {
      const ids = Array.isArray(targetIds) ? targetIds.slice(0, 30) : [];
      const entries = [];
      for (const tid of ids) {
        const keys = (await redisCmd(["KEYS", `arugil:sig:live:${tid}:*`])) || [];
        if (!keys.length) continue;
        const vals = (await redisCmd(["MGET", ...keys])) || [];
        for (const raw of vals) {
          if (!raw) continue;
          try {
            const parsed = JSON.parse(raw);
            if (parsed.expiresAtMs > nowMs) entries.push(parsed);
          } catch (_) {}
        }
      }
      return aggregateLiveConsensus(entries, nowMs);
    },
    async getCivicRollup(days, nowMs) {
      const d = Math.max(1, Math.min(30, Number(days) || 30));
      const cutoff = nowMs - d * 86400 * 1000;
      const rawItems =
        (await redisCmd(["ZRANGEBYSCORE", "arugil:sig:rollup", String(cutoff), "+inf"])) || [];
      const parsed = [];
      for (const item of rawItems) {
        try {
          parsed.push(JSON.parse(item));
        } catch (_) {}
      }
      return buildCivicRollupPayload(parsed, d, nowMs);
    },
  };
}

export function aggregateLiveConsensus(entries, nowMs = Date.now()) {
  const buckets = new Map();
  for (const e of entries || []) {
    if (e.expiresAtMs <= nowMs) continue;
    const key = `${e.targetId}::${e.signalType}`;
    if (!buckets.has(key)) {
      buckets.set(key, {
        targetId: e.targetId,
        targetType: e.targetType,
        signalType: e.signalType,
        count: 0,
        nearbyCount: 0,
        lastReportedAtMs: 0,
      });
    }
    const b = buckets.get(key);
    b.count += 1;
    if (e.proximity === "verified_nearby") b.nearbyCount += 1;
    if (e.createdAtMs > b.lastReportedAtMs) b.lastReportedAtMs = e.createdAtMs;
  }

  return [...buckets.values()]
    .map((b) => ({
      ...b,
      ageMin: Math.max(0, Math.round((nowMs - b.lastReportedAtMs) / 60000)),
      provenance: "RIDER_REPORTED",
    }))
    .sort((a, b) => b.count - a.count || a.ageMin - b.ageMin);
}

export function buildCivicRollupPayload(entries, days = 30, nowMs = Date.now()) {
  const byWard = {};
  const byArea = {};
  const byRoute = {};

  for (const e of entries || []) {
    if (e.wardNo != null && Number.isFinite(Number(e.wardNo))) {
      const wKey = String(Number(e.wardNo));
      if (!byWard[wKey]) byWard[wKey] = { ward_no: Number(e.wardNo), total: 0, by_type: {}, routes: {} };
      byWard[wKey].total += 1;
      byWard[wKey].by_type[e.signalType] = (byWard[wKey].by_type[e.signalType] || 0) + 1;
      if (e.routeId) {
        byWard[wKey].routes[e.routeId] = (byWard[wKey].routes[e.routeId] || 0) + 1;
      }
    }
    if (e.areaId && /^[a-z0-9_-]{2,40}$/.test(String(e.areaId))) {
      const aKey = String(e.areaId);
      if (!byArea[aKey]) byArea[aKey] = { area_id: aKey, total: 0, by_type: {}, routes: {} };
      byArea[aKey].total += 1;
      byArea[aKey].by_type[e.signalType] = (byArea[aKey].by_type[e.signalType] || 0) + 1;
      if (e.routeId) {
        byArea[aKey].routes[e.routeId] = (byArea[aKey].routes[e.routeId] || 0) + 1;
      }
    }
    if (e.routeId) {
      const rKey = String(e.routeId);
      if (!byRoute[rKey]) byRoute[rKey] = { route_id: rKey, total: 0, by_type: {} };
      byRoute[rKey].total += 1;
      byRoute[rKey].by_type[e.signalType] = (byRoute[rKey].by_type[e.signalType] || 0) + 1;
    }
  }

  return {
    schema_version: "arugil-rider-rollup/v1",
    provenance: "RIDER_REPORTED",
    disclosure:
      "Anonymized crowdsourced rider reports. Strictly separated from official GTFS timetables and MTC GPS telemetry.",
    window_days: days,
    generated_at_iso: new Date(nowMs).toISOString(),
    total_reports: (entries || []).length,
    by_ward: byWard,
    by_area: byArea,
    by_route: byRoute,
  };
}

/**
 * Validate and create a signal record (pure helper for both handler and unit tests).
 */
export async function processSignalSubmission(body, store, nowMs = Date.now()) {
  const signalType = String(body?.signalType || "").trim();
  const def = SIGNAL_DEFINITIONS[signalType];
  if (!def) {
    return { status: 400, payload: { error: `Unsupported signalType: ${signalType}` } };
  }

  const targetId = String(body?.targetId || "").trim().slice(0, 80);
  if (!targetId) {
    return { status: 400, payload: { error: "targetId is required" } };
  }

  const deviceHash = hashDeviceToken(body?.deviceToken || "anon", nowMs);
  const rl = await store.checkRateLimit(deviceHash, targetId, signalType, nowMs);
  if (!rl.allowed) {
    return { status: 429, payload: { error: rl.reason, rate_limited: true } };
  }

  const distM = haversineMeters(
    body?.userLat,
    body?.userLon,
    body?.targetLat,
    body?.targetLon
  );
  const proximity =
    distM != null && distM <= PROXIMITY_RADIUS_M ? "verified_nearby" : "remote";

  const rawArea = String(body?.areaId || "").trim().toLowerCase();
  const areaId = /^[a-z0-9_-]{2,40}$/.test(rawArea) ? rawArea : null;

  const entry = {
    id: crypto.randomBytes(6).toString("hex"),
    targetType: def.targetType,
    targetId,
    routeId: body?.routeId ? String(body.routeId).slice(0, 64) : null,
    stopId: body?.stopId ? String(body.stopId).slice(0, 64) : null,
    wardNo:
      body?.wardNo != null && Number.isFinite(Number(body.wardNo))
        ? Number(body.wardNo)
        : null,
    areaId,
    signalType,
    deviceHash,
    proximity,
    distanceM: distM != null ? Math.round(distM) : null,
    createdAtMs: nowMs,
    expiresAtMs: nowMs + def.ttlSec * 1000,
  };

  await store.saveSignal(entry, nowMs);
  const updatedConsensus = await store.getLiveSignals([targetId], nowMs);

  return {
    status: 201,
    payload: {
      ok: true,
      provenance: "RIDER_REPORTED",
      storage_mode: store.mode,
      proximity,
      ttl_sec: def.ttlSec,
      signals: updatedConsensus,
    },
  };
}

let singletonStore = null;
function getDefaultStore() {
  if (singletonStore) return singletonStore;
  const redisUrl = process.env.UPSTASH_REDIS_REST_URL || process.env.KV_REST_API_URL;
  const redisToken = process.env.UPSTASH_REDIS_REST_TOKEN || process.env.KV_REST_API_TOKEN;
  if (redisUrl && redisToken) {
    singletonStore = createUpstashSignalStore(redisUrl, redisToken);
  } else {
    singletonStore = createMemorySignalStore();
  }
  return singletonStore;
}

export default async function handler(req, res) {
  const store = getDefaultStore();
  res.setHeader("Content-Type", "application/json; charset=utf-8");

  if (req.method === "GET") {
    const mode = String(req.query?.mode || "live");
    if (mode === "rollup") {
      const days = Number(req.query?.days || 30);
      const rollup = await store.getCivicRollup(days, Date.now());
      res.setHeader("Cache-Control", "public, s-maxage=60, stale-while-revalidate=120");
      res.status(200).json({ ...rollup, storage_mode: store.mode });
      return;
    }

    const rawTargets = String(req.query?.targets || req.query?.target_id || "");
    const targetIds = rawTargets
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean)
      .slice(0, 30);
    const signals = await store.getLiveSignals(targetIds, Date.now());
    res.setHeader("Cache-Control", "public, s-maxage=10, stale-while-revalidate=20");
    res.status(200).json({
      schema_version: "arugil-live-signals/v1",
      provenance: "RIDER_REPORTED",
      storage_mode: store.mode,
      signals,
    });
    return;
  }

  if (req.method === "POST") {
    let body = req.body;
    if (typeof body === "string") {
      try {
        body = JSON.parse(body);
      } catch (_) {
        res.status(400).json({ error: "Invalid JSON body" });
        return;
      }
    }
    const result = await processSignalSubmission(body || {}, store, Date.now());
    res.status(result.status).json(result.payload);
    return;
  }

  res.status(405).json({ error: "Method Not Allowed" });
}
