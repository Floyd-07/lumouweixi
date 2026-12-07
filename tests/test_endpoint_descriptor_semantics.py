import importlib.util
from pathlib import Path

import pytest
from shapely.geometry import LineString, MultiLineString, Point


def module():
    path = Path(__file__).resolve().parents[1] / "scripts/35_audit_endpoint_descriptor_semantics.py"
    spec = importlib.util.spec_from_file_location("endpoint_semantics", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_descriptor_types_preserve_boundary_coordinates_and_motorway_context():
    m = module()
    assert m.descriptor("LA Boundary", "A4")["kind"] == "local_authority_boundary"
    coordinate = m.descriptor("lat: 51.5111 long: 0.0686", "A117")
    assert coordinate["kind"] == "explicit_coordinates" and coordinate["longitude"] == .0686
    assert m.descriptor("lat: 91 long: 1", "A1")["kind"] == "invalid_explicit_coordinates"
    assert m.descriptor("M4 J2", "A4")["motorway_ref"] == "M4"
    assert m.descriptor("2", "M1")["kind"] == "numeric_junction_with_motorway_context"
    assert m.descriptor("2", "A1")["kind"] == "numeric_junction_context_unresolved"
    assert m.descriptor("MAYLANDS WAY", "A12")["kind"] == "street_name"
    assert m.descriptor("Latimer Road", "A12")["kind"] == "street_name"
    assert m.descriptor("A118/A127", "A12")["road_refs"] == ["A118", "A127"]
    assert m.normalize_name(" Regent’s   Park Road ") == m.normalize_name("regent's park road")
    assert m.normalize_name("Maidstone Rd") != m.normalize_name("Maidstone Road")


def test_name_witness_requires_exact_original_name_and_same_target_road_node():
    m = module()
    ways = {1: {"way_id": 1, "node_refs": [10, 11], "tags": {"ref": "A12", "name": "Eastern Avenue"}},
            2: {"way_id": 2, "node_refs": [10, 12], "tags": {"name": "Maylands Way"}},
            3: {"way_id": 3, "node_refs": [20, 21], "tags": {"name": "Charlton Church Lane"}}}
    info = m.descriptor("MAYLANDS WAY", "A12")
    result = m.raw_node_witnesses(info, {"A12"}, {10, 20}, ways, {})
    assert [row["osm_node_id"] for row in result] == [10]
    assert not m.raw_node_witnesses(m.descriptor("Charlton Church Lane", "A12"), {"A12"}, {10, 20}, ways, {})
    assert not m.raw_node_witnesses(m.descriptor("Maylands Wy", "A12"), {"A12"}, {10}, ways, {})
    assert not m.raw_node_witnesses(info, {"A1"}, {10}, ways, {})
    assert not m.raw_node_witnesses(m.descriptor("Eastern Avenue", "A12"), {"A12"}, {10}, ways, {})
    ways[2]["tags"] = {"alt_name": "Other; Maylands Way"}
    assert m.raw_node_witnesses(info, {"A12"}, {10}, ways, {})


def test_motorway_junction_evidence_needs_matching_node_tag_and_motorway_incident():
    m = module()
    ways = {1: {"way_id": 1, "node_refs": [10, 11], "tags": {"ref": "M4"}}}
    info = m.descriptor("M4 J2", "A4")
    assert m.raw_node_witnesses(info, {"A4"}, {10}, ways, {10: {"highway": "motorway_junction", "ref": "2"}})
    assert not m.raw_node_witnesses(info, {"A4"}, {10}, ways, {10: {"highway": "motorway_junction", "ref": "3"}})
    assert not m.raw_node_witnesses(info, {"A4"}, {10}, {}, {10: {"highway": "motorway_junction", "ref": "2"}})


def test_boundary_must_intersect_actual_endpoint_window_not_path_middle():
    m = module()
    route = MultiLineString([[(0, 0), (50, 0)], [(50, 0), (100, 0)]])
    first = m.path_endpoint_window(route, "source_first", 30)
    last = m.path_endpoint_window(route, "source_last", 30)
    assert first.length == pytest.approx(30) and last.length == pytest.approx(30)
    assert not first.intersects(LineString([(50, -5), (50, 5)]))
    assert first.intersects(LineString([(10, -5), (10, 5)]))
    assert last.intersects(LineString([(90, -5), (90, 5)]))
    assert not first.intersects(LineString([(90, -5), (90, 5)]))
    assert first.distance(Point(40, 0)) == pytest.approx(10)
