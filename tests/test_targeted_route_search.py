import importlib.util
from pathlib import Path
from types import SimpleNamespace

import geopandas as gpd
from pyproj import Transformer
from shapely.geometry import LineString, MultiLineString, Point


def load(name):
    path = Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_missing_endpoint_witness_stays_missing_even_when_path_search_exhausted():
    m = load("38_audit_targeted_route_search")
    assert m.choose_status(False, True, False) == "additional_qualified_endpoint_candidate_found_in_expanded_search"
    assert m.choose_status(True, True, True) == "qualified_endpoint_candidate_present_at_both_limits"
    assert m.choose_status(False, False, True) == "no_qualified_endpoint_candidate_in_exhausted_graph_search"
    assert m.choose_status(False, False, False) == "no_qualified_endpoint_candidate_found_search_still_limited"


def test_double_endpoint_evidence_requires_one_path_and_actual_boundary_crossing():
    m = load("38_audit_targeted_route_search")
    semantic, offsets = load("35_audit_endpoint_descriptor_semantics"), load("37_diagnose_endpoint_offsets")
    route = {"reference": "A1", "geometry": MultiLineString([[(0, 0), (100, 0)]])}
    rows = {}
    witnesses = {}
    for side in ["source_first", "source_last"]:
        for label in ["named_start", "named_end"]:
            rows[(side, label)] = SimpleNamespace(descriptor_kind="road_reference", nearest_descriptor_evidence_distance_m=5.)
    witnesses[("source_first", "named_start")] = [{"osm_node_id": 1, "official_endpoint_distance_m": 5.}]
    witnesses[("source_last", "named_end")] = [{"osm_node_id": 2, "official_endpoint_distance_m": 5.}]
    boundary = LineString([(90, -5), (90, 5)])
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    args = (witnesses, rows, boundary, projection, 30., semantic, offsets)
    found, _ = m.compare_endpoint_evidence(route, {1: [10.]}, 100., *args)
    assert not found
    found, w = m.compare_endpoint_evidence(route, {1: [10.], 2: [95.]}, 100., *args)
    assert found and len(w) == 2
    rows[("source_last", "named_end")] = SimpleNamespace(descriptor_kind="local_authority_boundary", nearest_descriptor_evidence_distance_m=5.)
    found, _ = m.compare_endpoint_evidence(route, {1: [10.]}, 100., *args)
    assert found
    # A nearby boundary in the path middle is not evidence at the route endpoint.
    found, _ = m.compare_endpoint_evidence(route, {1: [10.]}, 100., witnesses, rows,
        LineString([(50, -5), (50, 5)]), projection, 30., semantic, offsets)
    assert not found


def test_expanding_path_limit_retains_earlier_candidates_and_can_find_later_route():
    router = load("24_reconstruct_major_road_routes")
    rows = []
    for index, height in enumerate([0, 3, 6, 9]):
        rows.append({"physical_edge_id": f"edge_{index}", "u": 1, "v": 2, "ref": "A1",
                     "geometry": LineString([(0, 0), (50, height), (100, 0)])})
    roads = gpd.GeoDataFrame(rows, geometry="geometry", crs=27700)
    nodes = gpd.GeoDataFrame(geometry=[Point(0, 0), Point(100, 0)], index=[1, 2], crs=27700)
    graphs, records = router.build_reference_graphs(roads, nodes)
    ids = roads.physical_edge_id.tolist()
    config = {"endpoint_accept_distance_m": 30., "count_point_accept_distance_m": 1.,
              "maximum_search_length_ratio": 2., "maximum_search_extra_m": 100.,
              "length_review_absolute_tolerance_m": 50., "length_review_relative_tolerance": .2,
              "geometry_node_tolerance_m": .1, "max_enumerated_paths_per_reference": 1}
    args = (graphs, records, {"A1"}, Point(0, 0), Point(100, 0), ids, ids, Point(50, 9), 100.)
    small, small_search = router.route_link(*args, config)
    large, large_search = router.route_link(*args, config | {"max_enumerated_paths_per_reference": 10})
    assert not any(row["candidate_passes_geometric_checks"] for row in small)
    assert any(row["candidate_passes_geometric_checks"] for row in large)
    assert {row["source_intervals_signature"] for row in small} <= {row["source_intervals_signature"] for row in large}
    assert not small_search[0]["search_exhausted"] and large_search[0]["search_exhausted"]
