"""Unit tests for city-agnostic feeder audit and CMRL Phase 2 impact simulator."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import duckdb
from pyproj import Transformer

from core.contracts import CityCRS, CityConfig
from core.feeder_audit import run_feeder_audit
from lab.phase2_impact import (
    METRIC_EPSG,
    SIMULATION_SCENARIO,
    attach_intel_tables,
    compute_phase2_impact,
)

ROOT = Path(__file__).resolve().parents[1]
CITY_CONFIG_PATH = ROOT / "cities" / "chennai" / "city.config.json"


def _make_synthetic_toronto_cfg() -> CityConfig:
    """Build a non-Chennai CityConfig to prove core/feeder_audit.py is city-agnostic."""
    return CityConfig(
        city_id="ca-on-toronto",
        display_name="Toronto",
        timezone="America/Toronto",
        crs=CityCRS(
            display_epsg="EPSG:4326",
            metric_epsg="EPSG:32617",
            metric_description="WGS 84 / UTM zone 17N",
        ),
        jurisdictions=({"jurisdiction_id": "ca-on-toronto", "name": "City of Toronto"},),
        transit_operators=(
            {"operator_id": "TTC_BUS", "mode": "bus", "lifecycle": "operating"},
            {"operator_id": "TTC_SUBWAY", "mode": "metro", "lifecycle": "operating"},
            {"operator_id": "GO_RAIL", "mode": "suburban_rail", "lifecycle": "operating"},
            {"operator_id": "SCARBOROUGH_RT", "mode": "elevated_rail", "lifecycle": "operating"},
            {
                "operator_id": "ONTARIO_LINE",
                "mode": "metro",
                "lifecycle": "planned_under_construction",
            },
        ),
        radii_metres=(400, 800, 1600),
        raw={
            "screening_defaults": {
                "radii_metres": [400, 800, 1600],
                "frequent_departures_per_hour_min": 4,
            }
        },
    )


def _write_chennai_intel_fixture(
    qualified_dir: Path,
    include_worldpop: bool = True,
) -> None:
    """Write minimal qualified Chennai GTFS, Phase 2, wards, and WorldPop fixtures."""
    qualified_dir.mkdir(parents=True, exist_ok=True)

    # Ward 1 centered around (80.20, 13.05), Ward 2 centered around (80.26, 13.05)
    wards_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "source_record_id": "Ward_1",
                    "ward_no": 1,
                    "zone_no": "Z1",
                    "zone_name": "Zone One",
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [80.195, 13.045],
                            [80.205, 13.045],
                            [80.205, 13.055],
                            [80.195, 13.055],
                            [80.195, 13.045],
                        ]
                    ],
                },
            },
            {
                "type": "Feature",
                "properties": {
                    "source_record_id": "Ward_2",
                    "ward_no": 2,
                    "zone_no": "Z2",
                    "zone_name": "Zone Two",
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [80.255, 13.045],
                            [80.265, 13.045],
                            [80.265, 13.055],
                            [80.255, 13.055],
                            [80.255, 13.045],
                        ]
                    ],
                },
            },
        ],
    }
    (qualified_dir / "gcc_wards.geojson").write_text(
        json.dumps(wards_fc), encoding="utf-8"
    )

    # Operating stops: CMRL_P1 station in Ward 1 + 2 frequent MTC bus stops nearby,
    # plus 1 SRR station with 0 nearby bus stops.
    stops = [
        {
            "stop_id": "CMRL-01",
            "stop_name": "Ward 1 Metro",
            "operator_id": "CMRL_P1",
            "stop_lat": 13.0500,
            "stop_lon": 80.2000,
        },
        {
            "stop_id": "MTC-01",
            "stop_name": "Ward 1 Bus A",
            "operator_id": "MTC",
            "stop_lat": 13.0504,
            "stop_lon": 80.2004,
        },
        {
            "stop_id": "MTC-02",
            "stop_name": "Ward 1 Bus B",
            "operator_id": "MTC",
            "stop_lat": 13.0496,
            "stop_lon": 80.1996,
        },
        {
            "stop_id": "SRR-01",
            "stop_name": "Remote Suburban",
            "operator_id": "SRR",
            "stop_lat": 13.0900,
            "stop_lon": 80.2900,
        },
    ]
    (qualified_dir / "gtfs_stops.json").write_text(
        json.dumps(stops), encoding="utf-8"
    )

    calendar_rows = [
        {
            "service_id": "SVC-WD",
            "monday": 1,
            "tuesday": 1,
            "wednesday": 1,
            "thursday": 1,
            "friday": 1,
            "saturday": 1,
            "sunday": 1,
            "is_expired_against_utc_today": False,
        }
    ]
    (qualified_dir / "gtfs_calendar.json").write_text(
        json.dumps(calendar_rows), encoding="utf-8"
    )

    dep_lines = [
        "stop_id,trip_id,route_id,service_id,operator_id,mode,lifecycle,departure_seconds"
    ]
    # 8 departures in 07:00-09:00 => 4.0 dep/hr => frequent
    for sid, op, mode in [
        ("CMRL-01", "CMRL_P1", "metro"),
        ("MTC-01", "MTC", "bus"),
        ("MTC-02", "MTC", "bus"),
    ]:
        for i in range(8):
            dep_lines.append(
                f"{sid},T_{sid}_{i},R_{sid},SVC-WD,{op},{mode},operating,{7 * 3600 + i * 600}"
            )
    dep_lines.append(f"SRR-01,T_SRR_1,R_SRR,SVC-WD,SRR,suburban_rail,operating,{7 * 3600 + 300}")
    (qualified_dir / "gtfs_stop_departures.csv").write_text(
        "\n".join(dep_lines) + "\n", encoding="utf-8"
    )

    # Planned CMRL Phase 2 station in Ward 2 (previously zero Metro access)
    phase2_doc = {
        "schema_version": "aster-qualified-planned-transit/v1",
        "city_id": "in-tn-chennai",
        "source_key": "cmrl_phase2_planned",
        "operator_id": "CMRL_P2",
        "lifecycle": "planned_under_construction",
        "original_status": "planned_under_construction",
        "exclude_from_operating_metrics": True,
        "stations": [
            {
                "station_id": "CMRL2-C3-99",
                "station_name": "Ward 2 Planned Metro",
                "corridor_id": "C3",
                "operator_id": "CMRL_P2",
                "lifecycle": "planned_under_construction",
                "original_status": "planned_under_construction",
                "lat": 13.0500,
                "lon": 80.2600,
            }
        ],
    }
    (qualified_dir / "cmrl_phase2_planned.json").write_text(
        json.dumps(phase2_doc), encoding="utf-8"
    )

    if include_worldpop:
        transformer = Transformer.from_crs("EPSG:4326", METRIC_EPSG, always_xy=True)
        cells = [
            ("C1", 80.2002, 13.0502, 1200.0, "1"),  # Inside Ward 1 & within 400m of CMRL_P1
            ("C2", 80.2602, 13.0502, 2500.0, "2"),  # Inside Ward 2 & within 400m of CMRL_P2
            ("C3", 80.2640, 13.0540, 1000.0, "2"),  # Inside Ward 2, ~600m from CMRL_P2 (800m ring)
        ]
        with (qualified_dir / "worldpop_chennai_100m.csv").open(
            "w", encoding="utf-8", newline=""
        ) as handle:
            writer = csv.writer(handle)
            writer.writerow(
                ["cell_id", "lon", "lat", "x_metric", "y_metric", "population_modelled", "ward_no"]
            )
            for cid, lon, lat, pop, wno in cells:
                xm, ym = transformer.transform(lon, lat)
                writer.writerow([cid, lon, lat, xm, ym, pop, wno])


class TransitIntelTests(unittest.TestCase):
    def test_feeder_audit_is_city_agnostic_and_assigns_all_grades(self) -> None:
        feeder_src = (ROOT / "core" / "feeder_audit.py").read_text(encoding="utf-8").lower()
        for forbidden in ("chennai", "32644", "cmrl", "mtc", "mrts"):
            self.assertNotIn(
                forbidden,
                feeder_src,
                f"core/feeder_audit.py must not hardcode {forbidden!r}",
            )

        cfg = _make_synthetic_toronto_cfg()
        inv = Transformer.from_crs("EPSG:32617", "EPSG:4326", always_xy=True)
        fwd = Transformer.from_crs("EPSG:4326", "EPSG:32617", always_xy=True)
        base_x, base_y = fwd.transform(-79.3832, 43.6532)

        def pt_offset(dx_m: float, dy_m: float) -> tuple[float, float]:
            lon, lat = inv.transform(base_x + dx_m, base_y + dy_m)
            return lat, lon

        stops = []
        metrics = {}

        # Station 1 (strong): 3 frequent bus stops within 250m
        lat, lon = pt_offset(0, 0)
        stops.append({"stop_id": "ST-STRONG", "stop_name": "Union Subway", "operator_id": "TTC_SUBWAY", "stop_lat": lat, "stop_lon": lon})
        for i, dx in enumerate((50, 120, 200), start=1):
            blat, blon = pt_offset(dx, 0)
            bsid = f"BUS-S{i}"
            stops.append({"stop_id": bsid, "stop_name": f"Bus S{i}", "operator_id": "TTC_BUS", "stop_lat": blat, "stop_lon": blon})
            metrics[bsid] = {"weekday_am": {"departures": 10, "is_frequent": True, "operators": ["TTC_BUS"]}}

        # Station 2 (moderate): 1 frequent + 1 infrequent bus stop within 250m, plus 1 bus stop at 320m (outside)
        lat, lon = pt_offset(5000, 0)
        stops.append({"stop_id": "ST-MOD", "stop_name": "Exhibition GO", "operator_id": "GO_RAIL", "stop_lat": lat, "stop_lon": lon})
        for bsid, dx, is_freq in [("BUS-M1", 80, True), ("BUS-M2", 180, False), ("BUS-M3-FAR", 320, True)]:
            blat, blon = pt_offset(5000 + dx, 0)
            stops.append({"stop_id": bsid, "stop_name": bsid, "operator_id": "TTC_BUS", "stop_lat": blat, "stop_lon": blon})
            metrics[bsid] = {"weekday_am": {"departures": 10 if is_freq else 2, "is_frequent": is_freq, "operators": ["TTC_BUS"]}}

        # Station 3 (weak): 2 non-frequent bus stops within 250m
        lat, lon = pt_offset(10000, 0)
        stops.append({"stop_id": "ST-WEAK", "stop_name": "Ellesmere RT", "operator_id": "SCARBOROUGH_RT", "stop_lat": lat, "stop_lon": lon})
        for bsid, dx in [("BUS-W1", 100), ("BUS-W2", 240)]:
            blat, blon = pt_offset(10000 + dx, 0)
            stops.append({"stop_id": bsid, "stop_name": bsid, "operator_id": "TTC_BUS", "stop_lat": blat, "stop_lon": blon})
            metrics[bsid] = {"weekday_am": {"departures": 2, "is_frequent": False, "operators": ["TTC_BUS"]}}

        # Station 4 (isolated): 0 bus stops within 250m (nearest is 400m away)
        lat, lon = pt_offset(15000, 0)
        stops.append({"stop_id": "ST-ISO", "stop_name": "Isolated Station", "operator_id": "GO_RAIL", "stop_lat": lat, "stop_lon": lon})
        blat, blon = pt_offset(15400, 0)
        stops.append({"stop_id": "BUS-ISO-FAR", "stop_name": "Far Bus", "operator_id": "TTC_BUS", "stop_lat": blat, "stop_lon": blon})
        metrics["BUS-ISO-FAR"] = {"weekday_am": {"departures": 12, "is_frequent": True, "operators": ["TTC_BUS"]}}

        # Planned station must be ignored
        lat, lon = pt_offset(20000, 0)
        stops.append({"stop_id": "ST-PLANNED", "stop_name": "Planned Metro", "operator_id": "ONTARIO_LINE", "stop_lat": lat, "stop_lon": lon})

        audit = run_feeder_audit(
            cfg=cfg,
            stops=stops,
            stop_window_metrics=metrics,
            window_id="weekday_am",
            feeder_radius_m=250,
        )

        self.assertEqual(audit["city_id"], "ca-on-toronto")
        self.assertEqual(audit["metric_epsg"], "EPSG:32617")
        self.assertEqual(audit["summary"]["total_stations"], 4)
        self.assertEqual(audit["summary"]["strong"], 1)
        self.assertEqual(audit["summary"]["moderate"], 1)
        self.assertEqual(audit["summary"]["weak"], 1)
        self.assertEqual(audit["summary"]["isolated"], 1)

        by_id = {r["stop_id"]: r for r in audit["stations"]}
        self.assertNotIn("ST-PLANNED", by_id)
        self.assertEqual(by_id["ST-STRONG"]["feeder_grade"], "strong")
        self.assertEqual(by_id["ST-STRONG"]["frequent_bus_stops"], 3)
        self.assertEqual(by_id["ST-MOD"]["feeder_grade"], "moderate")
        self.assertEqual(by_id["ST-MOD"]["nearby_bus_stops"], 2)
        self.assertEqual(by_id["ST-MOD"]["frequent_bus_stops"], 1)
        self.assertEqual(by_id["ST-WEAK"]["feeder_grade"], "weak")
        self.assertEqual(by_id["ST-WEAK"]["nearby_bus_stops"], 2)
        self.assertEqual(by_id["ST-WEAK"]["frequent_bus_stops"], 0)
        self.assertEqual(by_id["ST-ISO"]["feeder_grade"], "isolated")
        self.assertEqual(by_id["ST-ISO"]["nearby_bus_stops"], 0)
        self.assertAlmostEqual(by_id["ST-ISO"]["nearest_bus_m"], 400.0, delta=2.0)

    def test_phase2_impact_with_and_without_worldpop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            q_dir = Path(tmp) / "qualified"
            _write_chennai_intel_fixture(q_dir, include_worldpop=True)

            impact = compute_phase2_impact(
                city_config_path=CITY_CONFIG_PATH,
                qualified_dir=q_dir,
                radii=(400, 800, 1600),
            )
            self.assertEqual(impact["scenario"], SIMULATION_SCENARIO)
            self.assertEqual(impact["metric_epsg"], METRIC_EPSG)
            self.assertTrue(impact["worldpop_attached"])
            self.assertEqual(impact["baseline_stations_count"], 1)
            self.assertEqual(impact["phase2_stations_count"], 1)
            self.assertEqual(impact["combined_stations_count"], 2)

            summary_by_r = {r["radius_m"]: r for r in impact["summary"]}
            self.assertEqual(set(summary_by_r.keys()), {400, 800, 1600})
            for r_val, row in summary_by_r.items():
                self.assertEqual(row["scenario"], SIMULATION_SCENARIO)
                self.assertGreater(row["incremental_area_km2"], 0.0)
                self.assertGreater(row["incremental_population"], 0.0)
                self.assertEqual(row["wards_gaining_access_count"], 1)

            # At 400m only C2 (2500) is newly covered; at 800m both C2+C3 (3500) are newly covered.
            self.assertEqual(summary_by_r[400]["baseline_population"], 1200.0)
            self.assertEqual(summary_by_r[400]["incremental_population"], 2500.0)
            self.assertEqual(summary_by_r[800]["incremental_population"], 3500.0)

            top_800 = impact["top_benefiting_wards"]["800"]
            self.assertEqual(len(top_800), 1)
            self.assertEqual(top_800[0]["ward_no"], 2)
            self.assertEqual(top_800[0]["scenario"], SIMULATION_SCENARIO)
            self.assertEqual(top_800[0]["incremental_population"], 3500.0)

            # Without WorldPop CSV, impact still computes area cleanly
            (q_dir / "worldpop_chennai_100m.csv").unlink()
            impact_no_pop = compute_phase2_impact(
                city_config_path=CITY_CONFIG_PATH,
                qualified_dir=q_dir,
                radii=(400, 800),
            )
            self.assertFalse(impact_no_pop["worldpop_attached"])
            for row in impact_no_pop["summary"]:
                self.assertIsNone(row["incremental_population"])
                self.assertGreater(row["incremental_area_km2"], 0.0)

    def test_attach_intel_tables_and_cli_persists_duckdb_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            q_dir = tmp_path / "qualified"
            db_path = tmp_path / "lab" / "aster_chennai_lab.duckdb"
            _write_chennai_intel_fixture(q_dir, include_worldpop=True)

            # Pre-create an existing table to verify attach_intel_tables preserves it
            db_path.parent.mkdir(parents=True, exist_ok=True)
            con = duckdb.connect(str(db_path))
            con.execute("CREATE TABLE existing_meta (k VARCHAR)")
            con.execute("INSERT INTO existing_meta VALUES ('keep')")
            con.close()

            result = attach_intel_tables(
                db_path=db_path,
                city_config_path=CITY_CONFIG_PATH,
                qualified_dir=q_dir,
            )
            self.assertEqual(result["feeder_audit_rows"], 2)
            self.assertEqual(result["feeder_audit_summary"]["moderate"], 1)
            self.assertEqual(result["feeder_audit_summary"]["isolated"], 1)
            self.assertEqual(result["phase2_scenario"], SIMULATION_SCENARIO)
            self.assertEqual(result["phase2_wards_rows"], 6)

            con = duckdb.connect(str(db_path), read_only=True)
            try:
                self.assertEqual(con.execute("SELECT k FROM existing_meta").fetchone()[0], "keep")
                feeder_rows = con.execute(
                    "SELECT stop_id, feeder_grade, nearby_bus_stops, frequent_bus_stops FROM feeder_audit ORDER BY stop_id"
                ).fetchall()
                self.assertEqual(
                    feeder_rows,
                    [("CMRL-01", "moderate", 2, 2), ("SRR-01", "isolated", 0, 0)],
                )
                p2_summary = con.execute(
                    "SELECT scenario, radius_m, incremental_population FROM phase2_impact_summary ORDER BY radius_m"
                ).fetchall()
                self.assertEqual(
                    p2_summary,
                    [
                        (SIMULATION_SCENARIO, 400, 2500.0),
                        (SIMULATION_SCENARIO, 800, 3500.0),
                        (SIMULATION_SCENARIO, 1600, 3500.0),
                    ],
                )
                p2_wards_scenarios = con.execute(
                    "SELECT DISTINCT scenario FROM phase2_impact_wards"
                ).fetchall()
                self.assertEqual(p2_wards_scenarios, [(SIMULATION_SCENARIO,)])
            finally:
                con.close()

            # Verify CLI entrypoint runs cleanly and outputs valid JSON
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "lab" / "phase2_impact.py"),
                    "--db-path",
                    str(db_path),
                    "--city-config",
                    str(CITY_CONFIG_PATH),
                    "--qualified-dir",
                    str(q_dir),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            cli_payload = json.loads(proc.stdout)
            self.assertEqual(cli_payload["phase2_scenario"], SIMULATION_SCENARIO)
            self.assertEqual(cli_payload["feeder_audit_rows"], 2)


if __name__ == "__main__":
    unittest.main()
