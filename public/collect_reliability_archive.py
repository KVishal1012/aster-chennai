"""Collect rolling 30-day live Chennai MTC speed & congestion snapshots for public civic advocacy."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ARCHIVE_PATH = ROOT / "data" / "public_archive" / "chennai_reliability_archive.json"

SUMMARY_URL = "https://api.reclaim.city/traffic/v1/chennai"
SPEEDS_URL = "https://api.reclaim.city/traffic/v1/chennai/speeds?sort=congested&min_buses=3&limit=25"
ALERTS_URL = "https://api.reclaim.city/traffic/v1/chennai/alerts?limit=50"
VP_URL = "https://maps.reclaim.city/mapsv2/rt/vehicle_positions.json"

IST = timezone(timedelta(hours=5, minutes=30))


def _peak_bucket_ist(hour: int) -> str:
    if 7 <= hour <= 10:
        return "am_peak"
    if 11 <= hour <= 15:
        return "midday"
    if 16 <= hour <= 20:
        return "pm_peak"
    if 21 <= hour <= 23:
        return "late_eve"
    return "off_peak"


def _bucket_15m_utc(dt_utc: datetime) -> str:
    floored_min = (dt_utc.minute // 15) * 15
    floored = dt_utc.replace(minute=floored_min, second=0, microsecond=0)
    return floored.strftime("%Y-%m-%dT%H:%MZ")


def empty_archive() -> dict[str, Any]:
    return {
        "schema_version": "aster-reliability-archive/v1",
        "city": "Chennai",
        "source": "Reclaim City Open Traffic & MTC GTFS-RT APIs",
        "updated_utc": "",
        "summary": {
            "snapshot_count": 0,
            "days_covered": 0,
            "first_ist": "",
            "last_ist": "",
            "avg_city_median_kmph": None,
            "am_peak_median_kmph": None,
            "pm_peak_median_kmph": None,
            "weekday_median_kmph": None,
            "weekend_median_kmph": None,
            "recurring_bottlenecks_count": 0,
            "daily_trend": [],
            "chronic_bottlenecks": [],
        },
        "snapshots": [],
    }


def build_snapshot(
    summary_json: dict[str, Any] | None,
    speeds_json: dict[str, Any] | None,
    alerts_json: dict[str, Any] | None,
    vp_json: dict[str, Any] | None,
    captured_at_utc: datetime | None = None,
) -> dict[str, Any]:
    """Normalize live Reclaim City JSON payloads into a compact reliability snapshot."""
    now_utc = (captured_at_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_ist = now_utc.astimezone(IST)

    speeds_meta = ((summary_json or {}).get("datasets") or {}).get("speeds") or {}
    city_med = speeds_meta.get("city_median_kmph_now")
    city_med_val = round(float(city_med), 1) if city_med is not None else None

    entities = (vp_json or {}).get("entity") or []
    buses_total = len(entities)
    buses_on_route = sum(
        1
        for e in entities
        if (((e or {}).get("vehicle") or {}).get("trip") or {}).get("routeId")
        or (((e or {}).get("vehicle") or {}).get("trip") or {}).get("route_id")
    )

    active_alerts = len((alerts_json or {}).get("features") or [])

    corridors: list[dict[str, Any]] = []
    for feat in ((speeds_json or {}).get("features") or [])[:20]:
        props = (feat or {}).get("properties") or {}
        coords = ((feat or {}).get("geometry") or {}).get("coordinates") or []
        mid = coords[len(coords) // 2] if coords else None
        cong = props.get("congestion")
        corridors.append(
            {
                "id": str(props.get("id") or f"{props.get('from_stop', '')}|{props.get('to_stop', '')}"),
                "from_stop": str(props.get("from_stop") or "Stop"),
                "to_stop": str(props.get("to_stop") or "Stop"),
                "speed_now": round(float(props["speed_kmph_now"]), 1)
                if props.get("speed_kmph_now") is not None
                else None,
                "speed_typical": round(float(props["speed_kmph_typical"]), 1)
                if props.get("speed_kmph_typical") is not None
                else None,
                "congestion": round(float(cong), 3) if cong is not None else None,
                "buses_hr": int(props.get("buses_last_hour") or 0),
                "lat": round(float(mid[1]), 5) if isinstance(mid, list) and len(mid) >= 2 else None,
                "lon": round(float(mid[0]), 5) if isinstance(mid, list) and len(mid) >= 2 else None,
            }
        )

    return {
        "bucket_15m": _bucket_15m_utc(now_utc),
        "captured_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "captured_ist": now_ist.strftime("%Y-%m-%d %H:%M IST"),
        "ist_date": now_ist.strftime("%Y-%m-%d"),
        "ist_hour": now_ist.hour,
        "peak_period": _peak_bucket_ist(now_ist.hour),
        "city_median_kmph": city_med_val,
        "live_buses_total": buses_total,
        "live_buses_on_route": buses_on_route,
        "active_alerts_count": active_alerts,
        "top_slow_corridors": corridors,
    }


def _parse_utc(ts: str) -> datetime | None:
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:
        return None


def update_archive(
    archive_data: dict[str, Any] | None,
    snapshot: dict[str, Any],
    *,
    max_days: int = 30,
    max_snapshots: int = 240,
) -> dict[str, Any]:
    """Insert or replace a 15-minute snapshot bucket, prune history, and recompute summary."""
    base = empty_archive()
    existing_snaps = list((archive_data or {}).get("snapshots") or [])

    by_bucket: dict[str, dict[str, Any]] = {}
    for s in existing_snaps:
        if isinstance(s, dict) and s.get("captured_utc"):
            bkey = str(s.get("bucket_15m") or s["captured_utc"][:16])
            by_bucket[bkey] = s

    bkey_new = str(snapshot.get("bucket_15m") or snapshot["captured_utc"][:16])
    by_bucket[bkey_new] = snapshot

    snap_dt = _parse_utc(str(snapshot.get("captured_utc") or "")) or datetime.now(timezone.utc)
    cutoff = snap_dt - timedelta(days=max_days)

    kept = []
    for s in by_bucket.values():
        dt = _parse_utc(str(s.get("captured_utc") or ""))
        if dt is not None and dt >= cutoff:
            kept.append(s)

    kept.sort(key=lambda s: str(s.get("captured_utc") or ""))
    if len(kept) > max_snapshots:
        kept = kept[-max_snapshots:]

    meds = [float(s["city_median_kmph"]) for s in kept if s.get("city_median_kmph") is not None]
    am_meds = [
        float(s["city_median_kmph"])
        for s in kept
        if s.get("peak_period") == "am_peak" and s.get("city_median_kmph") is not None
    ]
    pm_meds = [
        float(s["city_median_kmph"])
        for s in kept
        if s.get("peak_period") == "pm_peak" and s.get("city_median_kmph") is not None
    ]
    days = {str(s.get("ist_date") or "") for s in kept if s.get("ist_date")}

    weekday_meds: list[float] = []
    weekend_meds: list[float] = []
    by_day: dict[str, dict[str, Any]] = {}
    for s in kept:
        ist_date = str(s.get("ist_date") or "")
        is_weekend = False
        if ist_date:
            try:
                is_weekend = datetime.strptime(ist_date, "%Y-%m-%d").weekday() >= 5
            except ValueError:
                is_weekend = False
        med_val = s.get("city_median_kmph")
        if med_val is not None:
            fmed = float(med_val)
            if is_weekend:
                weekend_meds.append(fmed)
            else:
                weekday_meds.append(fmed)
        if ist_date:
            drec = by_day.setdefault(
                ist_date,
                {
                    "date": ist_date,
                    "is_weekend": is_weekend,
                    "snapshots": 0,
                    "meds": [],
                    "am_meds": [],
                    "pm_meds": [],
                    "buses": [],
                },
            )
            drec["snapshots"] += 1
            if med_val is not None:
                fmed = float(med_val)
                drec["meds"].append(fmed)
                if s.get("peak_period") == "am_peak":
                    drec["am_meds"].append(fmed)
                elif s.get("peak_period") == "pm_peak":
                    drec["pm_meds"].append(fmed)
            if s.get("live_buses_total") is not None:
                drec["buses"].append(int(s["live_buses_total"]))

    daily_trend: list[dict[str, Any]] = []
    for dkey in sorted(by_day.keys()):
        drec = by_day[dkey]
        daily_trend.append(
            {
                "date": drec["date"],
                "is_weekend": drec["is_weekend"],
                "snapshots": drec["snapshots"],
                "median_kmph": round(sum(drec["meds"]) / len(drec["meds"]), 1) if drec["meds"] else None,
                "am_kmph": round(sum(drec["am_meds"]) / len(drec["am_meds"]), 1) if drec["am_meds"] else None,
                "pm_kmph": round(sum(drec["pm_meds"]) / len(drec["pm_meds"]), 1) if drec["pm_meds"] else None,
                "avg_buses": round(sum(drec["buses"]) / len(drec["buses"])) if drec["buses"] else None,
            }
        )

    agg: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "from_stop": "",
            "to_stop": "",
            "appearances": 0,
            "speeds": [],
            "typicals": [],
            "slowdowns": [],
            "lat": None,
            "lon": None,
        }
    )
    for s in kept:
        for c in s.get("top_slow_corridors") or []:
            cid = str(c.get("id") or f"{c.get('from_stop', '')}|{c.get('to_stop', '')}")
            rec = agg[cid]
            rec["from_stop"] = str(c.get("from_stop") or "Stop")
            rec["to_stop"] = str(c.get("to_stop") or "Stop")
            rec["appearances"] += 1
            if c.get("speed_now") is not None:
                rec["speeds"].append(float(c["speed_now"]))
            if c.get("speed_typical") is not None:
                rec["typicals"].append(float(c["speed_typical"]))
            if c.get("congestion") is not None:
                rec["slowdowns"].append(float(c["congestion"]) * 100.0)
            if rec["lat"] is None and c.get("lat") is not None:
                rec["lat"] = c.get("lat")
                rec["lon"] = c.get("lon")

    chronic: list[dict[str, Any]] = []
    for cid, rec in agg.items():
        avg_spd = round(sum(rec["speeds"]) / len(rec["speeds"]), 1) if rec["speeds"] else None
        avg_typ = round(sum(rec["typicals"]) / len(rec["typicals"]), 1) if rec["typicals"] else None
        avg_slow = round(sum(rec["slowdowns"]) / len(rec["slowdowns"]), 0) if rec["slowdowns"] else None
        chronic.append(
            {
                "id": cid,
                "from_stop": rec["from_stop"],
                "to_stop": rec["to_stop"],
                "appearances": rec["appearances"],
                "avg_speed_kmph": avg_spd,
                "avg_typical_kmph": avg_typ,
                "avg_slowdown_pct": int(avg_slow) if avg_slow is not None else None,
                "lat": rec["lat"],
                "lon": rec["lon"],
            }
        )
    chronic.sort(
        key=lambda r: (
            -int(r["appearances"]),
            -(r["avg_slowdown_pct"] if r["avg_slowdown_pct"] is not None else -1),
            r["from_stop"],
        )
    )

    recurring_count = sum(1 for r in chronic if int(r["appearances"]) >= 2)
    base["updated_utc"] = str(snapshot.get("captured_utc") or "")
    base["snapshots"] = kept
    base["summary"] = {
        "snapshot_count": len(kept),
        "days_covered": len(days),
        "first_ist": str(kept[0].get("captured_ist") or "") if kept else "",
        "last_ist": str(kept[-1].get("captured_ist") or "") if kept else "",
        "avg_city_median_kmph": round(sum(meds) / len(meds), 1) if meds else None,
        "am_peak_median_kmph": round(sum(am_meds) / len(am_meds), 1) if am_meds else None,
        "pm_peak_median_kmph": round(sum(pm_meds) / len(pm_meds), 1) if pm_meds else None,
        "weekday_median_kmph": round(sum(weekday_meds) / len(weekday_meds), 1) if weekday_meds else None,
        "weekend_median_kmph": round(sum(weekend_meds) / len(weekend_meds), 1) if weekend_meds else None,
        "recurring_bottlenecks_count": recurring_count,
        "daily_trend": daily_trend,
        "chronic_bottlenecks": chronic[:15],
    }
    return base


def _fetch_json(url: str, timeout: int = 20) -> dict[str, Any] | None:
    try:
        req = Request(url, headers={"User-Agent": "ASTER-Chennai-ReliabilityCollector/1.0"})
        with urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def collect_and_write(output_path: Path, max_days: int = 30) -> dict[str, Any]:
    existing: dict[str, Any] | None = None
    if output_path.is_file():
        try:
            existing = json.loads(output_path.read_text(encoding="utf-8"))
        except Exception:
            existing = None

    summary_json = _fetch_json(SUMMARY_URL)
    speeds_json = _fetch_json(SPEEDS_URL)
    alerts_json = _fetch_json(ALERTS_URL)
    vp_json = _fetch_json(VP_URL)

    if summary_json is None and speeds_json is None and vp_json is None:
        raise RuntimeError("All upstream live Chennai feeds failed; archive left untouched.")

    snap = build_snapshot(summary_json, speeds_json, alerts_json, vp_json)
    updated = update_archive(existing, snap, max_days=max_days)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(updated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return updated


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_ARCHIVE_PATH)
    parser.add_argument("--max-days", type=int, default=30)
    args = parser.parse_args()
    result = collect_and_write(args.output, max_days=args.max_days)
    s = result["summary"]
    print(
        f"Updated reliability archive at {args.output}: "
        f"snapshots={s['snapshot_count']} days={s['days_covered']} "
        f"avg_median={s['avg_city_median_kmph']} km/h"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
