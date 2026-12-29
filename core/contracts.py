"""City-agnostic data contracts shared across ASTER city packs.

Matches the multi-jurisdiction source-scoped identity contract established in
ASTER Toronto/GTA so standalone city repositories can merge cleanly into a
shared multi-city ASTER framework later.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Any


REQUIRED_RECORD_FIELDS = (
    "jurisdiction_id",
    "source_key",
    "source_record_id",
    "record_kind",
    "source_scope",
    "original_status",
    "geometry_provenance",
)


@dataclass(frozen=True)
class CityCRS:
    display_epsg: str
    metric_epsg: str
    metric_description: str = ""


@dataclass(frozen=True)
class CityConfig:
    city_id: str
    display_name: str
    timezone: str
    crs: CityCRS
    jurisdictions: tuple[dict[str, Any], ...]
    transit_operators: tuple[dict[str, Any], ...]
    radii_metres: tuple[int, ...]
    raw: dict[str, Any] = field(repr=False)


@dataclass(frozen=True)
class SourceReceipt:
    source_key: str
    retrieved_at_utc: str
    sha256: str
    byte_size: int
    upstream_url: str
    licence: str
    row_count_input: int
    row_count_accepted: int
    row_count_excluded: int


@dataclass(frozen=True)
class ExclusionEntry:
    source_key: str
    source_record_id: str
    reason_code: str
    detail: str


def sha256_file(path: Path) -> str:
    """Compute a streaming SHA-256 hex digest for reproducible source receipts."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_city_config(path: Path) -> CityConfig:
    """Load and validate a city.config.json pack descriptor."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != "aster-city-config/v1":
        raise ValueError(f"Unsupported city config schema: {data.get('schema_version')}")

    crs_raw = data["crs"]
    display_epsg = crs_raw["display_epsg"]
    metric_epsg = crs_raw["metric_epsg"]
    if display_epsg != "EPSG:4326":
        raise ValueError(f"Display CRS must be EPSG:4326, got {display_epsg}")
    if metric_epsg in {"EPSG:4326", "EPSG:3857"}:
        raise ValueError(
            f"Metric CRS cannot be geographic or Web Mercator: {metric_epsg}"
        )

    radii = tuple(int(r) for r in data["screening_defaults"]["radii_metres"])
    if not radii or any(r <= 0 for r in radii):
        raise ValueError(f"Invalid screening radii: {radii}")

    return CityConfig(
        city_id=data["city_id"],
        display_name=data["display_name"],
        timezone=data["timezone"],
        crs=CityCRS(
            display_epsg=display_epsg,
            metric_epsg=metric_epsg,
            metric_description=crs_raw.get("metric_description", ""),
        ),
        jurisdictions=tuple(data["jurisdictions"]),
        transit_operators=tuple(data["transit_operators"]),
        radii_metres=radii,
        raw=data,
    )


def validate_source_scoped_record(record: dict[str, Any]) -> None:
    """Ensure a record carries the full multi-city source-scoped identity contract."""
    missing = []
    for key in REQUIRED_RECORD_FIELDS:
        value = record.get(key)
        if not value or (isinstance(value, str) and not value.strip()):
            missing.append(key)
    if missing:
        raise ValueError(
            f"Record missing required source-scoped fields: {', '.join(missing)}"
        )
