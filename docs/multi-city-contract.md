# Multi-City Merge Contract

`aster-chennai` starts as an independent repository for fast Lab iteration, while adhering to a strict separation so it can merge cleanly with `aster-toronto` into a shared multi-city ASTER monorepo or package architecture later.

## 1. Engine vs. City Pack Boundary

- **`core/` must remain 100% city-agnostic.** No hardcoded EPSG codes (`EPSG:26917` or `EPSG:32644`), operator names (`TTC`, `MTC`, `CMRL`), bounding boxes, or local terminology in `core/`.
- **`cities/<city_slug>/` must be self-contained.** Moving `cities/chennai/` into a shared multi-city repository should require zero edits to `core/`.

## 2. Shared Data Contracts

Every normalized spatial or tabular record produced by any city adapter must preserve these fields (matching `aster-toronto`’s GTA multi-jurisdiction contract):

- `jurisdiction_id` (e.g., `in-tn-gcc`, `ca-on-toronto`)
- `source_key` (must match an entry in `cities/<city>/sources.json`)
- `source_record_id` (publisher-scoped original ID; never silently deduplicated across publishers)
- `record_kind` (e.g., `transit_stop`, `admin_ward`, `population_grid_cell`)
- `source_scope` (publisher scope description)
- `original_status` (verbatim upstream status, e.g., `operating`, `planned_under_construction`)
- `geometry_provenance` (source CRS, transform method, and repair flag if any)

## 3. CRS Contract

- Display geometry: `EPSG:4326`
- Metric spatial operations (buffers, areas, population joins): read `crs.metric_epsg` from `city.config.json` (`EPSG:32644` for Chennai; `EPSG:26917` for Toronto/GTA). Web Mercator (`EPSG:3857`) and geographic degrees (`EPSG:4326`) are rejected for metric calculations.
