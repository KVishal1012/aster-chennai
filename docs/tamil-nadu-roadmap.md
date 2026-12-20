# Arugil (அருகில்) — Tamil Nadu Expansion Roadmap

**Strategic Direction:** Deepen **Chennai** first (V2.0–V2.1), then expand across **Tamil Nadu** — **not Bengaluru**.  
All V2.x core engines (`public/transfer_graph.py`, `ui/commute/departures.js`, `ui/commute/route_strip.js`, `ui/commute/trip_planner.js`, `ui/signals/`) are strictly city-agnostic and operate on `city.config.json` + qualified GTFS feeds.

---

## Expansion Sequence

### Phase 1 — Chennai (Active Production: V2.0 → V2.1)
- **Operators:** MTC (live GPS + GTFS), CMRL Metro Phase 1 (official headways + GTFS; Phase 2 strictly separate), Southern Railway Suburban & MRTS.
- **Capabilities:** Near Me multi-modal board, Live Route Strip & bunching detection, Unified Smart Search (EN + தமிழ் + Tanglish), Saved Commutes & Watch Alerts, 1-tap Rider Signals + 30-day Civic Rollups, and V2.1 A-to-B Multi-Modal Trip Planner with live reliability & corridor warnings.

### Phase 2 — Coimbatore (`cities/coimbatore/` · V2.2 / V3.0)
- **Jurisdiction:** Coimbatore City Municipal Corporation (CCMC) wards (`EPSG:32643`, WGS 84 / UTM Zone 43N).
- **Operators:** TNSTC Coimbatore Division town buses, Southern Railway Coimbatore suburban/commuter rail, and opt-in planned Coimbatore Metro overlay (strictly separated from operating service).
- **Local Aliases:** Gandhipuram, Ukkadam, Singanallur, RS Puram, Peelamedu, Avinashi Road, Pollachi Road (`காந்திபுரம்`, `உக்கடம்`, `பீளமேடு`).

### Phase 3 — Madurai (`cities/madurai/`)
- **Jurisdiction:** Madurai Municipal Corporation wards (`EPSG:32644`).
- **Operators:** TNSTC Madurai Division town buses, Southern Railway Madurai Junction corridors, Mattuthavani (MGR) / Periyar / Arapalayam bus hubs (`மாட்டுத்தாவணி`, `பெரியார்`, `ஆரப்பாளையம்`).

### Phase 4 — Tiruchirappalli (Trichy) & Salem (`cities/trichy/`, `cities/salem/`)
- **Operators:** TNSTC Kumbakonam (Trichy region) & TNSTC Salem town buses, Chathiram / Central Bus Stand / Srirangam / Salem New Bus Stand hubs.

### Phase 5 — Tamil Nadu Intercity Layer (TNSTC / SETC + Rail)
- Connect city packs with intercity corridors (`SETC`, `TNSTC Villupuram/Coimbatore/Madurai/Salem`, Southern Railway Express/MEMU) anchored at Kilambakkam (KCBT), Koyambedu (CMBT), Mattuthavani, and Gandhipuram.

---

## Multi-City Reuse Checklist (For Each New TN City)
1. Create `cities/<tn-city>/city.config.json`, `sources.json`, `presets.json`, `localities.json` (with Tamil + Tanglish aliases).
2. Add source acquisition adapters with SHA-256 receipts (`acquire_gtfs.py`, `acquire_wards.py`).
3. Run `public/build_public.py` — automatically generates `wards_summary.json`, `transit_catalog.json`, `transfer_graph.json`, and PWA assets while passing `core/boundary_check.py`.
4. Add a Tamil Nadu city switcher in the Arugil header once Coimbatore is qualified.
