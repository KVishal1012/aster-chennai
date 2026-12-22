/**
 * Vercel Serverless Function: GET / POST /api/push
 *
 * Zero-dependency Web Push (RFC 8291 aes128gcm + RFC 8292 VAPID ES256)
 * for opt-in Chennai commute & bottleneck alerts.
 *
 * Uses Upstash Redis / Vercel KV REST when configured, with an ephemeral
 * memory fallback for local dev & unit tests.
 */

import crypto from "node:crypto";

const SUB_TTL_SEC = 30 * 86400;
const MAX_STORED_SUBS = 2000;

export function base64UrlEncode(buf) {
  return Buffer.from(buf)
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/g, "");
}

export function base64UrlDecode(str) {
  const norm = String(str || "")
    .replace(/-/g, "+")
    .replace(/_/g, "/");
  const pad = norm.length % 4 === 0 ? "" : "=".repeat(4 - (norm.length % 4));
  return Buffer.from(norm + pad, "base64");
}

function hashEndpointId(endpoint) {
  return crypto
    .createHash("sha256")
    .update(String(endpoint || ""))
    .digest("hex")
    .slice(0, 24);
}

function haversineMeters(lat1, lon1, lat2, lon2) {
  const a1 = Number(lat1);
  const o1 = Number(lon1);
  const a2 = Number(lat2);
  const o2 = Number(lon2);
  if (![a1, o1, a2, o2].every(Number.isFinite)) return Infinity;
  const toRad = (d) => (d * Math.PI) / 180;
  const dLat = toRad(a2 - a1);
  const dLon = toRad(o2 - o1);
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(a1)) * Math.cos(toRad(a2)) * Math.sin(dLon / 2) ** 2;
  return 2 * 6371000 * Math.asin(Math.min(1, Math.sqrt(h)));
}

/**
 * Sign a VAPID ES256 JWT (RFC 8292) using pure Node crypto (zero npm deps).
 */
export function signVapidJwt({
  endpoint,
  subject = "mailto:hello@arugil.in",
  vapidPublicKey,
  vapidPrivateKey,
  nowSec = Math.floor(Date.now() / 1000),
}) {
  const aud = new URL(endpoint).origin;
  const headerB64 = base64UrlEncode(JSON.stringify({ typ: "JWT", alg: "ES256" }));
  const payloadB64 = base64UrlEncode(
    JSON.stringify({ aud, exp: nowSec + 12 * 3600, sub: subject })
  );
  const signingInput = `${headerB64}.${payloadB64}`;

  const pubRaw = base64UrlDecode(vapidPublicKey);
  if (pubRaw.length !== 65 || pubRaw[0] !== 0x04) {
    throw new Error("Invalid VAPID public key (expected 65-byte uncompressed P-256 point)");
  }
  const x = base64UrlEncode(pubRaw.subarray(1, 33));
  const y = base64UrlEncode(pubRaw.subarray(33, 65));
  const d = base64UrlEncode(base64UrlDecode(vapidPrivateKey));

  const privKey = crypto.createPrivateKey({
    key: { kty: "EC", crv: "P-256", x, y, d },
    format: "jwk",
  });
  const sig = crypto.sign("sha256", Buffer.from(signingInput), {
    key: privKey,
    dsaEncoding: "ieee-p1363",
  });
  return `${signingInput}.${base64UrlEncode(sig)}`;
}

/**
 * Encrypt Web Push payload using RFC 8291 (aes128gcm content encoding).
 */
export function encryptPushPayload({ payloadText, p256dh, auth }) {
  const uaPublic = base64UrlDecode(p256dh);
  const authSecret = base64UrlDecode(auth);
  if (uaPublic.length !== 65 || uaPublic[0] !== 0x04) {
    throw new Error("Invalid subscription p256dh key");
  }
  if (authSecret.length !== 16) {
    throw new Error("Invalid subscription auth secret");
  }

  const ecdh = crypto.createECDH("prime256v1");
  ecdh.generateKeys();
  const asPublic = ecdh.getPublicKey();
  const sharedSecret = ecdh.computeSecret(uaPublic);
  const salt = crypto.randomBytes(16);

  const keyInfo = Buffer.concat([
    Buffer.from("WebPush: info\x00", "utf8"),
    uaPublic,
    asPublic,
  ]);
  const ikm = Buffer.from(
    crypto.hkdfSync("sha256", sharedSecret, authSecret, keyInfo, 32)
  );
  const cek = Buffer.from(
    crypto.hkdfSync(
      "sha256",
      ikm,
      salt,
      Buffer.from("Content-Encoding: aes128gcm\x00", "utf8"),
      16
    )
  );
  const nonce = Buffer.from(
    crypto.hkdfSync(
      "sha256",
      ikm,
      salt,
      Buffer.from("Content-Encoding: nonce\x00", "utf8"),
      12
    )
  );

  const plaintext = Buffer.concat([
    Buffer.from(String(payloadText || ""), "utf8"),
    Buffer.from([0x02]),
  ]);
  const cipher = crypto.createCipheriv("aes-128-gcm", cek, nonce);
  const ciphertext = Buffer.concat([
    cipher.update(plaintext),
    cipher.final(),
    cipher.getAuthTag(),
  ]);

  const header = Buffer.alloc(21);
  salt.copy(header, 0);
  header.writeUInt32BE(4096, 16);
  header.writeUInt8(asPublic.length, 20);
  return Buffer.concat([header, asPublic, ciphertext]);
}

/**
 * Match live slow bottlenecks (<= 12 km/h) or traffic police alerts near a subscriber's saved stops/corridors.
 */
export function matchSubscriptionAlerts(sub, bottlenecks = [], alerts = [], radiusM = 2000) {
  const anchors = Array.isArray(sub?.corridors) ? sub.corridors : [];
  const matchedBottlenecks = [];
  const matchedAlerts = [];

  for (const anchor of anchors) {
    if (!Number.isFinite(Number(anchor?.lat)) || !Number.isFinite(Number(anchor?.lon))) continue;
    for (const b of bottlenecks || []) {
      const spd = Number(b?.speed_now ?? b?.speed_kmph_now);
      if (!Number.isFinite(spd) || spd <= 0 || spd > 12) continue;
      const d = haversineMeters(anchor.lat, anchor.lon, b.lat, b.lon);
      if (d <= radiusM) {
        matchedBottlenecks.push({
          anchorName: anchor.name || "Your stop",
          fromStop: b.from_stop || "Corridor",
          toStop: b.to_stop || "",
          speedNow: Number(spd.toFixed(1)),
          distanceM: Math.round(d),
        });
      }
    }
    for (const a of alerts || []) {
      const d = haversineMeters(anchor.lat, anchor.lon, a?.lat, a?.lon);
      if (d <= radiusM) {
        matchedAlerts.push({
          anchorName: anchor.name || "Your stop",
          place: a.place || "Chennai",
          text: a.text || a.type || "Traffic alert",
          distanceM: Math.round(d),
        });
      }
    }
  }

  matchedBottlenecks.sort((a, b) => a.speedNow - b.speedNow);
  matchedAlerts.sort((a, b) => a.distanceM - b.distanceM);

  if (!matchedBottlenecks.length && !matchedAlerts.length) {
    return null;
  }

  const isTa = sub?.lang === "ta";
  const topB = matchedBottlenecks[0];
  const topA = matchedAlerts[0];
  if (topB) {
    return {
      title: isTa ? "அருகில் · போக்குவரத்து எச்சரிக்கை" : "Arugil · Commute Corridor Alert",
      body: isTa
        ? `${topB.anchorName} அருகே மெதுவான போக்குவரத்து: ${topB.fromStop} (${topB.speedNow} கி.மீ/மணி).`
        : `Slow corridor near ${topB.anchorName}: ${topB.fromStop} (${topB.speedNow} km/h). Consider Metro/Suburban.`,
      url: "/?mode=commute&sub=trip",
      tag: "arugil-corridor-alert",
    };
  }
  return {
    title: isTa ? "அருகில் · காவல்துறை எச்சரிக்கை" : "Arugil · Traffic Police Alert",
    body: isTa
      ? `${topA.anchorName} அருகே (${topA.place}): ${topA.text}`
      : `Alert near ${topA.anchorName} (${topA.place}): ${topA.text}`,
    url: "/?mode=commute",
    tag: "arugil-police-alert",
  };
}

export function createMemoryPushStore() {
  const subs = new Map();
  return {
    mode: "ephemeral_memory",
    async upsert(record) {
      if (subs.size >= MAX_STORED_SUBS && !subs.has(record.subId)) {
        const oldest = subs.keys().next().value;
        if (oldest) subs.delete(oldest);
      }
      subs.set(record.subId, record);
    },
    async remove(subId) {
      subs.delete(subId);
    },
    async listAll() {
      return [...subs.values()];
    },
    async count() {
      return subs.size;
    },
  };
}

function createUpstashPushStore(url, token) {
  const baseUrl = url.replace(/\/+$/, "");
  const indexKey = "arugil:push:ids";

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
    async upsert(record) {
      await Promise.all([
        redisCmd(["SET", `arugil:push:sub:${record.subId}`, JSON.stringify(record), "EX", String(SUB_TTL_SEC)]),
        redisCmd(["SADD", indexKey, record.subId]),
      ]);
    },
    async remove(subId) {
      await Promise.all([
        redisCmd(["DEL", `arugil:push:sub:${subId}`]),
        redisCmd(["SREM", indexKey, subId]),
      ]);
    },
    async listAll() {
      const ids = (await redisCmd(["SMEMBERS", indexKey])) || [];
      if (!ids.length) return [];
      const keys = ids.slice(0, 500).map((id) => `arugil:push:sub:${id}`);
      const rawList = (await redisCmd(["MGET", ...keys])) || [];
      const out = [];
      for (const raw of rawList) {
        if (!raw) continue;
        try {
          out.push(JSON.parse(raw));
        } catch (_) {}
      }
      return out;
    },
    async count() {
      return Number((await redisCmd(["SCARD", indexKey])) || 0);
    },
  };
}

function isValidHttpsEndpoint(urlStr) {
  try {
    const u = new URL(String(urlStr || ""));
    return u.protocol === "https:";
  } catch (_) {
    return false;
  }
}

export async function processPushAction(
  body,
  store,
  {
    vapidPublicKey = process.env.VAPID_PUBLIC_KEY || "",
    vapidPrivateKey = process.env.VAPID_PRIVATE_KEY || "",
    vapidSubject = process.env.VAPID_SUBJECT || "mailto:hello@arugil.in",
    cronSecret = process.env.CRON_SECRET || "",
    authHeader = "",
    fetchImpl = fetch,
    nowMs = Date.now(),
  } = {}
) {
  const action = String(body?.action || "").trim();

  if (action === "subscribe") {
    const sub = body?.subscription;
    if (!sub || !isValidHttpsEndpoint(sub.endpoint) || !sub.keys?.p256dh || !sub.keys?.auth) {
      return { status: 400, payload: { error: "Valid push subscription (https endpoint + p256dh + auth) is required" } };
    }
    const subId = hashEndpointId(sub.endpoint);
    const corridors = Array.isArray(body?.corridors)
      ? body.corridors
          .filter((c) => Number.isFinite(Number(c?.lat)) && Number.isFinite(Number(c?.lon)))
          .slice(0, 8)
          .map((c) => ({
            name: String(c.name || "Saved Stop").slice(0, 64),
            lat: Number(c.lat),
            lon: Number(c.lon),
          }))
      : [];
    const routes = Array.isArray(body?.routes)
      ? body.routes.slice(0, 10).map((r) => String(r).slice(0, 32))
      : [];
    const peakWindow = ["am", "pm", "both"].includes(body?.peakWindow) ? body.peakWindow : "both";
    const lang = body?.lang === "ta" ? "ta" : "en";

    await store.upsert({
      subId,
      subscription: {
        endpoint: sub.endpoint,
        keys: { p256dh: String(sub.keys.p256dh), auth: String(sub.keys.auth) },
      },
      corridors,
      routes,
      peakWindow,
      lang,
      updatedAtMs: nowMs,
    });
    return {
      status: 201,
      payload: { ok: true, subId, storage_mode: store.mode },
    };
  }

  if (action === "unsubscribe") {
    const endpoint = body?.endpoint || body?.subscription?.endpoint || "";
    if (!endpoint) {
      return { status: 400, payload: { error: "endpoint is required to unsubscribe" } };
    }
    const subId = hashEndpointId(endpoint);
    await store.remove(subId);
    return { status: 200, payload: { ok: true, removed: subId } };
  }

  if (action === "dispatch") {
    const expected = cronSecret ? `Bearer ${cronSecret}` : "";
    if (!expected || authHeader !== expected) {
      return { status: 401, payload: { error: "Unauthorized dispatch request" } };
    }
    if (!vapidPublicKey || !vapidPrivateKey) {
      return { status: 503, payload: { error: "VAPID keys are not configured" } };
    }

    const subs = await store.listAll();
    if (!subs.length) {
      return { status: 200, payload: { ok: true, subscribers: 0, matched: 0, dispatched: 0, pruned: 0 } };
    }

    // Fetch current speeds & alerts once for all subscribers
    const [spResp, alResp] = await Promise.all([
      fetchImpl("https://api.reclaim.city/traffic/v1/chennai/speeds?sort=congested&min_buses=3&limit=40")
        .then((r) => (r.ok ? r.json() : { features: [] }))
        .catch(() => ({ features: [] })),
      fetchImpl("https://api.reclaim.city/traffic/v1/chennai/alerts?limit=50")
        .then((r) => (r.ok ? r.json() : { features: [] }))
        .catch(() => ({ features: [] })),
    ]);

    const bottlenecks = (spResp?.features || []).map((f) => {
      const p = f.properties || {};
      const coords = Array.isArray(f.geometry?.coordinates) ? f.geometry.coordinates : [];
      const mid = coords.length ? coords[Math.floor(coords.length / 2)] : null;
      return {
        from_stop: p.from_stop || "Stop",
        to_stop: p.to_stop || "Stop",
        speed_now: p.speed_kmph_now,
        lon: mid && mid.length >= 2 ? mid[0] : null,
        lat: mid && mid.length >= 2 ? mid[1] : null,
      };
    });
    const alerts = (alResp?.features || []).map((f) => {
      const p = f.properties || {};
      const g =
        f.geometry?.type === "GeometryCollection"
          ? (f.geometry.geometries || []).find((x) => x.type === "Point")
          : f.geometry;
      return {
        type: String(p.type || "alert").replace(/_/g, " "),
        place: p.place || "Chennai",
        text: p.text || "",
        lon: g?.type === "Point" ? g.coordinates[0] : null,
        lat: g?.type === "Point" ? g.coordinates[1] : null,
      };
    });

    let matched = 0;
    let dispatched = 0;
    let pruned = 0;
    for (const rec of subs) {
      const alertPayload = matchSubscriptionAlerts(rec, bottlenecks, alerts);
      if (!alertPayload) continue;
      matched += 1;
      try {
        const jwt = signVapidJwt({
          endpoint: rec.subscription.endpoint,
          subject: vapidSubject,
          vapidPublicKey,
          vapidPrivateKey,
        });
        const bodyBuf = encryptPushPayload({
          payloadText: JSON.stringify(alertPayload),
          p256dh: rec.subscription.keys.p256dh,
          auth: rec.subscription.keys.auth,
        });
        const pushResp = await fetchImpl(rec.subscription.endpoint, {
          method: "POST",
          headers: {
            TTL: "1800",
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            Authorization: `vapid t=${jwt}, k=${vapidPublicKey}`,
          },
          body: bodyBuf,
        });
        if (pushResp.status === 404 || pushResp.status === 410) {
          await store.remove(rec.subId);
          pruned += 1;
        } else if (pushResp.ok || pushResp.status === 201 || pushResp.status === 202) {
          dispatched += 1;
        }
      } catch (_) {}
    }

    return {
      status: 200,
      payload: { ok: true, subscribers: subs.length, matched, dispatched, pruned },
    };
  }

  return { status: 400, payload: { error: `Unsupported action: ${action}` } };
}

let singletonPushStore = null;
function getDefaultPushStore() {
  if (singletonPushStore) return singletonPushStore;
  const redisUrl = process.env.UPSTASH_REDIS_REST_URL || process.env.KV_REST_API_URL;
  const redisToken = process.env.UPSTASH_REDIS_REST_TOKEN || process.env.KV_REST_API_TOKEN;
  if (redisUrl && redisToken) {
    singletonPushStore = createUpstashPushStore(redisUrl, redisToken);
  } else {
    singletonPushStore = createMemoryPushStore();
  }
  return singletonPushStore;
}

export default async function handler(req, res) {
  const store = getDefaultPushStore();
  res.setHeader("Content-Type", "application/json; charset=utf-8");

  if (req.method === "GET") {
    const pub = process.env.VAPID_PUBLIC_KEY || "";
    const priv = process.env.VAPID_PRIVATE_KEY || "";
    res.setHeader("Cache-Control", "public, s-maxage=60, stale-while-revalidate=120");
    res.status(200).json({
      schema_version: "arugil-push/v1",
      enabled: Boolean(pub && priv),
      vapidPublicKey: pub || null,
      storage_mode: store.mode,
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
    const result = await processPushAction(body || {}, store, {
      authHeader: req.headers?.authorization || "",
    });
    res.status(result.status).json(result.payload);
    return;
  }

  res.status(405).json({ error: "Method Not Allowed" });
}
