"""Google Open Buildings 2.5D Earth Engine export helper & calibration CLI for ASTER Chennai.

Generates a ready-to-paste Google Earth Engine (GEE) Code Editor JavaScript
script to export ``GOOGLE/Research/open-buildings-temporal/v1``
(``building_height`` and ``building_presence``) clipped to the Chennai
Metropolitan Area (CMA) bounding box at 100 m scale in ``EPSG:4326``, and
provides a fail-closed CLI wrapper around
``cities.chennai.adapters.acquire_open_buildings_25d.calibrate_density_from_25d``.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cities.chennai.adapters.acquire_open_buildings_25d import (
    GCC_CENSUS_2011_BASELINE,
    calibrate_density_from_25d,
)
from core.contracts import load_city_config

GEE_COLLECTION_ID = "GOOGLE/Research/open-buildings-temporal/v1"
HEIGHT_TIF_FILENAME = "chennai_open_buildings_25d_height.tif"
PRESENCE_TIF_FILENAME = "chennai_open_buildings_25d_presence.tif"


def generate_gee_export_script(
    city_config_path: Path,
    year: int = 2023,
) -> str:
    """Return a complete Google Earth Engine JS script exporting Chennai CMA 2.5D rasters."""
    cfg = load_city_config(Path(city_config_path))
    extent = cfg.raw.get("extent", {})
    bbox = extent.get("cma_bbox_wgs84")
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError(
            f"city.config.json missing valid 4-element extent.cma_bbox_wgs84: {bbox!r}"
        )

    min_lon, min_lat, max_lon, max_lat = (
        float(bbox[0]),
        float(bbox[1]),
        float(bbox[2]),
        float(bbox[3]),
    )
    year_int = int(year)
    if year_int < 2016 or year_int > 2030:
        raise ValueError(f"Unsupported Open Buildings 2.5D Temporal year: {year!r}")

    display_epsg = cfg.crs.display_epsg
    bbox_js = f"[{min_lon}, {min_lat}, {max_lon}, {max_lat}]"
    bbox_fixed = f"[{min_lon:.2f}, {min_lat:.2f}, {max_lon:.2f}, {max_lat:.2f}]"

    script = f"""// ============================================================================
// ASTER Chennai — Google Open Buildings 2.5D Temporal Export Script
// City ID: {cfg.city_id} ({cfg.display_name})
// Dataset: {GEE_COLLECTION_ID}
// Target Year: {year_int}
// Extent (cma_bbox_wgs84): {bbox_fixed}
// Export Scale: 100 m | Export CRS: {display_epsg}
// Output GeoTIFFs for cities/chennai/adapters/acquire_open_buildings_25d.py:
//   - {HEIGHT_TIF_FILENAME}
//   - {PRESENCE_TIF_FILENAME}
// ============================================================================

var cmaBbox = ee.Geometry.Rectangle({bbox_js});

var openBuildings25d = ee.ImageCollection('{GEE_COLLECTION_ID}')
  .filterBounds(cmaBbox)
  .filterDate('{year_int}-01-01', '{year_int + 1}-01-01')
  .select(['building_height', 'building_presence']);

var composite25d = openBuildings25d.mosaic().clip(cmaBbox);
var buildingHeight = composite25d.select('building_height').toFloat();
var buildingPresence = composite25d.select('building_presence').toFloat();

Map.centerObject(cmaBbox, 10);
Map.addLayer(buildingHeight, {{min: 0, max: 30}}, 'Chennai 2.5D Building Height (m)');
Map.addLayer(buildingPresence, {{min: 0, max: 1}}, 'Chennai 2.5D Building Presence');

// 1. Export building_height -> {HEIGHT_TIF_FILENAME}
Export.image.toDrive({{
  image: buildingHeight,
  description: 'chennai_open_buildings_25d_height_{year_int}',
  fileNamePrefix: 'chennai_open_buildings_25d_height',
  region: cmaBbox,
  scale: 100,
  crs: '{display_epsg}',
  maxPixels: 1e13,
  fileFormat: 'GeoTIFF'
}});

// 2. Export building_presence -> {PRESENCE_TIF_FILENAME}
Export.image.toDrive({{
  image: buildingPresence,
  description: 'chennai_open_buildings_25d_presence_{year_int}',
  fileNamePrefix: 'chennai_open_buildings_25d_presence',
  region: cmaBbox,
  scale: 100,
  crs: '{display_epsg}',
  maxPixels: 1e13,
  fileFormat: 'GeoTIFF'
}});

// After downloading both GeoTIFFs from Google Drive, run:
// python3 cities/chennai/adapters/export_ee_open_buildings_25d.py \\
//   --run-calibration \\
//   --height-tif /path/to/{HEIGHT_TIF_FILENAME} \\
//   --presence-tif /path/to/{PRESENCE_TIF_FILENAME}
"""
    return script


def run_calibration_workflow(
    height_tif: Path | None,
    presence_tif: Path | None,
    wards_geojson_path: Path,
    city_config_path: Path,
    out_dir: Path,
    db_path: Path | None = None,
    target_gcc_population: float = GCC_CENSUS_2011_BASELINE,
) -> dict[str, Any]:
    """Fail-closed wrapper around ``calibrate_density_from_25d`` requiring real GeoTIFF paths."""
    if height_tif is None or presence_tif is None:
        raise ValueError(
            "Fail-closed: --run-calibration requires both --height-tif and --presence-tif "
            "pointing to real Google Open Buildings 2.5D GeoTIFF rasters (never synthetic)."
        )
    height_path = Path(height_tif)
    presence_path = Path(presence_tif)
    if not height_path.is_file():
        raise FileNotFoundError(
            f"Fail-closed: building_height GeoTIFF does not exist: {height_path}"
        )
    if not presence_path.is_file():
        raise FileNotFoundError(
            f"Fail-closed: building_presence GeoTIFF does not exist: {presence_path}"
        )

    return calibrate_density_from_25d(
        height_tif=height_path,
        presence_tif=presence_path,
        wards_geojson_path=Path(wards_geojson_path),
        city_config_path=Path(city_config_path),
        out_dir=Path(out_dir),
        db_path=Path(db_path) if db_path is not None else None,
        target_gcc_population=target_gcc_population,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Generate Google Earth Engine 2.5D Open Buildings export script or "
            "run fail-closed 2.5D ward density calibration for Chennai."
        )
    )
    parser.add_argument(
        "--print-gee-script",
        action="store_true",
        help="Print (and optionally write via --out-script) the GEE Code Editor JS script.",
    )
    parser.add_argument(
        "--out-script",
        type=Path,
        default=None,
        help="Optional file path to write the generated GEE JS script.",
    )
    parser.add_argument(
        "--year",
        type=int,
        default=2023,
        help="Target year in GOOGLE/Research/open-buildings-temporal/v1 (default: 2023).",
    )
    parser.add_argument(
        "--run-calibration",
        action="store_true",
        help="Run 2.5D ward density calibration from exported height and presence GeoTIFFs.",
    )
    parser.add_argument(
        "--height-tif",
        type=Path,
        default=None,
        help="Path to exported chennai_open_buildings_25d_height.tif",
    )
    parser.add_argument(
        "--presence-tif",
        type=Path,
        default=None,
        help="Path to exported chennai_open_buildings_25d_presence.tif",
    )
    parser.add_argument(
        "--city-config",
        type=Path,
        default=ROOT / "cities" / "chennai" / "city.config.json",
        help="Path to city.config.json",
    )
    parser.add_argument(
        "--wards-geojson",
        type=Path,
        default=ROOT / "data" / "qualified" / "gcc_wards.geojson",
        help="Path to qualified gcc_wards.geojson",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "data" / "qualified",
        help="Directory for open_buildings_25d_receipt.json",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=ROOT / "data" / "lab" / "aster_chennai_lab.duckdb",
        help="Path to ASTER Lab DuckDB database",
    )

    args = parser.parse_args(argv)

    if not args.print_gee_script and not args.run_calibration:
        parser.error("Specify either --print-gee-script or --run-calibration.")

    if args.print_gee_script:
        script = generate_gee_export_script(args.city_config, year=args.year)
        if args.out_script is not None:
            args.out_script.parent.mkdir(parents=True, exist_ok=True)
            args.out_script.write_text(script, encoding="utf-8")
        print(script, end="")

    if args.run_calibration:
        try:
            res = run_calibration_workflow(
                height_tif=args.height_tif,
                presence_tif=args.presence_tif,
                wards_geojson_path=args.wards_geojson,
                city_config_path=args.city_config,
                out_dir=args.out_dir,
                db_path=args.db_path,
            )
        except (ValueError, FileNotFoundError) as exc:
            print(str(exc), file=sys.stderr)
            raise SystemExit(2) from exc
        print(json.dumps({k: v for k, v in res.items() if k != "wards"}, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
