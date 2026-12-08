# Lab and Public interface refresh

Shared controls and CSS are in `ui/`, embedded by `lab/viewer.py` and `public/build_public.py`. No bundler or new browser dependency is required.

- Lab: four workspaces, separate search/journey/departure views, expandable stop timelines, docked ward inspector, floating layers and reset, dark/light themes.
- Public: desktop 380px scrolling sidebar and full-height map, mobile stacked layout, ward filters/sorting, docked inspector and lazy static GTFS line/stop lookup.
- CARTO: set `ASTER_CARTO_BASEMAP_KEY` to a browser-safe, appropriately restricted CARTO basemap key before starting Lab or rebuilding Public. Without it, CARTO options remain disabled. Raster tiles styled as Dark Matter/Voyager are used with Leaflet, not vector rendering. Key is embedded in browser output intentionally; never use a secret server credential.
- Public residents coverage uses the receipt-bound 2025 WorldPop R2025A 100 m ward equity export (CC-BY-4.0, labelled as modelled estimates rather than official census counts) when matched to qualified GTFS and GCC ward receipts. Public line/stop associations are unordered: qualified departure CSV does not retain stop_sequence. No invented route geometry is emitted. Five suburban corridor filters are derived from recognized route endpoint codes; unknown corridors remain ungrouped.
- Lab inspector modes describe stops inside the ward in the original timetable scope (including historical calendars); they are not the radius-based coverage measure. Public mode detail follows its exported screening window and calendar scope.
- Theme persists locally in the browser. Public's transit catalog loads only when needed.

Validation: Python regression suite, JavaScript syntax checks, static public build and `core/boundary_check.py`; browser checks are recorded at handoff. To undo, revert the changed generators/tests and remove the new UI assets/exporter, rebuild Public and restart Lab. No data acquisition or snapshot mutation is required.
