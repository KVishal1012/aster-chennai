/**
 * Unified Smart Search for Arugil V2.0:
 * Indexes MTC/Metro/Suburban routes, GTFS stops, GCC wards, and curated
 * Chennai nicknames / Tamil / Tanglish aliases (e.g. CMBT, T Nagar, OMR, கோயம்பேடு).
 */

import { formatRouteDisplayName } from "./store.js";

export const CHENNAI_ALIASES = [
  { id: "alias-cmbt", name: "Koyambedu (CMBT)", nameLocal: "கோயம்பேடு", lat: 13.0694, lon: 80.2059, terms: ["cmbt", "koyambedu", "koyembedu", "கோயம்பேடு", "bus terminus", "mofussil"] },
  { id: "alias-central", name: "Chennai Central / Park", nameLocal: "சென்ட்ரல்", lat: 13.0827, lon: 80.2707, terms: ["central", "mgr central", "mas", "park town", "periyamedu", "சென்ட்ரல்", "சென்னை சென்ட்ரல்"] },
  { id: "alias-tnagar", name: "T. Nagar / Panagal Park", nameLocal: "தி. நகர்", lat: 13.0418, lon: 80.2341, terms: ["t nagar", "tnagar", "thyagaraya nagar", "panagal park", "usman road", "pondibazaar", "pondy bazaar", "தி. நகர்", "தி நகர்"] },
  { id: "alias-adyar", name: "Adyar / Adyar Depot", nameLocal: "அடையாறு", lat: 13.0012, lon: 80.2565, terms: ["adyar", "adayar", "adyar depot", "indira nagar", "lb road", "அடையாறு"] },
  { id: "alias-guindy", name: "Guindy / Kathipara", nameLocal: "கிண்டி", lat: 13.0067, lon: 80.2206, terms: ["guindy", "kathipara", "alandur", "olympia", "கிண்டி", "கத்திப்பாரா"] },
  { id: "alias-velachery", name: "Velachery / Vijayanagar", nameLocal: "வேளச்சேரி", lat: 12.9791, lon: 80.2209, terms: ["velachery", "velacheri", "vijayanagar", "phoenix", "vlcy", "வேளச்சேரி"] },
  { id: "alias-omr", name: "OMR / Sholinganallur", nameLocal: "சோழிங்கநல்லூர் (OMR)", lat: 12.9010, lon: 80.2279, terms: ["omr", "it corridor", "sholinganallur", "solinganallur", "perungudi", "thoraipakkam", "சோழிங்கநல்லூர்"] },
  { id: "alias-annanagar", name: "Anna Nagar / Roundtana", nameLocal: "அண்ணா நகர்", lat: 13.0850, lon: 80.2101, terms: ["anna nagar", "annanagar", "roundtana", "thirumangalam", "tower park", "அண்ணா நகர்"] },
  { id: "alias-mountroad", name: "Anna Salai / Mount Road", nameLocal: "அண்ணா சாலை", lat: 13.0604, lon: 80.2640, terms: ["mount road", "anna salai", "spencer", "lic", "thousand lights", "அண்ணா சாலை"] },
  { id: "alias-parrys", name: "Broadway / Parry's Corner", nameLocal: "பிராட்வே / பாரிஸ்", lat: 13.0890, lon: 80.2856, terms: ["broadway", "parrys", "parry", "high court", "george town", "பாரிஸ்", "பிராட்வே"] },
  { id: "alias-egmore", name: "Egmore Station", nameLocal: "எழும்பூர்", lat: 13.0732, lon: 80.2609, terms: ["egmore", "ms", "ezhumbur", "எழும்பூர்"] },
  { id: "alias-tambaram", name: "Tambaram", nameLocal: "தாம்பரம்", lat: 12.9249, lon: 80.1000, terms: ["tambaram", "tbm", "sanatorium", "chromepet", "தாம்பரம்"] },
  { id: "alias-airport", name: "Chennai Airport / Meenambakkam", nameLocal: "விமான நிலையம்", lat: 12.9822, lon: 80.1636, terms: ["airport", "maa", "meenambakkam", "trisulam", "விமான நிலையம்"] },
  { id: "alias-mylapore", name: "Mylapore / Luz", nameLocal: "மயிலாப்பூர்", lat: 13.0339, lon: 80.2676, terms: ["mylapore", "luz", "kapaleeshwarar", "santhome", "மயிலாப்பூர்"] },
  { id: "alias-thiruvanmiyur", name: "Thiruvanmiyur / Tidel Park", nameLocal: "திருவான்மியூர்", lat: 12.9830, lon: 80.2594, terms: ["thiruvanmiyur", "tidel", "tidel park", "taramani", "திருவான்மியூர்"] },
  { id: "alias-porur", name: "Porur / DLF", nameLocal: "போரூர்", lat: 13.0382, lon: 80.1565, terms: ["porur", "dlf", "ramapuram", "valasaravakkam", "போரூர்"] },
  { id: "alias-ambattur", name: "Ambattur / OT", nameLocal: "அம்பத்தூர்", lat: 13.1143, lon: 80.1548, terms: ["ambattur", "ambattur ot", "ambattur estate", "avd", "அம்பத்தூர்"] },
];

function norm(s) {
  return String(s ?? "")
    .toLowerCase()
    .replace(/[.\-_/(),]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * Unified ranked search across routes, Chennai nicknames/localities, GTFS stops, and GCC wards.
 */
export function searchUnified({
  query,
  catalog = null,
  localities = [],
  wards = [],
  types = null,
  limit = 10,
}) {
  const raw = String(query ?? "").trim();
  const q = norm(raw);
  if (!q) return [];

  const allow = Array.isArray(types) && types.length ? new Set(types) : null;
  const results = [];
  const seenPlaceKeys = new Set();

  // 1. Routes (exact bus number match gets highest rank; deduplicated case-insensitively)
  if (!allow || allow.has("route")) {
    const bestRoutes = new Map();
    for (const r of (catalog && catalog.routes) || []) {
      const shortN = norm(r.short_name);
      const nameN = norm(r.name);
      const corrN = norm(r.corridor);
      let score = 0;
      if (shortN && shortN === q) score = 120;
      else if (shortN && shortN.startsWith(q)) score = 95;
      else if (corrN && corrN.includes(q)) score = 75;
      else if (nameN && nameN.includes(q)) score = 60;
      else if (shortN && shortN.includes(q)) score = 55;

      if (score > 0) {
        const dedupKey = `${r.operator || ""}:${shortN || norm(r.id)}:${nameN}`;
        const trips = Number(r.scheduled_trips || 0);
        const prev = bestRoutes.get(dedupKey);
        if (!prev || score > prev.score || (score === prev.score && trips > prev._trips)) {
          bestRoutes.set(dedupKey, {
            type: "route",
            id: r.id,
            title: String(r.short_name || r.id || "").toUpperCase(),
            subtitle: formatRouteDisplayName(r.name || r.corridor || r.operator),
            operator: r.operator,
            score,
            _trips: trips,
          });
        }
      }
    }
    for (const item of bestRoutes.values()) {
      delete item._trips;
      results.push(item);
    }
  }

  // 2. Curated Chennai nicknames & Tanglish/Tamil aliases
  if (!allow || allow.has("place")) {
    for (const a of CHENNAI_ALIASES) {
      const nameN = norm(a.name);
      const localN = norm(a.nameLocal);
      const exactTerm = a.terms.some((t) => norm(t) === q);
      const prefixTerm = a.terms.some((t) => norm(t).startsWith(q));
      const subTerm = a.terms.some((t) => norm(t).includes(q));
      let score = 0;
      if (exactTerm || nameN === q || localN === q) score = 110;
      else if (prefixTerm || nameN.startsWith(q) || localN.startsWith(q)) score = 90;
      else if (subTerm || nameN.includes(q) || localN.includes(q)) score = 70;

      if (score > 0) {
        seenPlaceKeys.add(norm(a.name.split("/")[0]));
        results.push({
          type: "place",
          id: a.id,
          title: a.name,
          subtitle: a.nameLocal,
          lat: a.lat,
          lon: a.lon,
          score,
        });
      }
    }

    // 3. Qualified localities gazetteer (localities.json)
    for (const loc of localities || []) {
      const nameN = norm(loc.name);
      const localN = norm(loc.name_local);
      if (seenPlaceKeys.has(nameN)) continue;
      let score = 0;
      if (nameN === q || localN === q) score = 105;
      else if (nameN.startsWith(q) || localN.startsWith(q)) score = 84;
      else if (nameN.includes(q) || localN.includes(q)) score = 64;

      if (score > 0 && Array.isArray(loc.center_wgs84) && loc.center_wgs84.length >= 2) {
        seenPlaceKeys.add(nameN);
        results.push({
          type: "place",
          id: loc.locality_id || loc.name,
          title: loc.name,
          subtitle: loc.name_local || "",
          lat: Number(loc.center_wgs84[1]),
          lon: Number(loc.center_wgs84[0]),
          score,
        });
      }
    }
  }

  // 4. GTFS Stops & Stations
  if (!allow || allow.has("stop")) {
    const seenStopNames = new Set();
    for (const s of (catalog && catalog.stops) || []) {
      const sName = norm(s.name);
      const sId = norm(s.id);
      let score = 0;
      if (sName === q || sId === q) score = 92;
      else if (sName.startsWith(q)) score = 72;
      else if (sName.includes(q) || sId.includes(q)) score = 50;

      if (score > 0) {
        const dedupKey = `${s.operator}:${sName}`;
        if (seenStopNames.has(dedupKey)) continue;
        seenStopNames.add(dedupKey);
        results.push({
          type: "stop",
          id: s.id,
          title: s.name,
          subtitle: s.operator === "CMRL_P1" ? "Metro Station" : s.operator === "SRR" ? "Suburban / MRTS" : "MTC Bus Stop",
          operator: s.operator,
          lat: s.lat,
          lon: s.lon,
          score,
        });
      }
    }
  }

  // 5. GCC Wards (if query is "ward 119" or a number 1..200)
  if (!allow || allow.has("ward")) {
    const wardMatch = raw.match(/^(?:ward\s*)?(\d{1,3})$/i);
    if (wardMatch) {
      const num = Number(wardMatch[1]);
      const w = (wards || []).find((x) => Number(x.ward_no) === num);
      if (w) {
        results.push({
          type: "ward",
          id: `ward-${num}`,
          wardNo: num,
          title: `Ward ${num} · ${w.zone_name || ""}`,
          subtitle: (w.localities || []).slice(0, 3).join(", ") || "GCC Ward (Civic Equity)",
          score: 88,
        });
      }
    }
  }

  results.sort((a, b) => b.score - a.score || a.title.localeCompare(b.title));
  return results.slice(0, limit);
}

export function searchPlacesAndStops({ query, catalog = null, localities = [], limit = 7 }) {
  return searchUnified({
    query,
    catalog,
    localities,
    wards: [],
    types: ["place", "stop"],
    limit,
  });
}
