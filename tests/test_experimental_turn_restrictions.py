import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
from shapely.geometry import LineString


def module():
    path = Path(__file__).resolve().parents[1] / "scripts/31_audit_experimental_turn_restrictions.py"
    spec = importlib.util.spec_from_file_location("turn_restriction_audit", path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def relation(value="no_left_turn", from_id=10, to_id=20, via=2, tags=None):
    return {"relation_id": 99, "tags": {"type": "restriction", "restriction": value, **(tags or {})},
            "members": [{"type": "w", "role": "from", "ref": from_id},
                        {"type": "n", "role": "via", "ref": via},
                        {"type": "w", "role": "to", "ref": to_id}]}


def segments(out_way=20, out_node=3):
    return [{"a": 1, "b": 2, "way_id": 10}, {"a": 2, "b": out_node, "way_id": out_way}]


def test_no_and_only_apply_to_actual_via_node_and_exit():
    m = module()
    assert m.evaluate_relation(relation(), segments())["status"] == "violates_supported_static_restriction"
    assert m.evaluate_relation(relation(), segments(30))["status"] == "supported_relation_no_violation"
    assert m.evaluate_relation(relation("only_right_turn"), segments(30))["status"] == "violates_supported_static_restriction"
    assert m.evaluate_relation(relation("only_right_turn"), segments())["status"] == "supported_relation_no_violation"
    assert m.evaluate_relation(relation(via=50), segments())["status"] == "not_encountered"
    reversed_segments = [{"a": 3, "b": 2, "way_id": 20}, {"a": 2, "b": 1, "way_id": 10}]
    assert m.evaluate_relation(relation(), reversed_segments)["status"] == "not_encountered"


def test_same_way_u_turn_distinguishes_return_from_straight_continuation():
    m = module()
    no_u = relation("no_u_turn", to_id=10)
    assert m.evaluate_relation(no_u, segments(10, 3))["status"] == "supported_relation_no_violation"
    assert m.evaluate_relation(no_u, segments(10, 1))["status"] == "violates_supported_static_restriction"
    only_u = relation("only_u_turn", to_id=10)
    assert m.evaluate_relation(only_u, segments(10, 1))["status"] == "supported_relation_no_violation"
    assert m.evaluate_relation(only_u, segments(10, 3))["status"] == "violates_supported_static_restriction"
    straight = relation("no_straight_on", to_id=10)
    assert m.evaluate_relation(straight, segments(10, 1))["status"] == "supported_relation_no_violation"
    # U-turns onto a distinct OSM way may return on a separate carriageway.
    assert m.evaluate_relation(relation("no_u_turn"), segments(20, 3))["status"] == "violates_supported_static_restriction"
    assert m.evaluate_relation(relation("only_u_turn"), segments(20, 3))["status"] == "supported_relation_no_violation"
    assert m.evaluate_relation(relation("no_left_turn", to_id=10), segments(10, 3))["status"] == "unresolved"


def test_complex_restrictions_and_unknown_exceptions_never_silently_pass():
    m = module()
    for tags in [{"restriction:conditional": "no_left_turn @ (Mo-Fr 08:00-09:00)"},
                 {"restriction:hgv": "no_left_turn"}, {"except": "delivery"}, {"except": "taxi"},
                 {"type": "restriction:motorcar"}]:
        assert m.evaluate_relation(relation(tags=tags), segments())["status"] == "unresolved"
    via_way = relation()
    via_way["members"][1]["type"] = "w"
    assert m.evaluate_relation(via_way, segments())["status"] == "unresolved"
    assert m.evaluate_relation(relation(tags={"except": "bicycle"}), segments())["status"] == "violates_supported_static_restriction"
    assert m.evaluate_relation(relation(tags={"except": "motor_vehicle"}), segments())["status"] == "exempt_for_profile"
    result = m.check_order(segments(), [], ["raw_trace_geometry_or_length_disagrees"])
    assert result["status"] == "unresolved"
    assert not result["full_turn_legality_verified"]


def test_raw_trace_preserves_internal_way_change_and_clips_partial_intervals():
    m = module()
    xy = {1: (0, 0), 2: (10, 0), 3: (10, 10)}
    ways = {10: {"node_refs": [1, 2]}, 20: {"node_refs": [2, 3]}}
    edge = SimpleNamespace(u=1, v=3, geometry=LineString([xy[key] for key in [1, 2, 3]]))
    trace = m.physical_trace(edge, [10, 20], ways, xy, .1)
    assert trace["resolved"]
    frame = pd.DataFrame({"sequence": [0], "physical_edge_id": ["e"], "from_m": [5.], "to_m": [15.]})
    chain, reasons = m.trace_intervals(frame, {"e": trace}, .00001)
    assert not reasons and chain == segments()
    assert m.check_order(chain, [relation()], reasons)["status"] == "supported_static_restriction_conflict"
    # Route stops at via node: no departure, so the restricted turn wasn't traversed.
    frame.loc[0, "to_m"] = 10.
    chain, reasons = m.trace_intervals(frame, {"e": trace}, .00001)
    assert m.check_order(chain, [relation()], reasons)["status"] == "no_conflict_in_supported_static_checks"
    frame.loc[0, ["from_m", "to_m"]] = [15., 5.]
    chain, reasons = m.trace_intervals(frame, {"e": trace}, .00001)
    assert chain == [{"a": 3, "b": 2, "way_id": 20}, {"a": 2, "b": 1, "way_id": 10}]


def test_raw_trace_missing_locations_loops_or_geometry_mismatch_remain_unknown():
    m = module()
    ways = {10: {"node_refs": [1, 2]}}
    edge = SimpleNamespace(u=1, v=2, geometry=LineString([(0, 0), (100, 0)]))
    assert not m.physical_trace(edge, [10], ways, {1: (0, 0)}, .1)["resolved"]
    assert not m.physical_trace(edge, [10], ways, {1: (0, 0), 2: (50, 0)}, .1)["resolved"]
    assert not m.physical_trace(SimpleNamespace(u=1, v=1), [10], ways, {}, .1)["resolved"]


def test_target_relation_extraction_includes_mode_specific_type_and_to_way(tmp_path):
    m = module()
    path = tmp_path / "限制.osm"
    path.write_text('''<osm version="0.6"><node id="1" lat="51" lon="0"/>
      <node id="2" lat="51" lon="0.1"/><way id="20"><nd ref="1"/><nd ref="2"/></way>
      <relation id="99"><member type="way" ref="10" role="from"/>
      <member type="node" ref="1" role="via"/><member type="way" ref="20" role="to"/>
      <tag k="type" v="restriction:motorcar"/><tag k="restriction" v="no_left_turn"/></relation></osm>''', encoding="utf-8")
    collector = m.OriginalWaysAndRestrictions({20})
    collector.apply_buffer(path.read_bytes(), "osm", locations=False)
    assert len(collector.relations) == 1
    locations = m.OriginalNodeLocations({2})
    locations.apply_buffer(path.read_bytes(), "osm", locations=False)
    assert set(locations.coordinates) == {2}


def test_link_summary_requires_geometry_pass_and_preserves_unresolved_status():
    path = Path(__file__).resolve().parents[1] / "scripts/32_review_experimental_turn_findings.py"
    spec = importlib.util.spec_from_file_location("turn_review", path)
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    frame = pd.DataFrame({"count_point_id": ["a", "a", "b", "c"], "year": [2025] * 4,
                          "candidate_passes_geometric_checks": [False, True, True, True],
                          "combined_edge_and_static_turn_status": ["no_conflict_in_supported_static_checks", "unresolved",
                              "no_conflict_in_supported_static_checks", "edge_direction_incompatible_or_unknown"]})
    result = review.summarize_links(frame).set_index("count_point_id")
    assert result.loc["a", "status"] == "unresolved_turn_relations"
    assert result.loc["a", "supported_static_no_conflict_candidate_count"] == 0
    assert result.loc["b", "status"] == "supported_static_checks_no_conflict_found"
    assert result.loc["c", "status"] == "no_direction_and_supported_turn_compatible_candidate"
    assert not result.full_turn_legality_verified.any()
