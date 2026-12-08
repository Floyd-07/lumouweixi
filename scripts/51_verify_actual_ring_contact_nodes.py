"""读回源节点里程，独立重放接入节点到达，不将平面接近当作拓扑连接。"""

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/ring_contact_node_experiment_v1"


def main():
    spec = importlib.util.spec_from_file_location("contacts", ROOT / "scripts/50_experiment_actual_ring_contact_nodes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    router = module.load_script("24_reconstruct_major_road_routes")
    pair = module.load_script("48_experiment_ring_path_endpoint_evidence").pair_flags
    refs = module.load_script("18_audit_aadf_road_corridors").road_refs
    audit = json.loads((OUT / "audit.json").read_text(encoding="utf-8"))
    assert audit["config"] == json.loads((ROOT / "configs/risk/ring_contact_node_experiment.json").read_text(encoding="utf-8"))
    for path, digest in audit["input_sha256"].items():
        assert router.file_sha256(ROOT / path.replace("\\", "/")) == digest
    for name, digest in audit["output_sha256"].items():
        assert router.file_sha256(OUT / name) == digest
    assert router.file_sha256(ROOT / "data/processed/major_road_routes_v1/audit.json") == audit["baseline_audit_sha256"]
    raw = json.loads((ROOT / "data/processed/missing_descriptor_triage_v1/raw_local_sources.json").read_text(encoding="utf-8"))
    nodes = {row["node_id"]: row for row in raw["nodes"]}
    ways = {row["way_id"]: row for row in raw["ways"]}
    rings = {row["component_id"]: row for row in raw["rings"]}
    clues = {(row["year"], row["count_point_id"], row["source_endpoint"], row["expected_label"], row["component_id"]): row for row in raw["ring_reference_clues"]}
    trace_frame = pd.read_parquet(ROOT / "data/processed/experimental_turn_audit_v1/physical_raw_trace_audit.parquet")
    assert trace_frame.resolved.all()
    traces = {row.physical_edge_id: json.loads(row.segments_json) for row in trace_frame.itertuples()}
    routes = gpd.read_parquet(OUT / "unchanged_route_comparison.parquet")
    endpoints = pd.read_parquet(OUT / "actual_contact_endpoint_evidence.parquet")
    details = json.loads((OUT / "raw_contact_findings.json").read_text(encoding="utf-8"))
    links = pd.read_csv(OUT / "team_link_review.csv", dtype={"count_point_id": str})
    previous_folder = ROOT / "data/processed/ring_path_evidence_experiment_v1"
    previous = gpd.read_parquet(previous_folder / "unchanged_route_comparison.parquet").set_index("route_id")
    previous_endpoints = pd.read_parquet(previous_folder / "actual_endpoint_evidence.parquet").set_index(["route_id", "source_endpoint", "expected_label"])
    previous_overlaps = pd.read_parquet(previous_folder / "actual_ring_source_overlap.parquet").set_index(["route_id", "source_endpoint", "expected_label", "component_id"])
    assert routes.route_id.is_unique and set(routes.route_id) == set(previous.index)
    assert not endpoints.duplicated(["route_id", "source_endpoint", "expected_label"]).any()
    assert len(details) == len(previous_overlaps)
    details_by_endpoint = {}
    for detail in details:
        key = detail["route_id"], detail["source_endpoint"], detail["expected_label"]
        details_by_endpoint.setdefault(key, []).append(detail)
    contact_witness_count = 0
    for year in audit["config"]["years"]:
        intervals = pd.read_parquet(ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet")
        official_endpoints = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
        for route in routes.loc[routes.year.eq(year)].itertuples():
            old = previous.loc[route.route_id]
            assert route.geometry.equals_exact(old.geometry, .000001) and route.source_intervals_signature == old.source_intervals_signature
            assert route.qualified_candidate == old.qualified_candidate
            assert route.previous_structure_pair_evidence == old.experimental_pair_evidence
            parts = intervals.loc[intervals.route_id.eq(route.route_id)].sort_values("sequence")
            # Recompute actual node positions directly from raw source segment measures.
            reached, offset = {}, 0.
            for part in parts.itertuples():
                lo, hi = sorted([part.from_m, part.to_m])
                for segment in traces[part.physical_edge_id]:
                    for node_id, measure in [(segment["a"], segment["lo"]), (segment["b"], segment["hi"])]:
                        if lo - .00001 <= measure <= hi + .00001:
                            reached.setdefault(node_id, []).append(offset + abs(measure - part.from_m))
                offset += hi - lo
            assert abs(offset - route.length_m) < .001
            saved_rows = endpoints.loc[endpoints.route_id.eq(route.route_id)]
            assert len(saved_rows) == 4
            for endpoint in saved_rows.itertuples():
                key = route.route_id, endpoint.source_endpoint, endpoint.expected_label
                saved_old = previous_endpoints.loc[key]
                assert endpoint.previous_structure_evidence == saved_old.experimental_evidence
                official = official_endpoints.loc[official_endpoints.count_point_id.eq(route.count_point_id) & official_endpoints.source_endpoint.eq(endpoint.source_endpoint)].geometry.iloc[0]
                found_components, found_nodes = [], set()
                for detail in details_by_endpoint.get(key, []):
                    ring = rings[detail["component_id"]]
                    clue = clues[(year, route.count_point_id, endpoint.source_endpoint, endpoint.expected_label, detail["component_id"])]
                    candidates = {node_id for reference in clue["target_references"] for node_id in ring["road_contacts"].get(reference, [])}
                    ring_nodes = {node_id for wid in ring["way_ids"] for node_id in ways[wid]["node_refs"]}
                    witnesses = []
                    for node_id in sorted(candidates):
                        assert node_id in ring_nodes
                        assert any(node_id in way["node_refs"] and set(clue["target_references"]) & refs(way["tags"].get("ref")) for way in ways.values())
                        node = nodes[node_id]
                        distance = official.distance(Point(node["x"], node["y"]))
                        gaps = [p if endpoint.source_endpoint == "source_first" else offset - p for p in reached.get(node_id, [])]
                        valid = [gap for gap in gaps if -.00001 <= gap <= 30.00001]
                        if distance <= 30. and valid:
                            witnesses.append({"osm_node_id": node_id, "official_endpoint_to_node_m": distance, "along_path_from_endpoint_m": max(0., min(valid))})
                    assert witnesses == detail["contact_witnesses"]
                    old_overlap = previous_overlaps.loc[(*key, detail["component_id"])]
                    assert detail["actual_ring_traversal_overlap_m"] == old_overlap.actual_window_ring_source_overlap_m
                    assert detail["positive_ring_traversal_supported"] == old_overlap.ring_structure_support
                    supported = ring["closed_raw_cycle"] and detail["official_to_ring_m"] <= 30. and bool(witnesses)
                    assert supported == detail["contact_node_evidence_supported"]
                    if supported:
                        found_components.append(detail["component_id"])
                        found_nodes.update(w["osm_node_id"] for w in witnesses)
                    contact_witness_count += len(witnesses)
                assert found_components == json.loads(endpoint.ring_contact_component_ids_json)
                assert sorted(found_nodes) == json.loads(endpoint.reached_contact_node_ids_json)
                assert endpoint.contact_augmented_evidence == bool(endpoint.previous_structure_evidence or found_components)
            assert pair({(r.source_endpoint, r.expected_label): r.contact_augmented_evidence for r in saved_rows.itertuples()}) == route.contact_augmented_pair_evidence
            assert route.contact_added_endpoint == bool((saved_rows.contact_augmented_evidence & ~saved_rows.previous_structure_evidence).any())
            assert not route.baseline_candidate_promoted and not route.endpoint_semantics_finalized
        for cp, group in routes.loc[routes.year.eq(year)].groupby("count_point_id"):
            summary = links.loc[links.year.eq(year) & links.count_point_id.eq(cp)].iloc[0]
            assert module.classify_link(group) == summary.diagnosis
            assert int((group.qualified_candidate & group.contact_augmented_pair_evidence).sum()) == summary.contact_augmented_qualified_pair_count
    proof = {"unchanged_candidates_verified": len(routes), "endpoint_checks_replayed": len(endpoints), "ring_contact_checks_replayed": len(details),
             "exact_raw_node_witness_records_replayed": contact_witness_count, "annual_link_reviews_verified": len(links),
             "baseline_unchanged": True, "actual_candidates_modified": 0, "baseline_promotions": 0}
    (ROOT / "reports/ring-contact-node-verification.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(json.dumps(proof), flush=True)


if __name__ == "__main__":
    main()
