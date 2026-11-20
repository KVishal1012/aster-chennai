# Phase 0 — Source Qualification Checklist (Chennai)

No Chennai dataset is treated as qualified until every gate below is closed and recorded in `cities/chennai/sources.json`.

## Core Stage 1 Sources

1. **Transit Schedules (`chennai_unified_gtfs`)**
   - Identify canonical live feeds for **MTC**, **CMRL (Phase 1)**, **Southern Railway Suburban**, and **MRTS** (CUMTA / Mobility Database / verified community unified feed).
   - Record feed publisher, licence, feed start/end validity dates, and SHA-256.
   - Audit and surface (never silently drop): stops with invalid coordinates, routes without `stop_times`, overlapping agency IDs, and missing weekend/late-evening schedules.
   - Keep **scheduled departures** explicitly distinct from **observed vehicle arrivals**.

2. **Administrative Boundaries (`gcc_wards_200`)**
   - Verify exact count of **200 wards** across **15 zones** for Greater Chennai Corporation (GCC).
   - Validate geometry integrity (no self-intersections, declared CRS verified before reprojecting to `EPSG:4326` display and `EPSG:32644` metric computation).
   - Keep Tambaram, Avadi, and outer CMA local bodies explicitly marked as *not yet integrated* rather than clipping or showing synthetic zeros.

3. **Population-Weighted Equity (`worldpop_india_100m`)**
   - Select and pin a specific WorldPop (or GHSL) release with CC-BY-4.0 attribution.
   - Reconcile clipped GCC ward totals against official Census/GCC baselines and disclose the difference explicitly.
   - Label all outputs as *modelled population estimates*—never as official current census headcounts.

4. **Cartographic Context (`osm_chennai_context`)**
   - Pin Geofabrik Southern India extract date and SHA-256; include ODbL-1.0 attribution.
   - Use strictly for visual street/rail/coastline context, never as an official municipal zoning or asset registry.

## Optional Lab-Only Sources (Never Auto-Shipped to Public)

- **`chennai_gtfs_rt_snapshots`:** Local Lab poller only if an authorized endpoint exists; archived locally in DuckDB with timestamps to compare scheduled vs. observed MTC headways.
- **`cmrl_phase2_planned`:** Strictly tagged `lifecycle = "planned_under_construction"` so unbuilt corridors are never counted as active frequent transit.
