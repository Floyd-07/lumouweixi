import importlib.util
from pathlib import Path

import pandas as pd


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture():
    relation = {"relation_id": 100, "tags": {"type": "restriction", "restriction": "no_u_turn"},
                "members": [{"type": "w", "role": "from", "ref": 10}, {"type": "w", "role": "via", "ref": 20},
                            {"type": "w", "role": "to", "ref": 30}]}
    ways = {10: {"node_refs": [1, 2]}, 20: {"node_refs": [2, 3, 4]}, 30: {"node_refs": [4, 5]}}
    chain = [{"a": 1, "b": 2, "way_id": 10}, {"a": 2, "b": 3, "way_id": 20},
             {"a": 3, "b": 4, "way_id": 20}, {"a": 4, "b": 5, "way_id": 30}]
    return relation, ways, chain


def test_via_way_requires_actual_entry_order_and_complete_forbidden_exit():
    m, base = load("33_audit_via_way_and_endpoint_witnesses"), load("31_audit_experimental_turn_restrictions")
    relation, ways, chain = fixture()
    check = lambda r, s, w=ways: m.via_way_evidence(r, s, w, base.evaluate_relation)
    assert check(relation, chain)["status"] == "violates_supported_static_restriction"
    assert check(relation, chain[:1])["status"] == "not_encountered"
    different_exit = chain[:3] + [{"a": 4, "b": 9, "way_id": 40}]
    assert check(relation, different_exit)["status"] == "supported_relation_no_violation"
    assert check(relation, chain[:2])["status"] == "unresolved"
    assert check(relation, chain[:3])["status"] == "unresolved"
    bypass = [chain[0], {"a": 2, "b": 8, "way_id": 40}]
    assert check(relation, bypass)["reason"] == "restricted_via_way_sequence_not_entered"
    reverse = [{"a": s["b"], "b": s["a"], "way_id": s["way_id"]} for s in reversed(chain)]
    assert check(relation, reverse)["status"] == "not_encountered"
    altered = chain[:1] + [{"a": 2, "b": 9, "way_id": 20}, {"a": 9, "b": 4, "way_id": 20}, chain[-1]]
    assert check(relation, altered)["reason"] == "unexpected_traversal_inside_via_way"
    assert check(relation, chain, {10: ways[10], 20: ways[20]})["status"] == "unresolved"


def test_multiple_via_ways_and_unsupported_complex_semantics():
    m, base = load("33_audit_via_way_and_endpoint_witnesses"), load("31_audit_experimental_turn_restrictions")
    relation, ways, chain = fixture()
    relation["members"].insert(2, {"type": "w", "role": "via", "ref": 25})
    ways[25] = {"node_refs": [4, 6]}
    ways[30] = {"node_refs": [6, 5]}
    chain = chain[:3] + [{"a": 4, "b": 6, "way_id": 25}, {"a": 6, "b": 5, "way_id": 30}]
    assert m.via_way_evidence(relation, chain, ways, base.evaluate_relation)["status"] == "violates_supported_static_restriction"
    relation["tags"]["restriction"] = "only_straight_on"
    assert m.via_way_evidence(relation, chain, ways, base.evaluate_relation)["status"] == "unresolved"
    relation["tags"]["restriction"] = "no_u_turn"
    relation["tags"]["restriction:conditional"] = "no_u_turn @ (Mo-Fr 08:00-09:00)"
    assert m.via_way_evidence(relation, chain, ways, base.evaluate_relation)["status"] == "unresolved"
    del relation["tags"]["restriction:conditional"]
    ways[25] = {"node_refs": [4, 3, 6]}  # Two shared nodes create ambiguous member joins.
    assert m.via_way_evidence(relation, chain, ways, base.evaluate_relation)["reason"] == "ambiguous_or_disconnected_member_join"


def test_actual_node_witness_must_be_in_clipped_interval_and_endpoint_window():
    m = load("33_audit_via_way_and_endpoint_witnesses")
    traces = {"e": [{"a": 1, "b": 2, "lo": 0., "hi": 10.}, {"a": 2, "b": 3, "lo": 10., "hi": 100.}]}
    intervals = pd.DataFrame({"sequence": [0], "physical_edge_id": ["e"], "from_m": [5.], "to_m": [95.]})
    witnesses = pd.DataFrame([
        ["source_first", "named_start", 1, 1.],  # Close but clipped out.
        ["source_first", "named_start", 2, 1.],
        ["source_last", "named_end", 2, 1.],  # Actually on path but far from this endpoint.
        ["source_last", "named_end", 3, 1.],  # Clipped out.
        ["source_last", "named_end", 300, 1.],  # Another node ID at the same location is not evidence.
    ], columns=["source_endpoint", "expected_label", "osm_node_id", "distance_m"])
    result = m.endpoint_path_evidence(intervals, traces, witnesses, 30., .00001)
    assert not result["endpoint_pair_has_actual_path_witnesses"]
    assert [row["osm_node_id"] for row in result["witnesses"]] == [2]
    intervals.loc[0, "to_m"] = 100.
    result = m.endpoint_path_evidence(intervals, traces, witnesses, 30., .00001)
    assert result["source_order_has_actual_path_witnesses"]
    assert not result["endpoint_order_finalized"]
    intervals.loc[0, ["from_m", "to_m"]] = [100., 5.]
    flipped = witnesses.copy()
    flipped["source_endpoint"] = flipped.source_endpoint.map({"source_first": "source_last", "source_last": "source_first"})
    result = m.endpoint_path_evidence(intervals, traces, flipped, 30., .00001)
    assert result["swapped_order_has_actual_path_witnesses"]


def test_fast_member_reader_retains_only_requested_ways(tmp_path):
    m = load("33_audit_via_way_and_endpoint_witnesses")
    import osmium
    source = tmp_path / "source.osm"
    destination = tmp_path / "source.pbf"
    source.write_text('<osm version="0.6"><node id="1" lat="51" lon="0"/><node id="2" lat="51" lon="1"/>'
                      '<way id="10"><nd ref="1"/><nd ref="2"/><tag k="ref" v="A1"/></way>'
                      '<way id="20"><nd ref="2"/><nd ref="1"/></way></osm>', encoding="utf-8")
    with osmium.SimpleWriter(str(destination)) as writer:
        for entity in osmium.FileProcessor(str(source)):
            writer.add(entity)
    result = m.read_member_ways(destination.read_bytes(), {20})
    assert set(result) == {20}
    assert result[20]["node_refs"] == [2, 1]


def test_review_priority_keeps_technical_gaps_and_manual_review_open():
    m = load("34_review_refined_route_evidence")
    row = {"refined_static_no_conflict_candidates": 1, "refined_candidates_with_both_actual_junction_witnesses": 0}
    assert m.review_priority(row, "named_refs_not_discriminating") == "street_name_or_numeric_junction_evidence_needed"
    assert m.review_priority(row, "no_complete_reference_pair") == "official_endpoint_reference_pair_not_confirmed"
    assert m.review_priority(row, "source_order_has_witnesses") == "nearby_junction_witnesses_not_on_same_qualified_path"
    assert m.review_priority(row | {"refined_candidates_with_both_actual_junction_witnesses": 1}, "source_order_has_witnesses") == "both_path_junction_witnesses_found_still_manual_review"
    assert m.review_priority(row | {"refined_static_no_conflict_candidates": 0}, "source_order_has_witnesses") == "geometry_direction_or_turn_evidence_incomplete"
