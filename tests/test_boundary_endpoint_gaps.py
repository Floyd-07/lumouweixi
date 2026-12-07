import importlib.util
from pathlib import Path

from shapely.geometry import GeometryCollection, LineString, Point


def load():
    spec = importlib.util.spec_from_file_location("boundary_gap", Path(__file__).resolve().parents[1] / "scripts/44_audit_boundary_endpoint_gaps.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_same_edge_continuation_follows_actual_source_order():
    m = load()
    road = LineString([(0, 0), (100, 0)])
    boundary = LineString([(60, -10), (60, 10)])
    signature = lambda p: ["left"] if p.x < 60 else ["right"]
    result = m.same_edge_continuation(road, 0., 50., "source_last", boundary, signature)
    assert result["crossings"][0]["along_edge_gap_m"] == 10.
    assert not m.same_edge_continuation(road, 100., 50., "source_last", boundary, signature)["crossings"]
    result = m.same_edge_continuation(road, 50., 0., "source_first", boundary, signature)
    assert result["crossings"][0]["along_edge_gap_m"] == 10.


def test_touch_and_overlap_cannot_establish_district_transition():
    m = load()
    road = LineString([(0, 0), (100, 0)])
    signature = lambda _p: ["same_district"]
    assert not m.same_edge_continuation(road, 0., 10., "source_last", LineString([(60, -10), (60, 10)]), signature)["crossings"]
    assert not m.same_edge_continuation(road, 0., 10., "source_last", LineString([(30, 0), (80, 0)]), signature)["crossings"]
    assert m.boundary_has_overlap(GeometryCollection([Point(20, 0), LineString([(30, 0), (80, 0)])]))


def test_endpoint_proximity_retains_official_distance_condition():
    m = load()
    assert m.nearby_boundary(9.86, 8.16, 10.)
    assert not m.nearby_boundary(9.86, 8.16, 5.)
    assert not m.nearby_boundary(31., .01, 10.)
