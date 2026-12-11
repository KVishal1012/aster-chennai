/**
 * Vercel Serverless Function: GET /api/live
 *
 * Edge-cached (15s + 30s SWR) live Chennai transit proxy collapsing 6 upstream
 * Reclaim City open-feed requests into one compact normalized JSON payload.
 *
 * Strict Public Edition boundary: no Lab imports, no private credentials.
 */

const UPSTREAM_TIMEOUT_MS = 6500;

async function fetchJsonSafe(url, fallback) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), UPSTREAM_TIMEOUT_MS);
  try {
    const resp = await fetch(url, {
      signal: controller.signal,
      headers: { Accept: "application/json" },
    });
    if (!resp.ok) return fallback;
    return await resp.json();
  } catch (_) {
    return fallback;
  } finally {
    clearTimeout(timer);
  }
}

export function normalizeLivePayload({ sum, sp, al, alHist, vp, tu, nowMs = Date.now() }) {
  const etaMap = new Map();
  for (const e of (tu && tu.entity) || []) {
    const u = e && (e.tripUpdate || e.trip_update);
    if (!u) continue;
    const trip = u.trip || {};
    const veh = u.vehicle || {};
    const stus = u.stopTimeUpdate || u.stop_time_update || [];
    const first = Array.isArray(stus) && stus.length ? stus[0] : null;
    const arr =
      first && (first.arrival || first.departure)
        ? first.arrival || first.departure
        : {};
    const delaySec = arr.delay != null ? Number(arr.delay) : null;
    const etaTs = arr.time != null ? Number(arr.time) : null;
    const stopEtas = {};
    if (Array.isArray(stus)) {
      for (const stu of stus) {
        const sid = String(stu?.stopId || stu?.stop_id || "");
        if (!sid) continue;
        const a = stu.arrival || stu.departure || {};
        const ts = a.time != null ? Number(a.time) : null;
        const ds = a.delay != null ? Number(a.delay) : null;
        stopEtas[sid] = {
          etaTs: Number.isFinite(ts) && ts > 0 ? ts : null,
          delayMin: Number.isFinite(ds) ? Math.round(ds / 60) : null,
        };
      }
    }
    const info = {
      stopId: first ? String(first.stopId || first.stop_id || "") : "",
      delayMin: Number.isFinite(delaySec) ? Math.round(delaySec / 60) : null,
      etaIst:
        Number.isFinite(etaTs) && etaTs > 0
          ? new Date(etaTs * 1000).toLocaleTimeString("en-IN", {
              hour: "2-digit",
              minute: "2-digit",
              timeZone: "Asia/Kolkata",
            })
          : "",
      stopEtas,
    };
    if (trip.tripId || trip.trip_id) etaMap.set("t:" + (trip.tripId || trip.trip_id), info);
    if (veh.id || veh.label) etaMap.set("v:" + (veh.id || veh.label), info);
  }

  const buses = [];
  for (const e of (vp && vp.entity) || []) {
    const v = e && e.vehicle;
    const pos = v && v.position;
    if (!pos) continue;
    const lat = Number(pos.latitude);
    const lon = Number(pos.longitude);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue;
    const trip = v.trip || {};
    const veh = v.vehicle || {};
    const routeId = String(trip.routeId || trip.route_id || "");
    const tripId = String(trip.tripId || trip.trip_id || "");
    const vehId = String(veh.label || veh.id || e.id || "MTC");
    const rawSpeed = pos.speed != null ? Number(pos.speed) : null;
    const speedKmph =
      Number.isFinite(rawSpeed) && rawSpeed > 0
        ? rawSpeed <= 30
          ? Number((rawSpeed * 3.6).toFixed(1))
          : Number(rawSpeed.toFixed(1))
        : null;
    const eta = (tripId && etaMap.get("t:" + tripId)) || etaMap.get("v:" + vehId) || null;
    buses.push({
      routeId: routeId || "Unassigned",
      hasRoute: Boolean(routeId),
      vehId,
      lat: Number(lat.toFixed(5)),
      lon: Number(lon.toFixed(5)),
      speedKmph,
      delayMin: eta ? eta.delayMin : null,
      etaIst: eta ? eta.etaIst : "",
      stopId: eta ? eta.stopId : "",
      stopEtas: eta ? eta.stopEtas : null,
    });
  }
  buses.sort((a, b) => (b.hasRoute - a.hasRoute) || ((b.delayMin ?? -999) - (a.delayMin ?? -999)));

  const bottlenecks = ((sp && sp.features) || []).map((f) => {
    const p = f.properties || {};
    const coords = f.geometry && Array.isArray(f.geometry.coordinates) ? f.geometry.coordinates : [];
    const mid = coords.length ? coords[Math.floor(coords.length / 2)] : null;
    return {
      from_stop: p.from_stop || "Stop",
      to_stop: p.to_stop || "Stop",
      speed_now: p.speed_kmph_now,
      speed_typ: p.speed_kmph_typical,
      congestion: p.congestion,
      buses_hr: p.buses_last_hour ?? 0,
      lon: mid && mid.length >= 2 ? mid[0] : null,
      lat: mid && mid.length >= 2 ? mid[1] : null,
    };
  });

  const mapAlert = (f) => {
    const p = f.properties || {};
    const g =
      f.geometry && f.geometry.type === "GeometryCollection"
        ? (f.geometry.geometries || []).find((x) => x.type === "Point")
        : f.geometry;
    const startTs = p.start ? Number(p.start) : null;
    const dateIst =
      Number.isFinite(startTs) && startTs > 0
        ? new Date(startTs * 1000).toLocaleDateString("en-IN", {
            day: "2-digit",
            month: "short",
            timeZone: "Asia/Kolkata",
          })
        : "";
    return {
      type: String(p.type || "alert").replace(/_/g, " "),
      place: p.place || "Chennai",
      agency: p.agency || "Greater Chennai Traffic Police",
      text: p.text || "",
      source_url: p.source_url || "",
      dateIst,
      lon: g && g.type === "Point" ? g.coordinates[0] : null,
      lat: g && g.type === "Point" ? g.coordinates[1] : null,
    };
  };

  const alerts = ((al && al.features) || []).map(mapAlert);
  const recentAlerts = ((alHist && alHist.features) || []).map(mapAlert);

  const srcUpdated =
    sum?.datasets?.speeds?.freshness?.source_updated ||
    sum?.datasets?.alerts?.freshness?.source_updated;
  const fetchedAt = srcUpdated
    ? new Date(Number(srcUpdated) * 1000).toLocaleTimeString("en-IN", {
        hour: "2-digit",
        minute: "2-digit",
        timeZone: "Asia/Kolkata",
      }) + " IST"
    : new Date(nowMs).toLocaleTimeString("en-IN", {
        hour: "2-digit",
        minute: "2-digit",
        timeZone: "Asia/Kolkata",
      }) + " IST";

  return {
    schema_version: "arugil-live-proxy/v1",
    source: "reclaim.city",
    fetchedAt,
    summary: sum || null,
    bottlenecks,
    buses,
    alerts,
    recentAlerts,
  };
}

export default async function handler(req, res) {
  if (req.method && req.method !== "GET" && req.method !== "HEAD") {
    res.status(405).json({ error: "Method Not Allowed" });
    return;
  }

  const rawMinBuses = Number(req.query?.min_buses ?? 3);
  const minBuses = Number.isFinite(rawMinBuses)
    ? Math.max(1, Math.min(20, Math.round(rawMinBuses)))
    : 3;

  const [sum, sp, al, alHist, vp, tu] = await Promise.all([
    fetchJsonSafe("https://api.reclaim.city/traffic/v1/chennai", null),
    fetchJsonSafe(
      `https://api.reclaim.city/traffic/v1/chennai/speeds?sort=congested&min_buses=${minBuses}&limit=40`,
      { features: [] }
    ),
    fetchJsonSafe("https://api.reclaim.city/traffic/v1/chennai/alerts?limit=50", { features: [] }),
    fetchJsonSafe("https://api.reclaim.city/traffic/v1/chennai/alerts/history?limit=5", {
      features: [],
    }),
    fetchJsonSafe("https://maps.reclaim.city/mapsv2/rt/vehicle_positions.json", { entity: [] }),
    fetchJsonSafe("https://maps.reclaim.city/mapsv2/rt/trip_updates.json", null),
  ]);

  const payload = normalizeLivePayload({ sum, sp, al, alHist, vp, tu });
  res.setHeader("Cache-Control", "public, s-maxage=15, stale-while-revalidate=30");
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.status(200).json(payload);
}
