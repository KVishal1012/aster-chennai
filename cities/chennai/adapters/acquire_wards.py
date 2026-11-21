"""Phase 1 GCC Wards & Boundaries acquisition & qualification adapter.

Downloads DataMeet/Transparent Chennai GeoJSON boundaries into gitignored
``data/raw/boundaries/``, records SHA-256 receipts, reconciles the 201st ward
polygon (Ward_No=0, St. Thomas Mount Cantonment enclave) against the official
200-ward GCC list, validates geometry & overlap/slivers in EPSG:32644, and
emits source-scoped qualified GeoJSON into ``data/qualified/``.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import urllib.request
from typing import Any

from pyproj import Transformer
from shapely.geometry import mapping, shape
from shapely.ops import transform as shapely_transform
from shapely.strtree import STRtree
from shapely.validation import make_valid

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.contracts import (
    ExclusionEntry,
    SourceReceipt,
    load_city_config,
    sha256_file,
    validate_source_scoped_record,
)

SOURCE_KEY = "gcc_wards_200"


def download_if_needed(url: str, dest: Path, force: bool = False) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not force:
        return
    req = urllib.request.Request(url, headers={"User-Agent": "aster-chennai/0.1"})
    with urllib.request.urlopen(req, timeout=60) as resp, dest.open("wb") as out:
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            out.write(chunk)


def qualify_wards(
    raw_dir: Path,
    city_config_path: Path,
    sources_path: Path,
    out_dir: Path,
) -> dict[str, Any]:
    cfg = load_city_config(city_config_path)
    sources_doc = json.loads(sources_path.read_text(encoding="utf-8"))
    source_meta = next(s for s in sources_doc["sources"] if s["source_key"] == SOURCE_KEY)
    gcc_jurisdiction = next(
        j for j in cfg.jurisdictions if j["jurisdiction_id"] == "in-tn-gcc"
    )
    expected_wards = int(gcc_jurisdiction["expected_units"])
    expected_zones = int(gcc_jurisdiction["expected_groups"])

    wards_path = raw_dir / "Wards.geojson"
    zones_path = raw_dir / "Zones.geojson"
    cma_path = raw_dir / "CMA.geojson"

    file_receipts = {}
    for p in (wards_path, zones_path, cma_path):
        if p.exists():
            file_receipts[p.name] = {
                "sha256": sha256_file(p),
                "byte_size": p.stat().st_size,
            }

    raw_fc = json.loads(wards_path.read_text(encoding="utf-8"))
    features = raw_fc.get("features", [])
    transformer = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )

    exclusions: list[ExclusionEntry] = []
    accepted_features: list[dict[str, Any]] = []
    metric_geoms = []
    seen_ward_nos: set[int] = set()
    zones_seen: set[str] = set()
    repaired_count = 0

    for idx, feat in enumerate(features):
        props = dict(feat.get("properties") or {})
        raw_ward_no = props.get("Ward_No")
        zone_no = str(props.get("Zone_No") or "").strip()
        zone_name = str(props.get("Zone_Name") or "").strip()

        try:
            ward_no = int(raw_ward_no)
        except (TypeError, ValueError):
            exclusions.append(
                ExclusionEntry(
                    source_key=SOURCE_KEY,
                    source_record_id=f"feature_{idx}:{raw_ward_no}",
                    reason_code="invalid_ward_no",
                    detail=f"Non-integer Ward_No={raw_ward_no!r} (Zone={zone_name!r})",
                )
            )
            continue

        # Reconcile 201st ward polygon: Ward_No=0 (St. Thomas Mount enclave) or > expected
        if ward_no < 1 or ward_no > expected_wards:
            exclusions.append(
                ExclusionEntry(
                    source_key=SOURCE_KEY,
                    source_record_id=f"Ward_{ward_no}",
                    reason_code="non_gcc_enclave",
                    detail=(
                        f"Reconciled 201st polygon Ward_No={ward_no} "
                        f"(Zone_No={zone_no!r}, Zone_Name={zone_name!r}) outside 1..{expected_wards} GCC wards; "
                        "classified as non-GCC enclave (in-tn-cma-other), not silently merged into GCC."
                    ),
                )
            )
            continue

        if ward_no in seen_ward_nos:
            exclusions.append(
                ExclusionEntry(
                    source_key=SOURCE_KEY,
                    source_record_id=f"Ward_{ward_no}",
                    reason_code="duplicate_ward_no",
                    detail=f"Duplicate Ward_No={ward_no} in Wards.geojson",
                )
            )
            continue

        geom_wgs84 = shape(feat["geometry"])
        repaired = False
        if not geom_wgs84.is_valid:
            geom_wgs84 = make_valid(geom_wgs84)
            repaired = True
            repaired_count += 1

        geom_metric = shapely_transform(transformer.transform, geom_wgs84)
        if not geom_metric.is_valid:
            geom_metric = make_valid(geom_metric)
            if not repaired:
                repaired = True
                repaired_count += 1

        area_km2 = round(geom_metric.area / 1_000_000.0, 6)
        prov = (
            f"{cfg.crs.display_epsg} -> make_valid -> {cfg.crs.metric_epsg}"
            if repaired
            else f"{cfg.crs.display_epsg} -> {cfg.crs.metric_epsg}"
        )

        record_props = {
            "jurisdiction_id": "in-tn-gcc",
            "source_key": SOURCE_KEY,
            "source_record_id": f"GCC-WARD-{ward_no:03d}",
            "record_kind": "admin_ward",
            "source_scope": source_meta["scope"],
            "original_status": "active_ward",
            "geometry_provenance": prov,
            "ward_no": ward_no,
            "zone_no": zone_no,
            "zone_name": zone_name,
            "area_km2": area_km2,
        }
        validate_source_scoped_record(record_props)

        seen_ward_nos.add(ward_no)
        zones_seen.add(zone_no)
        metric_geoms.append((ward_no, geom_metric))
        accepted_features.append(
            {
                "type": "Feature",
                "properties": record_props,
                "geometry": mapping(geom_wgs84),
            }
        )

    # Check pairwise overlaps/slivers (> 1 m^2) in metric CRS
    geoms_only = [g for _, g in metric_geoms]
    tree = STRtree(geoms_only)
    overlap_pairs = []
    for i, (wno_a, geom_a) in enumerate(metric_geoms):
        for j in tree.query(geom_a):
            if j <= i:
                continue
            inter = geom_a.intersection(geoms_only[j])
            if inter.area > 1.0:
                overlap_pairs.append(
                    {
                        "ward_a": wno_a,
                        "ward_b": metric_geoms[j][0],
                        "overlap_m2": round(inter.area, 2),
                    }
                )

    accepted_features.sort(key=lambda f: f["properties"]["ward_no"])
    out_dir.mkdir(parents=True, exist_ok=True)
    qualified_fc = {
        "type": "FeatureCollection",
        "name": "gcc_wards_200_qualified",
        "crs_display": cfg.crs.display_epsg,
        "crs_metric": cfg.crs.metric_epsg,
        "features": accepted_features,
    }
    (out_dir / "gcc_wards.geojson").write_text(
        json.dumps(qualified_fc, ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / "wards_exclusions.json").write_text(
        json.dumps([asdict(e) for e in exclusions], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    receipt = SourceReceipt(
        source_key=SOURCE_KEY,
        retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
        sha256=file_receipts["Wards.geojson"]["sha256"],
        byte_size=file_receipts["Wards.geojson"]["byte_size"],
        upstream_url=source_meta["candidate_urls"][0],
        licence=source_meta["licence"],
        row_count_input=len(features),
        row_count_accepted=len(accepted_features),
        row_count_excluded=len(exclusions),
    )
    audit_report = {
        "receipt": asdict(receipt),
        "companion_files": file_receipts,
        "expected_wards": expected_wards,
        "accepted_wards": len(accepted_features),
        "missing_ward_nos": sorted(set(range(1, expected_wards + 1)) - seen_ward_nos),
        "expected_zones": expected_zones,
        "observed_zones": len(zones_seen),
        "repaired_geometries": repaired_count,
        "overlap_sliver_count_gt_1m2": len(overlap_pairs),
        "overlap_sliver_sample": overlap_pairs[:10],
        "exclusions": [asdict(e) for e in exclusions],
    }
    (out_dir / "wards_receipt.json").write_text(
        json.dumps(audit_report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return audit_report


def main() -> None:
    parser = argparse.ArgumentParser(description="Acquire and qualify GCC Ward polygons")
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "data" / "raw" / "boundaries")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data" / "qualified")
    parser.add_argument("--force-download", action="store_true")
    parser.add_argument("--skip-download", action="store_true")
    args = parser.parse_args()

    sources_path = ROOT / "cities" / "chennai" / "sources.json"
    city_config_path = ROOT / "cities" / "chennai" / "city.config.json"
    sources_doc = json.loads(sources_path.read_text(encoding="utf-8"))
    source_meta = next(s for s in sources_doc["sources"] if s["source_key"] == SOURCE_KEY)

    if not args.skip_download:
        for url in source_meta["candidate_urls"]:
            fname = url.rsplit("/", 1)[-1]
            download_if_needed(url, args.raw_dir / fname, force=args.force_download)

    report = qualify_wards(args.raw_dir, city_config_path, sources_path, args.out_dir)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
