"""CMRL Phase 2 planned corridors comparison-layer adapter for ASTER Chennai.

Normalizes ``cities/chennai/cmrl_phase2_planned.json`` (Corridors 3, 4, and 5)
into source-scoped records strictly tagged ``lifecycle="planned_under_construction"``
and ``original_status="planned_under_construction"``, and emits
``data/qualified/cmrl_phase2_planned.json`` with explicit disclosure that these
planned/under-construction assets must never be merged into operating service
metrics.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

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

SOURCE_KEY = "cmrl_phase2_planned"
PLANNED_LIFECYCLE = "planned_under_construction"
EXPLICIT_DISCLOSURE = (
    "PLANNED / UNDER-CONSTRUCTION ASSETS ONLY: CMRL Phase 2 Corridors 3, 4, and 5 "
    "are planned or under construction and must NEVER be merged into operating "
    "service metrics, departure frequencies, or active transit coverage."
)


def qualify_cmrl_phase2(
    input_path: Path,
    city_config_path: Path,
    sources_path: Path,
    out_dir: Path,
) -> dict[str, Any]:
    """Validate and qualify CMRL Phase 2 planned stations into ``out_dir``."""
    cfg = load_city_config(city_config_path)
    sources_doc = json.loads(sources_path.read_text(encoding="utf-8"))
    source_meta = next(s for s in sources_doc["sources"] if s["source_key"] == SOURCE_KEY)

    cmrl_p2_op = next(
        (op for op in cfg.transit_operators if op["operator_id"] == "CMRL_P2"),
        None,
    )
    if cmrl_p2_op is None or cmrl_p2_op.get("lifecycle") != PLANNED_LIFECYCLE:
        raise ValueError(
            "CityConfig CMRL_P2 operator must declare lifecycle='planned_under_construction'"
        )

    cma_bbox = cfg.raw.get("extent", {}).get("cma_bbox_wgs84", [79.95, 12.75, 80.35, 13.30])
    min_lon, min_lat, max_lon, max_lat = (float(v) for v in cma_bbox)

    raw_doc = json.loads(input_path.read_text(encoding="utf-8"))
    raw_stations = raw_doc.get("stations", [])
    corridors = raw_doc.get("corridors", [])

    file_sha256 = sha256_file(input_path)
    byte_size = input_path.stat().st_size
    retrieved_at = datetime.now(timezone.utc).isoformat()

    exclusions: list[ExclusionEntry] = []
    qualified_stations: list[dict[str, Any]] = []
    corridor_counts: Counter[str] = Counter()

    for idx, st in enumerate(raw_stations):
        station_id = str(st.get("station_id") or f"CMRL2-UNK-{idx}").strip()
        lifecycle = str(st.get("lifecycle") or "").strip()
        original_status = str(st.get("original_status") or "").strip()
        if lifecycle != PLANNED_LIFECYCLE or original_status != PLANNED_LIFECYCLE:
            raise ValueError(
                f"Station {station_id} must be strictly tagged lifecycle={PLANNED_LIFECYCLE!r} "
                f"and original_status={PLANNED_LIFECYCLE!r}; got {lifecycle!r}, {original_status!r}"
            )

        try:
            lat = float(st["lat"])
            lon = float(st["lon"])
        except (KeyError, TypeError, ValueError):
            exclusions.append(
                ExclusionEntry(
                    source_key=SOURCE_KEY,
                    source_record_id=station_id,
                    reason_code="invalid_coordinates",
                    detail=f"Missing or non-numeric lat/lon on station {station_id}",
                )
            )
            continue

        if not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
            exclusions.append(
                ExclusionEntry(
                    source_key=SOURCE_KEY,
                    source_record_id=station_id,
                    reason_code="outside_cma_bbox",
                    detail=f"Coordinates ({lat}, {lon}) outside CMA bbox {cma_bbox}",
                )
            )
            continue

        corridor_id = str(st.get("corridor_id") or "").strip()
        record: dict[str, Any] = {
            "jurisdiction_id": str(st.get("jurisdiction_id") or "in-tn-gcc").strip(),
            "source_key": SOURCE_KEY,
            "source_record_id": station_id,
            "record_kind": "planned_transit_station",
            "source_scope": source_meta["scope"],
            "original_status": PLANNED_LIFECYCLE,
            "geometry_provenance": "EPSG:4326",
            "operator_id": "CMRL_P2",
            "mode": "metro",
            "lifecycle": PLANNED_LIFECYCLE,
            "exclude_from_operating_metrics": True,
            "station_id": station_id,
            "station_name": str(st.get("station_name") or "").strip(),
            "corridor_id": corridor_id,
            "corridor_name": str(st.get("corridor_name") or "").strip(),
            "lat": lat,
            "lon": lon,
            "alignment_type": str(st.get("alignment_type") or "").strip(),
            "interchanges": list(st.get("interchanges") or []),
        }
        validate_source_scoped_record(record)
        qualified_stations.append(record)
        corridor_counts[corridor_id] += 1

    receipt = SourceReceipt(
        source_key=SOURCE_KEY,
        retrieved_at_utc=retrieved_at,
        sha256=file_sha256,
        byte_size=byte_size,
        upstream_url=source_meta["candidate_urls"][0] if source_meta.get("candidate_urls") else str(input_path),
        licence=source_meta["licence"],
        row_count_input=len(raw_stations),
        row_count_accepted=len(qualified_stations),
        row_count_excluded=len(exclusions),
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    qualified_payload = {
        "schema_version": "aster-qualified-planned-transit/v1",
        "city_id": cfg.city_id,
        "source_key": SOURCE_KEY,
        "operator_id": "CMRL_P2",
        "lifecycle": PLANNED_LIFECYCLE,
        "original_status": PLANNED_LIFECYCLE,
        "exclude_from_operating_metrics": True,
        "disclosure": EXPLICIT_DISCLOSURE,
        "receipt": asdict(receipt),
        "corridors": corridors,
        "corridor_station_counts": dict(sorted(corridor_counts.items())),
        "stations": qualified_stations,
        "exclusions": [asdict(e) for e in exclusions],
    }

    (out_dir / "cmrl_phase2_planned.json").write_text(
        json.dumps(qualified_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    receipt_report = {
        "receipt": asdict(receipt),
        "city_id": cfg.city_id,
        "operator_id": "CMRL_P2",
        "lifecycle": PLANNED_LIFECYCLE,
        "exclude_from_operating_metrics": True,
        "disclosure": EXPLICIT_DISCLOSURE,
        "corridor_station_counts": dict(sorted(corridor_counts.items())),
        "stations_accepted": len(qualified_stations),
        "stations_excluded": len(exclusions),
    }
    (out_dir / "cmrl_phase2_receipt.json").write_text(
        json.dumps(receipt_report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return receipt_report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Qualify CMRL Phase 2 planned corridors comparison layer"
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=ROOT / "cities" / "chennai" / "cmrl_phase2_planned.json",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "data" / "qualified",
    )
    args = parser.parse_args()

    report = qualify_cmrl_phase2(
        input_path=args.input,
        city_config_path=ROOT / "cities" / "chennai" / "city.config.json",
        sources_path=ROOT / "cities" / "chennai" / "sources.json",
        out_dir=args.out_dir,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
