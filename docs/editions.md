# ASTER Chennai — Editions & Audience Progression

ASTER Chennai follows the same two-edition governance established in ASTER Toronto: **ASTER Lab** (private local research twin on your Mac) and **ASTER Public** (free, zero-backend static civic explorer).

## Stage-by-Stage Progression

| Stage | Primary Audience | Edition | Scope & Capabilities |
|---|---|---|---|
| **Stage 1** | Owner (personal research twin) | **ASTER Lab** | Local DuckDB snapshot ledger, `EPSG:32644` multi-modal GTFS screening (`MTC` + `CMRL` + `SRR` + `MRTS`), WorldPop 100 m population-weighted transit equity, optional GTFS-RT scheduled-vs-observed poller, planned CMRL Phase 2 comparison scenarios. |
| **Stage 2** | Resident Welfare Associations (RWAs) & civic groups | **Lab → Controlled Beta** | Ward & locality comparison, editable local observations (missing bus shelters, feeder requests, arterial crossings), printable **Ward Transit Brief PDF**. |
| **Stage 3** | Urban planners & journalists | **Public Beta** | Full exclusion & completeness ledger, Phase 1 vs. planned Phase 2 gap accounting, North/South/OMR equity summaries, reproducible JSON/CSV exports with SHA-256 receipts. |
| **Stage 4** | Everyday Chennai residents | **ASTER Public** | Lightweight static explorer optimized for Android + 4G, locality/ward/station search (English + Tamil), weekday peak vs. weekend vs. late-evening service clarity. |

## Graduation Gate (Lab → Public)

A layer or metric moves from **ASTER Lab** to **ASTER Public** only when:

1. Upstream redistribution rights are verified and recorded in `cities/chennai/sources.json`.
2. Raw file SHA-256 receipt, validity dates, and exclusion counts are logged.
3. Metric calculations use `EPSG:32644` and pass independent source-reread audit tests.
4. Modelled estimates (e.g., WorldPop population) and planned assets (CMRL Phase 2) carry explicit UI and PDF labels distinguishing them from observed/operating records.
5. `core/boundary_check.py` passes with zero Lab markers or private files in `dist-public/`.
