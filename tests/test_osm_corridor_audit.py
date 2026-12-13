"""Unit tests for the Real-Barrier OSM Walking Shed Corridor Audit (lab/osm_corridor_audit.py)."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError

import duckdb
from pyproj import Transformer

from cities.chennai.adapters.acquire_osm_context import fetch_overpass_streets_geojson
from core.contracts import load_city_config
from lab.osm_corridor_audit import (
    OSM_ODBL_ATTRIBUTION,
    compute_preset_bbox_wgs84,
    main as audit_cli_main,
    run_corridor_walkshed_audit,
)

ROOT = Path(__file__).resolve().parents[1]
CITY_CONFIG_PATH = ROOT / "cities" / "chennai" / "city.config.json"
PRESETS_PATH = ROOT / "cities" / "chennai" / "presets.json"


def _make_grid_lines_metric(
    x_values: list[float],
    y_values: list[float],
    origin_x: float,
    origin_y: float,
    to_wgs84: Transformer,
    prefix: str,
) -> list[dict]:
    """Build a metric street grid projected to WGS84 LineString features."""
    features: list[dict] = []
    idx = 0
    for dy in y_values:
        coords = [
            list(to_wgs84.transform(origin_x + dx, origin_y + dy))
            for dx in x_values
        ]
        idx += 1
        features.append(
            {
                "type": "Feature",
                "properties": {"osm_id": f"{prefix}-h-{idx}", "highway": "residential"},
                "geometry": {"type": "LineString", "coordinates": coords},
            }
        )
    for dx in x_values:
        coords = [
            list(to_wgs84.transform(origin_x + dx, origin_y + dy))
            for dy in y_values
        ]
        idx += 1
        features.append(
            {
                "type": "Feature",
                "properties": {"osm_id": f"{prefix}-v-{idx}", "highway": "residential"},
                "geometry": {"type": "LineString", "coordinates": coords},
            }
        )
    return features


def _build_fixture_stops_and_streets() -> tuple[list[dict], dict]:
    """Create deterministic stops and barrier-divided street grids around Chennai presets."""
    cfg = load_city_config(CITY_CONFIG_PATH)
    presets_doc = json.loads(PRESETS_PATH.read_text(encoding="utf-8"))
    to_metric = Transformer.from_crs(
        cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
    )
    to_wgs84 = Transformer.from_crs(
        cfg.crs.metric_epsg, cfg.crs.display_epsg, always_xy=True
    )

    stops: list[dict] = []
    street_features: list[dict] = []

    for idx, preset in enumerate(presets_doc["presets"], start=1):
        pid = preset["preset_id"]
        lon, lat = preset["center_wgs84"]
        cx, cy = to_metric.transform(float(lon), float(lat))

        # West bank walkable grid and isolated East bank grid separated by a 200 m rail/canal barrier
        west_grid = _make_grid_lines_metric(
            x_values=[-500.0, -400.0, -300.0, -200.0, -100.0],
            y_values=[-400.0, -200.0, 0.0, 200.0, 400.0],
            origin_x=cx,
            origin_y=cy,
            to_wgs84=to_wgs84,
            prefix=f"{pid}-west",
        )
        east_grid = _make_grid_lines_metric(
            x_values=[100.0, 200.0, 300.0, 400.0, 500.0],
            y_values=[-400.0, -200.0, 0.0, 200.0, 400.0],
            origin_x=cx,
            origin_y=cy,
            to_wgs84=to_wgs84,
            prefix=f"{pid}-east",
        )
        street_features.extend(west_grid)
        street_features.extend(east_grid)

        # Operating stop snapped to the west bank (-100, 0) within 2200 m of preset center
        s1_lon, s1_lat = to_wgs84.transform(cx - 100.0, cy)
        stops.append(
            {
                "stop_id": f"STOP-{idx}-A",
                "stop_name": f"{pid} West Bank Stop",
                "stop_lat": s1_lat,
                "stop_lon": s1_lon,
                "operator_id": "MTC",
                "lifecycle": "operating",
            }
        )

        # Second operating stop at (-300, 200) within 2200 m of preset center
        s2_lon, s2_lat = to_wgs84.transform(cx - 300.0, cy + 200.0)
        stops.append(
            {
                "stop_id": f"STOP-{idx}-B",
                "stop_name": f"{pid} Residential Stop",
                "stop_lat": s2_lat,
                "stop_lon": s2_lon,
                "operator_id": "CMRL_P1",
                "lifecycle": "operating",
            }
        )

        # Out-of-clip stop at 2600 m from center (must be filtered out when clip=2200 m)
        far_lon, far_lat = to_wgs84.transform(cx + 2600.0, cy)
        stops.append(
            {
                "stop_id": f"STOP-{idx}-FAR",
                "stop_name": f"{pid} Outside Clip Stop",
                "stop_lat": far_lat,
                "stop_lon": far_lon,
                "operator_id": "MTC",
                "lifecycle": "operating",
            }
        )

        # Planned stop (must be excluded from operating walkshed audit)
        stops.append(
            {
                "stop_id": f"STOP-{idx}-PLANNED",
                "stop_name": f"{pid} Planned Phase 2 Stop",
                "stop_lat": s1_lat,
                "stop_lon": s1_lon,
                "operator_id": "CMRL_P2",
                "lifecycle": "planned_under_construction",
            }
        )

    streets_fc = {
        "type": "FeatureCollection",
        "features": street_features,
    }
    return stops, streets_fc


class OsmCorridorAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.stops, cls.streets_fc = _build_fixture_stops_and_streets()

    def test_run_corridor_walkshed_audit_across_presets_and_odbl_attribution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            qualified_dir = tmp_path / "qualified"
            qualified_dir.mkdir(parents=True, exist_ok=True)
            (qualified_dir / "gtfs_stops.json").write_text(
                json.dumps(self.stops), encoding="utf-8"
            )
            streets_path = tmp_path / "streets.geojson"
            streets_path.write_text(json.dumps(self.streets_fc), encoding="utf-8")

            res = run_corridor_walkshed_audit(
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                qualified_dir=qualified_dir,
                streets_geojson_path=streets_path,
                db_path=None,
                radii=(400, 800),
                preset_Distance_clip_m=2200,
            )

            self.assertEqual(res["city_id"], "in-tn-chennai")
            self.assertEqual(res["metric_epsg"], "EPSG:32644")
            self.assertEqual(res["attribution"], OSM_ODBL_ATTRIBUTION)
            self.assertIn("ODbL-1.0", res["attribution"])
            self.assertFalse(res["db_persisted"])

            rows = res["results"]
            expected_rows = len(json.loads(PRESETS_PATH.read_text(encoding="utf-8"))["presets"]) * 2
            self.assertEqual(len(rows), expected_rows)

            required_fields = {
                "preset_id",
                "label",
                "radius_m",
                "snapped_stops_count",
                "euclidean_area_m2",
                "network_area_m2",
                "network_to_euclidean_ratio",
                "barrier_penalty_pct",
                "attribution",
            }
            seen_pairs: set[tuple[str, int]] = set()
            for row in rows:
                self.assertTrue(required_fields.issubset(row.keys()))
                self.assertEqual(row["attribution"], OSM_ODBL_ATTRIBUTION)
                self.assertEqual(row["snapped_stops_count"], 2)
                self.assertGreater(row["euclidean_area_m2"], 0.0)
                self.assertGreater(row["network_area_m2"], 0.0)
                self.assertLess(row["network_area_m2"], row["euclidean_area_m2"])
                self.assertGreater(row["network_to_euclidean_ratio"], 0.0)
                self.assertLess(row["network_to_euclidean_ratio"], 1.0)
                self.assertGreater(row["barrier_penalty_pct"], 0.0)
                seen_pairs.add((row["preset_id"], row["radius_m"]))

            presets_doc = json.loads(PRESETS_PATH.read_text(encoding="utf-8"))
            expected_pairs = {
                (p["preset_id"], r)
                for p in presets_doc["presets"]
                for r in (400, 800)
            }
            self.assertEqual(seen_pairs, expected_pairs)

    def test_duckdb_osm_walkshed_audit_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            qualified_dir = tmp_path / "qualified"
            qualified_dir.mkdir(parents=True, exist_ok=True)
            (qualified_dir / "gtfs_stops.json").write_text(
                json.dumps(self.stops), encoding="utf-8"
            )
            streets_path = tmp_path / "streets.geojson"
            streets_path.write_text(json.dumps(self.streets_fc), encoding="utf-8")

            # 1) When db_path is provided but does not exist, does not create a stray DB file
            missing_db = tmp_path / "nonexistent.duckdb"
            res_no_db = run_corridor_walkshed_audit(
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                qualified_dir=qualified_dir,
                streets_geojson_path=streets_path,
                db_path=missing_db,
                radii=(400, 800),
            )
            self.assertFalse(res_no_db["db_persisted"])
            self.assertFalse(missing_db.exists())

            # 2) When db_path exists, persists osm_walkshed_audit table in DuckDB
            db_path = tmp_path / "aster_chennai_lab.duckdb"
            duckdb.connect(str(db_path)).close()

            res = run_corridor_walkshed_audit(
                city_config_path=CITY_CONFIG_PATH,
                presets_path=PRESETS_PATH,
                qualified_dir=qualified_dir,
                streets_geojson_path=streets_path,
                db_path=db_path,
                radii=(400, 800),
                preset_Distance_clip_m=2200,
            )
            self.assertTrue(res["db_persisted"])

            con = duckdb.connect(str(db_path), read_only=True)
            try:
                db_rows = con.execute(
                    """
                    SELECT
                        preset_id,
                        label,
                        radius_m,
                        snapped_stops_count,
                        euclidean_area_m2,
                        network_area_m2,
                        network_to_euclidean_ratio,
                        barrier_penalty_pct,
                        attribution
                    FROM osm_walkshed_audit
                    ORDER BY preset_id, radius_m
                    """
                ).fetchall()
            finally:
                con.close()

            expected_rows = len(json.loads(PRESETS_PATH.read_text(encoding="utf-8"))["presets"]) * 2
            self.assertEqual(len(db_rows), expected_rows)
            for (
                preset_id,
                label,
                radius_m,
                snapped_cnt,
                euc_area,
                net_area,
                ratio,
                penalty_pct,
                attribution,
            ) in db_rows:
                self.assertTrue(preset_id)
                self.assertTrue(label)
                self.assertIn(radius_m, (400, 800))
                self.assertEqual(snapped_cnt, 2)
                self.assertGreater(euc_area, net_area)
                self.assertGreater(ratio, 0.0)
                self.assertGreater(penalty_pct, 0.0)
                self.assertEqual(attribution, OSM_ODBL_ATTRIBUTION)

    def test_cli_fail_closed_and_overpass_preset_fetch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            qualified_dir = tmp_path / "qualified"
            qualified_dir.mkdir(parents=True, exist_ok=True)
            (qualified_dir / "gtfs_stops.json").write_text(
                json.dumps(self.stops), encoding="utf-8"
            )
            streets_path = tmp_path / "streets.geojson"
            streets_path.write_text(json.dumps(self.streets_fc), encoding="utf-8")
            db_path = tmp_path / "lab.duckdb"
            duckdb.connect(str(db_path)).close()

            # 1) Fail closed when neither --streets-geojson nor --fetch-overpass-preset is provided
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                with self.assertRaises(SystemExit) as ctx:
                    audit_cli_main(
                        [
                            "--city-config",
                            str(CITY_CONFIG_PATH),
                            "--presets",
                            str(PRESETS_PATH),
                            "--qualified-dir",
                            str(qualified_dir),
                            "--db-path",
                            str(db_path),
                        ]
                    )
            self.assertNotEqual(ctx.exception.code, 0)
            self.assertIn("Fail-closed", err_buf.getvalue())

            # 2) Fail closed when --streets-geojson points to a missing file
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                with self.assertRaises(SystemExit) as ctx:
                    audit_cli_main(
                        [
                            "--streets-geojson",
                            str(tmp_path / "missing_streets.geojson"),
                            "--city-config",
                            str(CITY_CONFIG_PATH),
                            "--presets",
                            str(PRESETS_PATH),
                            "--qualified-dir",
                            str(qualified_dir),
                            "--db-path",
                            str(db_path),
                        ]
                    )
            self.assertNotEqual(ctx.exception.code, 0)
            self.assertIn("Fail-closed", err_buf.getvalue())

            # 3) Fail closed when --fetch-overpass-preset fails (Overpass unreachable) and no --streets-geojson
            err_buf = io.StringIO()
            with patch(
                "cities.chennai.adapters.acquire_osm_context.fetch_overpass_streets_geojson",
                side_effect=URLError("Overpass endpoint unreachable"),
            ):
                with redirect_stderr(err_buf):
                    with self.assertRaises(SystemExit) as ctx:
                        audit_cli_main(
                            [
                                "--fetch-overpass-preset",
                                "central-guindy-alandur",
                                "--city-config",
                                str(CITY_CONFIG_PATH),
                                "--presets",
                                str(PRESETS_PATH),
                                "--qualified-dir",
                                str(qualified_dir),
                                "--db-path",
                                str(db_path),
                            ]
                        )
            self.assertNotEqual(ctx.exception.code, 0)
            self.assertIn("Fail-closed", err_buf.getvalue())

            # 4) Succeeds via --fetch-overpass-preset when Overpass returns walkable streets
            out_buf = io.StringIO()
            with patch(
                "cities.chennai.adapters.acquire_osm_context.fetch_overpass_streets_geojson",
                return_value=self.streets_fc,
            ) as mock_overpass:
                with redirect_stdout(out_buf):
                    rc = audit_cli_main(
                        [
                            "--fetch-overpass-preset",
                            "central-guindy-alandur",
                            "--city-config",
                            str(CITY_CONFIG_PATH),
                            "--presets",
                            str(PRESETS_PATH),
                            "--qualified-dir",
                            str(qualified_dir),
                            "--db-path",
                            str(db_path),
                        ]
                    )
            self.assertEqual(rc, 0)
            mock_overpass.assert_called_once()
            called_bbox = mock_overpass.call_args[0][0]
            cfg = load_city_config(CITY_CONFIG_PATH)
            expected_bbox = compute_preset_bbox_wgs84(cfg, [80.201, 13.004], clip_m=2200.0)
            self.assertEqual(called_bbox, expected_bbox)

            cli_payload = json.loads(out_buf.getvalue())
            self.assertEqual(cli_payload["attribution"], OSM_ODBL_ATTRIBUTION)
            expected_rows = len(json.loads(PRESETS_PATH.read_text(encoding="utf-8"))["presets"]) * 2
            self.assertEqual(len(cli_payload["results"]), expected_rows)
            self.assertTrue(cli_payload["db_persisted"])

            # 5) Also verify acquire_osm_context.fetch_overpass_streets_geojson delegates to fetch_overpass_bbox
            with patch(
                "cities.chennai.adapters.acquire_osm_context.fetch_overpass_bbox",
                return_value=self.streets_fc,
            ) as mock_bbox:
                fc = fetch_overpass_streets_geojson(expected_bbox)
                self.assertEqual(fc, self.streets_fc)
                mock_bbox.assert_called_once()


if __name__ == "__main__":
    unittest.main()
