"""从保存来源重放实际原始节点到达、环岛源区间重叠和单候选端点配对。"""

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/ring_path_evidence_experiment_v1"


def main():
    spec = importlib.util.spec_from_file_location("experiment", ROOT / "scripts/48_experiment_ring_path_endpoint_evidence.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    router = module.load_script("24_reconstruct_major_road_routes")
    semantic, offsets = module.load_script("35_audit_endpoint_descriptor_semantics"), module.load_script("37_diagnose_endpoint_offsets")
    via = module.load_script("33_audit_via_way_and_endpoint_witnesses")
    audit = json.loads((OUT / "audit.json").read_text(encoding="utf-8"))
    assert audit["config"] == json.loads((ROOT / "configs/risk/ring_path_evidence_experiment.json").read_text(encoding="utf-8"))
    for path, digest in audit["input_sha256"].items():
        assert router.file_sha256(ROOT / path.replace("\\", "/")) == digest
    for name, digest in audit["output_sha256"].items():
        assert router.file_sha256(OUT / name) == digest
    assert router.file_sha256(ROOT / "data/processed/major_road_routes_v1/audit.json") == audit["baseline_audit_sha256"]
    triage = ROOT / "data/processed/missing_descriptor_triage_v1"
    raw = json.loads((triage / "raw_local_sources.json").read_text(encoding="utf-8"))
    rings = {r["component_id"]: r for r in raw["rings"]}
    layers = gpd.read_parquet(triage / "nearby_explicit_rings.parquet").set_index("component_id")
    witnesses = {(r["year"], r["count_point_id"], r["source_endpoint"], r["expected_label"]): r["witnesses"] for r in raw["endpoint_witnesses"]}
    trace_frame = pd.read_parquet(ROOT / "data/processed/experimental_turn_audit_v1/physical_raw_trace_audit.parquet")
    traces = {r.physical_edge_id: json.loads(r.segments_json) for r in trace_frame.itertuples()}
    routes = gpd.read_parquet(OUT / "unchanged_route_comparison.parquet")
    checks = pd.read_parquet(OUT / "actual_endpoint_evidence.parquet")
    overlaps = pd.read_parquet(OUT / "actual_ring_source_overlap.parquet")
    links = pd.read_csv(OUT / "team_link_review.csv", dtype={"count_point_id": str})
    boundary = shapely.union_all(gpd.read_parquet(ROOT / "data/processed/london_lad_dec2024_bfe.parquet").geometry.boundary.array)
    assert routes.route_id.is_unique and routes.crs.to_epsg() == 27700
    assert not checks.duplicated(["route_id", "source_endpoint", "expected_label"]).any()
    for year in audit["config"]["years"]:
        old = gpd.read_parquet(ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_routes_{year}.parquet").set_index("route_id")
        typed = pd.read_parquet(ROOT / f"data/processed/endpoint_descriptor_audit_v1/experimental_route_descriptor_evidence_{year}.parquet").set_index("route_id")
        intervals = pd.read_parquet(ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet")
        endpoints = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
        group = routes.loc[routes.year.eq(year)]
        for route in group.itertuples():
            previous = old.loc[route.route_id]
            assert route.geometry.equals_exact(previous.geometry, .000001)
            assert route.source_intervals_signature == previous.source_intervals_signature
            assert route.qualified_candidate == typed.loc[route.route_id, "geometry_and_static_checks_no_conflict"]
            parts = intervals.loc[intervals.route_id.eq(route.route_id)].sort_values("sequence")
            reached, length = via.reached_node_measures(parts, traces, .00001)
            assert abs(length - route.length_m) < .001
            endpoint_rows = checks.loc[checks.route_id.eq(route.route_id)]
            assert len(endpoint_rows) == 4
            for endpoint in endpoint_rows.itertuples():
                key = year, route.count_point_id, endpoint.source_endpoint, endpoint.expected_label
                official = endpoints.loc[endpoints.count_point_id.eq(route.count_point_id) & endpoints.source_endpoint.eq(endpoint.source_endpoint)].geometry.iloc[0]
                window = semantic.path_endpoint_window(route.geometry, endpoint.source_endpoint, 30.)
                original = ((official.distance(boundary) <= 30. and window.intersects(boundary)) if endpoint.descriptor_kind == "local_authority_boundary" else
                            bool(offsets.node_evidence_within(witnesses[key], reached, length, endpoint.source_endpoint, 30.)))
                assert original == endpoint.strict_evidence
                found_ids = []
                details = overlaps.loc[overlaps.route_id.eq(route.route_id) & overlaps.source_endpoint.eq(endpoint.source_endpoint) & overlaps.expected_label.eq(endpoint.expected_label)]
                for detail in details.itertuples():
                    ring = rings[detail.component_id]
                    # Independently clip each raw source segment into the route endpoint window.
                    start, stop = (0., min(30., length)) if endpoint.source_endpoint == "source_first" else (max(0., length - 30.), length)
                    offset, value = 0., 0.
                    for part in parts.itertuples():
                        for segment in traces[part.physical_edge_id]:
                            if len(segment["way_ids"]) != 1 or segment["way_ids"][0] not in ring["way_ids"]:
                                continue
                            low, high = max(min(part.from_m, part.to_m), segment["lo"]), min(max(part.from_m, part.to_m), segment["hi"])
                            if high <= low:
                                continue
                            a, b = sorted([offset + abs(low - part.from_m), offset + abs(high - part.from_m)])
                            value += max(0., min(b, stop) - max(a, start))
                        offset += abs(part.to_m - part.from_m)
                    assert abs(value - detail.actual_window_ring_source_overlap_m) < .000001
                    distance = official.distance(layers.loc[detail.component_id, "geometry"])
                    assert abs(distance - detail.official_to_ring_m) < .000001
                    assert detail.ring_structure_support == (distance <= 30. and value > audit["config"]["minimum_source_overlap_m"] and ring["closed_raw_cycle"])
                    if detail.ring_structure_support:
                        found_ids.append(detail.component_id)
                assert json.loads(endpoint.ring_component_ids_json) == found_ids
                assert endpoint.experimental_evidence == bool(original or found_ids)
            for field, expected in [("strict_evidence", route.strict_pair_evidence), ("experimental_evidence", route.experimental_pair_evidence)]:
                flags = {(r.source_endpoint, r.expected_label): getattr(r, field) for r in endpoint_rows.itertuples()}
                assert module.pair_flags(flags) == expected
            assert route.strict_pair_evidence == typed.loc[route.route_id, "both_descriptor_evidence_found"]
            assert not route.endpoint_semantics_finalized and not route.baseline_candidate_promoted
        for cp, candidates in group.groupby("count_point_id"):
            row = links.loc[links.year.eq(year) & links.count_point_id.eq(cp)].iloc[0]
            assert module.link_status(candidates) == row.diagnosis
            assert row.qualified_experimental_pair_count == int((candidates.qualified_candidate & candidates.experimental_pair_evidence).sum())
    proof = {"original_route_geometries_and_signatures_verified": len(routes), "endpoint_checks_replayed": len(checks),
             "ring_source_overlap_checks_replayed": len(overlaps), "single_candidate_pairs_replayed": len(routes),
             "annual_link_reviews_verified": len(links), "baseline_unchanged": True, "actual_candidates_modified": 0, "baseline_promotions": 0}
    (ROOT / "reports/ring-path-evidence-verification.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(json.dumps(proof), flush=True)


if __name__ == "__main__":
    main()
