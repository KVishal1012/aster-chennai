"""Unit tests for the city-agnostic street-network walkshed engine and OSM context adapter."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from pyproj import Transformer

from cities.chennai.adapters.acquire_osm_context import (
    ODBL_ATTRIBUTION,
    REQUIRED_LICENCE,
    SOURCE_KEY,
    build_overpass_walk_network_query,
    overpass_json_to_geojson,
    parse_bbox_arg,
    qualify_osm_context,
)
from core.contracts import (
    CityCRS,
    CityConfig,
    load_city_config,
    sha256_file,
    validate_source_scoped_record,
)
from core.network_walkshed import build_pedestrian_graph, compute_network_walkshed

ROOT = Path(__file__).resolve().parents[1]
CHENNAI_DIR = ROOT / "cities" / "chennai"


def _make_grid_lines_metric(
    x_values: list[float],
    y_values: list[float],
    origin_x: float,
    origin_y: float,
    to_wgs84: Transformer,
    prefix: str,
) -> list[dict]:
    """Create a rectangular street grid in WGS84 GeoJSON from metric offsets."""
    features: list[dict] = []
    idx = 0
    # Horizontal streets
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
    # Vertical streets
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


class NetworkWalkshedTests(unittest.TestCase):
    def test_barrier_between_two_grids_yields_measurable_penalty(self) -> None:
        cfg = load_city_config(CHENNAI_DIR / "city.config.json")
        to_metric = Transformer.from_crs(
            cfg.crs.display_epsg, cfg.crs.metric_epsg, always_xy=True
        )
        to_wgs84 = Transformer.from_crs(
            cfg.crs.metric_epsg, cfg.crs.display_epsg, always_xy=True
        )

        # Center around central Chennai in metric coordinates
        origin_x, origin_y = to_metric.transform(80.26, 13.06)

        # Two street grids separated by a 200 m canal/railway barrier (x in [-100, +100])
        west_grid = _make_grid_lines_metric(
            x_values=[-600.0, -500.0, -400.0, -300.0, -200.0, -100.0],
            y_values=[-400.0, -200.0, 0.0, 200.0, 400.0],
            origin_x=origin_x,
            origin_y=origin_y,
            to_wgs84=to_wgs84,
            prefix="west",
        )
        east_grid = _make_grid_lines_metric(
            x_values=[100.0, 200.0, 300.0, 400.0, 500.0, 600.0],
            y_values=[-400.0, -200.0, 0.0, 200.0, 400.0],
            origin_x=origin_x,
            origin_y=origin_y,
            to_wgs84=to_wgs84,
            prefix="east",
        )

        streets_no_bridge = {
            "type": "FeatureCollection",
            "features": west_grid + east_grid,
        }

        # Place transit stop on the west bank edge of the canal at (-100, 0)
        stop_lon, stop_lat = to_wgs84.transform(origin_x - 100.0, origin_y)
        stops = [
            {
                "stop_id": "STOP-WEST-1",
                "stop_lat": stop_lat,
                "stop_lon": stop_lon,
                "lifecycle": "operating",
            }
        ]

        res_barrier = compute_network_walkshed(
            cfg=cfg,
            stops=stops,
            streets_geojson=streets_no_bridge,
            max_distance_m=800,
            corridor_buffer_m=30,
        )

        self.assertEqual(res_barrier["stops_input"], 1)
        self.assertEqual(res_barrier["stops_snapped"], 1)
        self.assertEqual(res_barrier["stops_unsnapped"], 0)
        self.assertGreater(res_barrier["euclidean_area_m2"], 0.0)
        self.assertGreater(res_barrier["network_area_m2"], 0.0)
        self.assertLess(
            res_barrier["network_area_m2"], res_barrier["euclidean_area_m2"]
        )
        self.assertGreater(res_barrier["network_to_euclidean_ratio"], 0.0)
        self.assertLess(res_barrier["network_to_euclidean_ratio"], 1.0)
        self.assertGreater(res_barrier["barrier_penalty_pct"], 0.0)
        self.assertIsNotNone(res_barrier["walkshed_geojson"])

        # Now add a pedestrian footbridge across the canal from (-100, 0) to (+100, 0)
        bridge_feature = {
            "type": "Feature",
            "properties": {"osm_id": "bridge-1", "highway": "footway"},
            "geometry": {
                "type": "LineString",
                "coordinates": [
                    list(to_wgs84.transform(origin_x - 100.0, origin_y)),
                    list(to_wgs84.transform(origin_x + 100.0, origin_y)),
                ],
            },
        }
        streets_with_bridge = {
            "type": "FeatureCollection",
            "features": west_grid + east_grid + [bridge_feature],
        }
        res_bridged = compute_network_walkshed(
            cfg=cfg,
            stops=stops,
            streets_geojson=streets_with_bridge,
            max_distance_m=800,
            corridor_buffer_m=30,
        )

        self.assertGreater(
            res_bridged["network_area_m2"], res_barrier["network_area_m2"]
        )
        self.assertLess(
            res_bridged["barrier_penalty_pct"], res_barrier["barrier_penalty_pct"]
        )

    def test_city_agnostic_and_excludes_motorways_and_far_stops(self) -> None:
        # Synthetic non-Chennai city pack (Toronto UTM 17N)
        toronto_cfg = CityConfig(
            city_id="ca-on-toronto",
            display_name="Toronto",
            timezone="America/Toronto",
            crs=CityCRS(
                display_epsg="EPSG:4326",
                metric_epsg="EPSG:32617",
                metric_description="WGS 84 / UTM zone 17N",
            ),
            jurisdictions=(),
            transit_operators=(),
            radii_metres=(400, 800),
            raw={},
        )
        to_metric = Transformer.from_crs("EPSG:4326", "EPSG:32617", always_xy=True)
        to_wgs84 = Transformer.from_crs("EPSG:32617", "EPSG:4326", always_xy=True)
        ox, oy = to_metric.transform(-79.3832, 43.6532)

        streets = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"highway": "residential"},
                    "geometry": {
                        "type": "MultiLineString",
                        "coordinates": [
                            [
                                list(to_wgs84.transform(ox, oy)),
                                list(to_wgs84.transform(ox + 300.0, oy)),
                            ],
                            [
                                list(to_wgs84.transform(ox + 300.0, oy)),
                                list(to_wgs84.transform(ox + 300.0, oy + 300.0)),
                            ],
                        ],
                    },
                },
                {
                    "type": "Feature",
                    "properties": {"highway": "motorway"},
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [
                            list(to_wgs84.transform(ox, oy)),
                            list(to_wgs84.transform(ox - 500.0, oy)),
                        ],
                    },
                },
            ],
        }

        graph = build_pedestrian_graph(toronto_cfg, streets)
        self.assertEqual(graph.metric_epsg, "EPSG:32617")
        self.assertEqual(graph.edge_count, 2)  # Motorway excluded

        near_lon, near_lat = to_wgs84.transform(ox + 10.0, oy)
        far_lon, far_lat = to_wgs84.transform(ox + 2000.0, oy + 2000.0)
        stops = [
            {"stop_id": "TTC-1", "stop_lat": near_lat, "stop_lon": near_lon},
            {"stop_id": "TTC-FAR", "stop_lat": far_lat, "stop_lon": far_lon},
            {
                "stop_id": "TTC-PLANNED",
                "stop_lat": near_lat,
                "stop_lon": near_lon,
                "lifecycle": "planned_under_construction",
            },
        ]

        res = compute_network_walkshed(
            cfg=toronto_cfg,
            stops=stops,
            streets_geojson=streets,
            max_distance_m=500,
            corridor_buffer_m=25,
        )
        self.assertEqual(res["city_id"], "ca-on-toronto")
        self.assertEqual(res["metric_epsg"], "EPSG:32617")
        self.assertEqual(res["stops_input"], 2)  # planned stop excluded
        self.assertEqual(res["stops_snapped"], 1)
        self.assertEqual(res["stops_unsnapped"], 1)
        self.assertGreater(res["network_area_m2"], 0.0)
        self.assertGreater(res["barrier_penalty_pct"], 0.0)

        # Ensure core/network_walkshed.py contains no hardcoded city/EPSG/operator strings
        src_text = (ROOT / "core" / "network_walkshed.py").read_text(encoding="utf-8")
        for forbidden in ("chennai", "EPSG:32644", "EPSG:4326", "CMRL", "MTC"):
            self.assertNotIn(forbidden.lower(), src_text.lower())


class OsmContextAdapterTests(unittest.TestCase):
    def test_qualify_osm_context_records_sha256_receipt_and_odbl_attribution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            input_geojson = tmp_path / "chennai_streets_sample.geojson"
            sample_fc = {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {
                            "osm_id": 1001,
                            "highway": "residential",
                            "name": "Sample Walk Street",
                        },
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[80.255, 13.060], [80.260, 13.060]],
                        },
                    },
                    {
                        "type": "Feature",
                        "properties": {
                            "osm_id": 1002,
                            "highway": "footway",
                            "name": "Sample Footpath",
                        },
                        "geometry": {
                            "type": "MultiLineString",
                            "coordinates": [
                                [[80.260, 13.060], [80.260, 13.064]],
                                [[80.260, 13.064], [80.263, 13.064]],
                            ],
                        },
                    },
                    {
                        "type": "Feature",
                        "properties": {"osm_id": 9999, "name": "Non-line POI"},
                        "geometry": {
                            "type": "Point",
                            "coordinates": [80.258, 13.062],
                        },
                    },
                ],
            }
            input_geojson.write_text(json.dumps(sample_fc), encoding="utf-8")
            expected_sha = sha256_file(input_geojson)

            out_dir = tmp_path / "qualified"
            report = qualify_osm_context(
                input_geojson=input_geojson,
                city_config_path=CHENNAI_DIR / "city.config.json",
                sources_path=CHENNAI_DIR / "sources.json",
                out_dir=out_dir,
            )

            receipt_file = out_dir / "osm_context_receipt.json"
            self.assertTrue(receipt_file.is_file())
            receipt_doc = json.loads(receipt_file.read_text(encoding="utf-8"))

            self.assertEqual(report["source_key"], SOURCE_KEY)
            self.assertEqual(receipt_doc["receipt"]["source_key"], SOURCE_KEY)
            self.assertEqual(receipt_doc["receipt"]["sha256"], expected_sha)
            self.assertEqual(len(receipt_doc["receipt"]["sha256"]), 64)
            self.assertEqual(receipt_doc["receipt"]["licence"], REQUIRED_LICENCE)
            self.assertEqual(receipt_doc["licence"], REQUIRED_LICENCE)
            self.assertTrue(receipt_doc["attribution_required"])
            self.assertEqual(receipt_doc["attribution"], ODBL_ATTRIBUTION)
            self.assertIn("ODbL-1.0", receipt_doc["attribution"])
            self.assertIn("OpenStreetMap", receipt_doc["attribution"])
            self.assertTrue(receipt_doc["context_only"])
            self.assertTrue(receipt_doc["not_official_registry"])
            self.assertIn("context only", receipt_doc["usage_label"].lower())
            self.assertEqual(receipt_doc["features_input"], 3)
            self.assertEqual(receipt_doc["features_accepted"], 2)
            self.assertEqual(receipt_doc["features_excluded"], 1)

            qualified_geojson_path = out_dir / "osm_chennai_context.geojson"
            self.assertTrue(qualified_geojson_path.is_file())
            qualified_fc = json.loads(qualified_geojson_path.read_text(encoding="utf-8"))
            self.assertTrue(qualified_fc["context_only"])
            self.assertEqual(qualified_fc["licence"], REQUIRED_LICENCE)
            self.assertEqual(len(qualified_fc["features"]), 2)
            for feat in qualified_fc["features"]:
                validate_source_scoped_record(feat["properties"])
                self.assertTrue(feat["properties"]["context_only"])
                self.assertEqual(feat["properties"]["licence"], REQUIRED_LICENCE)

            # End-to-end integration: qualified OSM GeoJSON works directly in walkshed engine
            cfg = load_city_config(CHENNAI_DIR / "city.config.json")
            walkshed = compute_network_walkshed(
                cfg=cfg,
                stops=[{"stop_id": "S1", "stop_lat": 13.060, "stop_lon": 80.255}],
                streets_geojson=qualified_geojson_path,
                max_distance_m=800,
                corridor_buffer_m=30,
            )
            self.assertEqual(walkshed["stops_snapped"], 1)
            self.assertGreater(walkshed["network_area_m2"], 0.0)
            self.assertGreater(walkshed["barrier_penalty_pct"], 0.0)

    def test_overpass_helpers_and_fail_closed_validation(self) -> None:
        bbox = parse_bbox_arg("80.24,13.04,80.28,13.08")
        self.assertEqual(bbox, (80.24, 13.04, 80.28, 13.08))
        query = build_overpass_walk_network_query(bbox)
        self.assertIn("(13.04,80.24,13.08,80.28)", query)
        self.assertIn('way["highway"]', query)

        overpass_sample = {
            "elements": [
                {
                    "type": "way",
                    "id": 555,
                    "tags": {"highway": "residential", "name": "Canal Bank Rd"},
                    "geometry": [
                        {"lat": 13.05, "lon": 80.25},
                        {"lat": 13.055, "lon": 80.25},
                    ],
                }
            ]
        }
        fc = overpass_json_to_geojson(overpass_sample)
        self.assertEqual(fc["type"], "FeatureCollection")
        self.assertEqual(len(fc["features"]), 1)
        self.assertEqual(fc["features"][0]["properties"]["osm_id"], 555)
        self.assertEqual(fc["features"][0]["geometry"]["type"], "LineString")

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                qualify_osm_context(
                    input_geojson=None,
                    city_config_path=CHENNAI_DIR / "city.config.json",
                    sources_path=CHENNAI_DIR / "sources.json",
                    out_dir=Path(tmp),
                    overpass_bbox=None,
                )


if __name__ == "__main__":
    unittest.main()
