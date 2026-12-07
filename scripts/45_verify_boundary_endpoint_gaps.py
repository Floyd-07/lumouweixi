"""从保存的原路径、边界及源边读回重放端点距离、沿路缺口与诊断计数。"""

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely
from shapely.geometry import LineString, Point
from shapely.ops import substring

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/boundary_endpoint_gap_audit_v1"


def main():
    spec = importlib.util.spec_from_file_location("boundary_gap", ROOT / "scripts/44_audit_boundary_endpoint_gaps.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    router = module.load_script("24_reconstruct_major_road_routes")
    semantic = module.load_script("35_audit_endpoint_descriptor_semantics")
    audit = json.loads((OUT / "audit.json").read_text(encoding="utf-8"))
    assert audit["config"] == json.loads((ROOT / "configs/risk/boundary_endpoint_gap_audit.json").read_text(encoding="utf-8"))
    for path, digest in audit["input_sha256"].items():
        assert router.file_sha256(ROOT / path) == digest
    for name, digest in audit["output_sha256"].items():
        assert router.file_sha256(OUT / name) == digest
    assert router.file_sha256(ROOT / "data/processed/major_road_routes_v1/audit.json") == audit["baseline_audit_sha256"]
    districts = gpd.read_parquet(ROOT / "data/processed/london_lad_dec2024_bfe.parquet")
    code = next(column for column in districts.columns if column.lower().endswith("cd") and column.lower().startswith("lad"))
    boundary = shapely.union_all(districts.geometry.boundary.array)
    checks = pd.read_parquet(OUT / "boundary_endpoint_checks.parquet")
    comparison = pd.read_csv(OUT / "endpoint_proximity_comparison.csv")
    assert not checks.duplicated(["year", "route_id", "source_endpoint", "expected_label"]).any()
    for year in audit["config"]["years"]:
        routes = gpd.read_parquet(ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_routes_{year}.parquet").set_index("route_id")
        endpoints = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
        qualified = pd.read_parquet(ROOT / f"data/processed/endpoint_descriptor_audit_v1/experimental_route_descriptor_evidence_{year}.parquet").set_index("route_id")
        frame = checks.loc[checks.year.eq(year)]
        for row in frame.itertuples():
            route = routes.loc[row.route_id]
            official = endpoints.loc[endpoints.count_point_id.eq(row.count_point_id) & endpoints.source_endpoint.eq(row.source_endpoint)].geometry.iloc[0]
            geometry_parts = list(route.geometry.geoms)
            actual = Point(geometry_parts[0].coords[0]) if row.source_endpoint == "source_first" else Point(geometry_parts[-1].coords[-1])
            window = semantic.path_endpoint_window(route.geometry, row.source_endpoint, 30.)
            assert abs(official.distance(boundary) - row.official_to_boundary_m) < .000001
            assert abs(actual.distance(boundary) - row.actual_endpoint_to_boundary_m) < .000001
            assert abs(window.distance(boundary) - row.actual_window_to_boundary_m) < .000001
            assert (official.distance(boundary) <= 30. and window.intersects(boundary)) == row.strict_actual_crossing_evidence
            assert row.qualified_candidate == qualified.loc[row.route_id, "geometry_and_static_checks_no_conflict"]
            for threshold in audit["config"]["proximity_comparison_m"]:
                assert module.nearby_boundary(official.distance(boundary), actual.distance(boundary), threshold) == getattr(row, f"endpoint_proximity_at_{int(threshold)}m")
        for threshold in audit["config"]["proximity_comparison_m"]:
            summary = comparison.loc[comparison.year.eq(year) & comparison.threshold_m.eq(threshold)].iloc[0]
            passing = frame.loc[frame.qualified_candidate]
            assert len(frame) == summary.boundary_descriptor_checks
            assert len(passing) == summary.qualified_endpoint_checks
            assert passing.strict_actual_crossing_evidence.sum() == summary.qualified_strict_crossing_checks
            assert passing[f"endpoint_proximity_at_{int(threshold)}m"].sum() == summary.qualified_proximity_checks
    layers = gpd.read_parquet(OUT / "focus_geometry_comparison_2025.parquet").set_index("kind")
    edge = layers.loc["complete_terminal_source_edge", "geometry"]
    hypotheses = json.loads((OUT / "same_source_edge_continuation.json").read_text(encoding="utf-8"))
    raw_source = json.loads((ROOT / "data/processed/targeted_route_search_v1/raw_expanded_route_evidence.json").read_text(encoding="utf-8"))
    from pyproj import Transformer

    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    xy = {row["node_id"]: projection.transform(row["longitude"], row["latitude"]) for row in raw_source["node_locations_wgs84"]}
    ways = {row["way_id"]: row for row in raw_source["ways"]}

    def signature(point):
        return sorted(districts.loc[districts.geometry.contains(point), code].astype(str))

    for row in hypotheses:
        crossing = Point(row["x"], row["y"])
        assert edge.distance(crossing) < .000001 and boundary.distance(crossing) < .000001
        replay = module.same_edge_continuation(edge, row["original_from_m"], row["original_to_m"], "source_last", boundary, signature)
        found = replay["crossings"][0]
        assert abs(found["along_edge_gap_m"] - row["along_edge_gap_m"]) < .000001
        assert found["before_district_ids"] == row["before_district_ids"] and found["after_district_ids"] == row["after_district_ids"]
        extension = substring(edge, row["original_to_m"], row["measure_m"])
        assert abs(extension.length - row["along_edge_gap_m"]) < .000001
        assert abs(row["hypothetical_length_to_boundary_m"] - row["original_length_m"] - extension.length) < .000001
        for segment in row["extension_raw_segments"]:
            assert len(segment["way_ids"]) == 1
            way_nodes = ways[segment["way_ids"][0]]["node_refs"]
            index = way_nodes.index(segment["a"])
            assert (index > 0 and way_nodes[index - 1] == segment["b"]) or (index < len(way_nodes) - 1 and way_nodes[index + 1] == segment["b"])
            segment_geometry = LineString([xy[segment["a"]], xy[segment["b"]]])
            assert segment_geometry.distance(Point(extension.coords[0])) < .1
            assert segment_geometry.distance(Point(extension.coords[-1])) < .1
            assert segment["lo"] <= row["original_to_m"] < row["measure_m"] <= segment["hi"]
        assert not row["actual_candidate_modified"] and not row["baseline_candidate_promoted"]
    proof = {"boundary_endpoint_checks_verified": len(checks), "proximity_summaries_verified": len(comparison),
             "same_edge_hypotheses_verified": len(hypotheses), "baseline_unchanged": True, "actual_candidates_modified": 0, "baseline_promotions": 0}
    (ROOT / "reports/boundary-endpoint-gap-verification.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(json.dumps(proof), flush=True)


if __name__ == "__main__":
    main()
