# ASTER — Chennai

**Transit & Population-Weighted Equity Civic Intelligence Twin (Lab-First, Multi-City Ready)**

ASTER Chennai adapts the [ASTER](https://github.com/KVishal1012/toronto_network_analysis) evidence-first civic twin architecture to Chennai’s multi-modal public transit network (**MTC**, **CMRL Metro**, **Southern Railway Suburban**, and **MRTS**) paired with **Population-Weighted Transit Equity** (WorldPop / ward density).

> **Status:** Stage 1–3 implemented (`chennai_unified_gtfs`, `gcc_wards_200`, and `worldpop_india_100m` qualified with SHA-256 receipts; `EPSG:32644` multi-modal GTFS + Outer-CMA screening, printable Ward Transit Briefs, CMRL Phase 2 planned comparison layer, and `dist-public/` static build passing `core/boundary_check.py`).

---

## Core Civic Question

*Across Chennai’s 200 Greater Chennai Corporation (GCC) wards and metropolitan growth corridors, how close do residents actually live to frequent multi-modal transit (MTC + CMRL + Suburban/MRTS) across weekday peaks, weekends, and late evenings—and what is missing from official schedules and maps?*

---

## Staged Audience & Two Editions

Following the ASTER two-edition boundary ([docs/editions.md](docs/editions.md)):

1. **Stage 1 — ASTER Lab (Personal Research Twin, local on Mac):** DuckDB snapshot ledger, `EPSG:32644` deterministic spatial screening, multi-modal GTFS frequency & transfer audits, WorldPop population-weighted coverage, and optional Lab-only experiments (GTFS-RT scheduled-vs-observed polling, 3D study windows).
2. **Stage 2 — RWA & Civic Group Beta:** Ward & locality comparisons, local first/last-mile observation notes, and printable **Ward Transit Brief PDFs** for CUMTA / MTC / GCC ward submissions.
3. **Stage 3 — Urban Planners & Journalists:** Full exclusion & completeness ledger (missing stop times, ghost routes, Phase 1 vs. planned Phase 2 gaps, North vs. South equity ratios) with reproducible JSON/CSV exports and SHA-256 receipts.
4. **Stage 4 — ASTER Chennai Public (Everyday Residents):** Zero-backend, mobile-first static explorer with fast Android/4G load times and optional English + Tamil locality/stop search.

---

## Repository Structure (Multi-City Ready)

City-agnostic logic lives in `core/` while all Chennai-specific configuration, source manifests, presets, and adapters live in `cities/chennai/`. See [docs/multi-city-contract.md](docs/multi-city-contract.md).

```text
aster-chennai/
├── core/                      # City-agnostic engine, contracts, receipts & boundary checks
├── cities/
│   └── chennai/               # Self-contained Chennai City Pack
│       ├── city.config.json   # EPSG:32644, bbox, operators, windows, companion modules
│       ├── sources.json       # Source qualification ledger (licences, receipts, gates)
│       ├── presets.json       # Study presets (North Chennai, Central, Velachery, OMR, West)
│       └── adapters/          # Per-source acquisition & normalization scripts
├── lab/                       # Private local research workbench (never shipped in public)
├── public/                    # Public static edition entry & allowlisted build assets
├── docs/                      # Editions policy, source qualification & multi-city contract
└── tests/                     # Automated contract, screening & boundary tests
```

---

## Core Evidence Rules

- **No invented data:** Missing schedules, unmapped stops, or uncovered municipalities outside GCC remain explicitly accounted for—never silently dropped or shown as `0`.
- **Operating vs. planned stays separate:** Operating **CMRL Phase 1** service is never merged with under-construction **CMRL Phase 2** stations.
- **Scheduled ≠ observed:** Static GTFS timetable counts are strictly labeled as *scheduled departures*, separate from any Lab-archived GTFS-RT observations.
- **Metric CRS only:** Display uses `EPSG:4326`; all buffers, areas, and population joins run in **`EPSG:32644` (WGS 84 / UTM Zone 44N)**.
- **Public/Lab isolation:** `core/boundary_check.py` fails closed if any Lab-only module, raw archive, or unverified source leaks into a public build.

---

## Quick Start (Local)

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v

# Phase 1 adapters (writes raw/qualified data into gitignored data/)
.venv/bin/python cities/chennai/adapters/acquire_gtfs.py
.venv/bin/python cities/chennai/adapters/acquire_wards.py
.venv/bin/python cities/chennai/adapters/acquire_cma_outer.py
.venv/bin/python cities/chennai/adapters/acquire_cmrl_phase2.py
.venv/bin/python cities/chennai/adapters/acquire_worldpop.py

# ASTER Lab DuckDB snapshot, interactive viewer (http://127.0.0.1:8780) & Ward Briefs
.venv/bin/python lab/build_snapshot.py
.venv/bin/python lab/viewer.py
.venv/bin/python lab/brief.py --ward 119

# ASTER Public static build & fail-closed boundary gate
.venv/bin/python public/build_public.py
.venv/bin/python core/boundary_check.py
```

---

## Licence

- **Code:** Original ASTER Chennai code is licensed under the [MIT License](LICENSE).
- **Third-party & Civic Data:** Every dataset retains its upstream publisher licence, tracked per source in `cities/chennai/sources.json`.
