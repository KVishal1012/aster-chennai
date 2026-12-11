# Arugil (அருகில்) V2.0 — Product & Architecture Specification

**Status:** Draft (Agreed via V2.0 Design Interview)  
**Scope:** Chennai (`cities/chennai/`), multi-city compatible via `core/`  
**Hosting:** Vercel Primary (Static PWA + Serverless APIs) with graceful static/offline degradation

---

## 1. Strategic Vision

**Arugil V2.0** evolves from a ward-level civic transit explorer (V1.0) into an **Everyday Chennai Commuter Companion** backed by a **Civic Evidence Flywheel**:

- **For daily riders:** Open the app and immediately see nearby stops, live road-calibrated MTC bus ETAs, scheduled CMRL Metro / Suburban / MRTS countdowns, live linear route strips, and saved Home/Work commute cards.
- **For the community:** Tap 1-second anonymous rider signals (*Crowded*, *Ghost bus*, *AC working*, *Stop blocked*) to help fellow riders in real time.
- **For RWAs, planners & civic advocacy:** Anonymized rider signals roll up (strictly separated from official GTFS and GPS telemetry) into 7/30-day ward and route summaries that auto-populate copy-ready CUMTA / MTC / GCC memos and printable Ward Transit Briefs.

### Explicit Non-Goals for V2.0 (Deferred to V2.1+)
- A-to-B multi-modal trip routing engine
- Street-network walksheds and turn-by-turn walking directions
- Mandatory user authentication / accounts
- Background Web Push notification workers
- Bengaluru or other city public launches (multi-city contract remains preserved)

---

## 2. Information Architecture & Dual-Mode UX

V2.0 shares a single full-bleed map canvas across **two top-level modes**:

1. **Commute Mode (Default Landing View)**
   - Mobile-first bottom sheet (desktop floating glass drawer) anchored to GPS or selected locality.
   - **Unified Smart Search** at the top: matches MTC route numbers (`21G`, `570`, `M70`), stops, CMRL/MRTS/Suburban stations, wards, and Chennai nicknames / Tamil / Tanglish aliases (e.g., `CMBT` ↔ `Koyambedu` ↔ `கோயம்பேடு`, `T Nagar` ↔ `Thyagaraya Nagar`).
   - **Live "Near Me" Departure Board:** Nearest multi-modal stops within walking radius showing MTC live ETAs alongside CMRL Metro and Southern Railway Suburban/MRTS countdowns.
   - **Saved Stops & "My Commute" Cards:** Pin Home/Work stops and favorite routes locally (`localStorage` / `IndexedDB`, zero login) for 1-tap arrival status, bunching warnings, and active corridor traffic/police alerts.
   - **Live Route Strip & Bus Tracker:** Tap any bus or route for a linear stop-by-stop timeline displaying live bus positions, road-calibrated stop ETAs, headway gaps, bunching alerts, and active rider signals.
   - **In-App Watch Alerts:** Visual/haptic indicators when actively watching an approaching bus or commute corridor.

2. **Civic Equity Mode (One-Tap Tab Switch)**
   - Preserves the full V1.0 200-Ward GCC choropleth, Outer-CMA 1 km grid, WorldPop equity metrics, opt-in CMRL Phase 2 overlay, 3D Buildings twin, rolling 30-day live MTC reliability archive, CSV/GeoJSON exports, and printable Ward Transit Briefs.
   - **New in V2.0:** Displays a strictly separated **"Rider-Reported" (7/30-day)** summary badge per ward and route, and auto-populates recurring rider issues into copy-ready CUMTA / MTC / GCC memos and Ward Brief addenda.

---

## 3. Core Evidence Rules (Carried Forward & Extended)

All V1.0 ASTER evidence guarantees remain mandatory:
1. **No invented data:** Missing schedules, unmapped stops, or stale feeds remain explicitly disclosed—never silently dropped or shown as `0`.
2. **Operating vs. planned stays separate:** CMRL Phase 1 operating service is never merged with planned CMRL Phase 2 stations.
3. **Strict three-way provenance separation:**
   - `SCHEDULED` — Static GTFS timetables & official CMRL headways
   - `LIVE GPS` — Observed MTC `vehicle_positions` / `trip_updates` & road-calibrated ETAs
   - `RIDER-REPORTED` — Crowdsourced commuter signals (always displayed with count and recency, e.g., *"3 riders · 4m ago"*, never blended into GTFS or GPS telemetry scores)
4. **Public/Lab isolation:** `core/boundary_check.py` is extended to audit `api/` serverless functions in addition to `dist-public/`, failing closed if any Lab-only module or unverified source leaks.

---

## 4. Technical Architecture

### 4.1 Frontend: Modular Vanilla ES Modules
Refactor the monolithic `ui/public.js` (1,800+ lines) and inline JS/HTML in `public/build_public.py` into clean, zero-bundler ES modules:

```text
ui/
├── core/
│   ├── store.js            # Lightweight reactive state store + URL sync
│   ├── i18n.js             # English + Tamil (தமிழ்) dictionary & formatter
│   └── search_index.js     # Unified route/stop/ward/Tamil/Tanglish alias search
├── commute/
│   ├── near_me.js          # GPS-anchored multi-modal departure board
│   ├── route_strip.js      # Linear stop-by-stop live bus & bunching timeline
│   ├── saved_commutes.js   # LocalStorage/IndexedDB pinned stops & commute cards
│   └── watch_alerts.js     # In-app arrival & corridor alert watcher
├── signals/
│   ├── signals_client.js   # 1-tap rider check-in UI + /api/signals client
│   └── civic_rollup.js     # 7/30-day ward/route rollup cards + memo hook
├── equity/
│   ├── ward_explorer.js    # V1.0 200-ward inspector, compare bar, briefs, exports
│   └── reliability.js      # Rolling 30-day MTC reliability archive panel
├── map/
│   ├── bus_calibration.js  # Existing road-calibrated MTC ETA engine
│   ├── map2d.js            # Shared Leaflet canvas (commute + equity layers)
│   └── map3d.js / hub3d.js # Existing 3D twin modules
```

### 4.2 Hybrid Static + Lightweight Vercel API
Keep precomputed `data-public/` static bundles on Vercel CDN and add two minimal serverless endpoints under `api/`:

1. **`GET /api/live`** *(Edge-cached, `s-maxage=15, stale-while-revalidate=30`)*
   - Collapses the 6 upstream `reclaim.city` requests (traffic summary, congested road speeds, police alerts, alert history, `vehicle_positions.json`, `trip_updates.json`) into **one normalized, compact JSON payload**.
   - Protects clients from upstream CORS issues or transient blips and reduces mobile radio/battery overhead.
   - Client blends `/api/live` with offline-cached static GTFS (`transit_catalog`) and official CMRL headways to compute the Near Me board and Route Strip.

2. **`GET / POST /api/signals`** *(Vercel Function + Upstash Redis + Postgres/Rollup)*
   - **Live ephemeral state (Upstash Redis with TTL):**
     - Bus/trip signals (`crowded`, `ghost_bus`, `ac_working`, `ac_off`): **15–30 min TTL**
     - Stop signals (`stop_blocked`, `no_shelter`, `unsafe_lighting`, `waterlogged`): **2–6 hr TTL**
   - **Identity, Trust & Anti-Spam (Frictionless Anonymous):**
     - No login required.
     - Anonymous per-browser device token (hashed server-side with rotating salt) + per-device rate limiting.
     - Soft GPS proximity check (~500 m of target stop/bus); remote submissions are either down-weighted or clearly flagged.
     - UI always renders consensus count + freshness (e.g., *"3 riders reported Crowded · 4m ago"*).
   - **Civic Rollup (Postgres / scheduled JSON snapshot):**
     - Periodically aggregates anonymized counts by `ward_no`, `route_id`, `stop_id`, and `signal_type` over rolling 7-day and 30-day windows.
     - Served as a compact static/cached JSON consumed by Civic Equity mode and Ward Transit Briefs.

### 4.3 Graceful Degradation (Offline & Static Mirrors)
- **Vercel Primary:** Full V2.0 experience (`/api/live` + `/api/signals` + static PWA).
- **Offline / Static Mirror (e.g., GitHub Pages):**
  - If `/api/live` is unreachable, automatically falls back to direct `reclaim.city` fetches (when online) or cached static GTFS schedules (when offline).
  - If `/api/signals` is unavailable, hides check-in submission controls and shows a clear *"Offline / Read-only"* indicator.

---

## 5. Phased Rollout Plan

### Milestone 1 (M1) — Modular Frontend, Commute Mode & Live Route Strip
- Refactor `ui/public.js` and `public/build_public.py` into ES modules (`ui/core/`, `ui/commute/`, `ui/equity/`, `ui/map/`) with unit tests preserved.
- Implement the top-level **Commute** (default) vs. **Civic Equity** mode switch sharing one map canvas.
- Build the **Live "Near Me" Departure Board** (MTC live GPS/ETAs + CMRL & Suburban/MRTS scheduled countdowns, badged `LIVE GPS` vs `SCHEDULED`).
- Build the **Live Route Strip & Bus Tracker** (stop-by-stop timeline, live buses, stop ETAs, headway gaps, bunching alerts).
- Ensure full English + Tamil (`தமிழ்`) parity across all new Commute views.

### Milestone 2 (M2) — Edge Live Proxy, Saved Commutes & Smart Search
- Add `GET /api/live` Vercel Function with 15s edge caching and graceful client-side fallback.
- Build **Saved Stops & "My Commute" Cards** (pin Home/Work stops & favorite routes locally with corridor traffic/police alert badges + **In-App Watch Alerts**).
- Build **Unified Smart Search** indexing routes, stops, stations, wards, and curated Chennai nicknames / Tamil / Tanglish aliases (expanding `cities/chennai/localities.json`).
- Update `core/boundary_check.py` to cover `api/` routes and verify Vercel deployment.

### Milestone 3 (M3) — Crowdsourced Rider Signals & Civic Evidence Flywheel
- Provision serverless TTL store (Upstash Redis) and rollup store for `GET / POST /api/signals`.
- Implement 1-tap anonymous rider check-in UI with soft GPS proximity (~500 m), per-device rate limits, TTL expiry, and consensus badges (`"N riders · Xm ago"`).
- Build the **7/30-day Civic Rollup** pipeline and surface *"Rider-Reported"* summaries strictly separated from GTFS/GPS scores in Civic Equity mode.
- Wire recurring ward/route rider reports into copy-ready CUMTA / MTC / GCC memos and printable Ward Transit Briefs.
