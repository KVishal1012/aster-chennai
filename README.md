# ASTER Chennai · Arugil

Who lives within reach of frequent transit? [Open Arugil](https://kvishal1012.github.io/aster-chennai/) to explore Chennai’s bus, metro and suburban rail networks. The project screens **200 city wards** and uses a separate 1 km grid for outer metropolitan areas.

[![Arugil Civic Equity view showing the ward audit, transit coverage and population estimates](https://github.com/user-attachments/assets/4db69c51-f475-4305-82c0-0ce6f62aac7f)](https://kvishal1012.github.io/aster-chennai/)

## Area coverage and population coverage

![Frequent transit covers 25.9% of land and reaches an estimated 64.9% of residents in the example.](docs/transit-access.svg)

Choose **Civic Equity → Ward Audit → Full Metro**. With the weekday morning peak and 800 m selected, the example shows frequent service across **25.9% of the area** and near **64.9% of estimated residents**. I kept both measures visible because people cluster around some corridors. Subtracting 25.9 from 64.9 gives a **39.0 percentage point** difference. Each percentage has its own denominator. Neither tells you how many people actually ride.

To repeat the comparison, leave the planned metro simulation off and select the 7–9 am peak. Compare the frequent-service share with the estimated resident share. A timetable or population update can change both.

## From schedules to access

```mermaid
flowchart LR
  A[Transit timetables] --> B[Count departures by period]
  B --> C[Map stop coverage]
  D[WorldPop population grid] --> E[Estimate residents served]
  C --> E
  F[Ward boundaries] --> E
  E --> G[Ward comparisons]
```

Population weighting gives a densely populated block more influence than an equally sized block with few residents. The estimate depends on the population grid and timetable coverage. A scheduled departure cannot confirm that a vehicle arrived. Planned metro stations stay separate from operating service.

## Staged Audience & Two Editions

Following the ASTER two-edition boundary ([docs/editions.md](docs/editions.md)):

1. **Stage 1 — ASTER Lab (Personal Research Twin, local on Mac):** DuckDB snapshot ledger, `EPSG:32644` deterministic spatial screening, multi-modal GTFS frequency & transfer audits, WorldPop 100 m population-weighted coverage, GTFS-RT scheduled-vs-observed polling, OR-Tools feeder optimization, and 3D Hub Diorama study windows.
2. **Stage 2 — RWA & Civic Group Beta:** Ward & locality comparisons, local first/last-mile observation notes, copy-ready MTC/CUMTA memos, and printable **Ward Transit Briefs** for CUMTA / MTC / GCC ward submissions.
3. **Stage 3 — Urban Planners & Journalists:** Full exclusion & completeness ledger (missing stop times, expired vs. active calendars, Phase 1 vs. opt-in planned Phase 2 overlay, Outer-CMA 1 km grid, rolling 30-day live MTC reliability archive) with reproducible JSON/CSV/GeoJSON exports and SHA-256 receipts.
4. **Stage 4 — ASTER Chennai Public (Everyday Residents):** Zero-backend, mobile-first installable PWA (`vercel.json` + GitHub Pages) with compact static GTFS catalog, live road-calibrated MTC buses & ETAs, Route Explorer + bunching alerts, 3D Buildings view, shareable deep links, and English + Tamil (`தமிழ்`) UI.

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

## Trace a transit record

```mermaid
flowchart TD
    A["Transit and boundary sources"] --> B["Source qualification"]
    B --> C["Local analysis snapshot"]
    D["Population grid"] --> C
    C --> E["Ward analysis"]
    B --> F["Public build"]
    F --> G["Public boundary check"]
```

Follow the arrows to distinguish the local analysis path from the public export. A ward estimate depends on the population grid, service dates and available stops. Missing observations cannot establish that service was absent.

### Verify source identity before collecting data

After installing dependencies, run the following from the repository root. This targeted test needs no live feeds.

```sh
.venv/bin/python -m unittest tests.test_record_identity -v
```

The [contract](core/contracts.py) requires the source, jurisdiction and provenance to travel with each record. For example, the string `"0"` can identify a stop. Spaces alone cannot. The [regression test](tests/test_record_identity.py) checks empty, null and whitespace-only values in all seven required fields. A complete identity does not establish schedule accuracy.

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
