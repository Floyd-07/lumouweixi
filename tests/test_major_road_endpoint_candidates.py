import importlib.util
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString, Point


def load_module():
    path = Path(__file__).resolve().parents[1] / "scripts/23_audit_link_endpoint_candidates.py"
    spec = importlib.util.spec_from_file_location("endpoint_candidates", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_road_reference_constraints_and_disconnected_ties_are_preserved():
    module = load_module()
    roads = gpd.GeoDataFrame({"physical_edge_id": ["wrong_ref", "ground", "bridge"],
                             "ref": ["A10", "A1", "A1"], "u": [10, 20, 30], "v": [11, 21, 31],
                             "bridge": [None, None, "yes"]},
                            geometry=[LineString([(-10, 0), (10, 0)]),
                                      LineString([(-10, 1), (10, 1)]),
                                      LineString([(-10, -1), (10, -1)])], crs=27700)
    endpoints = gpd.GeoDataFrame({"year": [2025, 2025], "count_point_id": ["1", "1"],
                                 "source_endpoint": ["source_first", "source_last"], "road_name": ["A1", "A1"]},
                                geometry=[Point(0, 0), Point(200, 200)], crs=27700)
    config = {"search_distance_m": 75, "candidate_accept_distance_m": 30, "nearest_tie_tolerance_m": 0.01}
    assignments, candidates = module.endpoint_candidates(endpoints, roads, config)
    assert assignments.has_candidates_for_path_search.tolist() == [True, False]
    assert assignments.nearest_ambiguous.tolist() == [True, False]
    assert assignments.nearest_edge_proposal.isna().all()
    assert not assignments.topology_connection_validated.any()
    assert candidates.loc[candidates.road_reference_agrees, "physical_edge_id"].tolist() == ["bridge", "ground"]
    assert not candidates.osm_layer_tag_available.any()
    shuffled, shuffled_candidates = module.endpoint_candidates(endpoints, roads.iloc[::-1], config)
    assert shuffled.nearest_edge_proposal.tolist() == assignments.nearest_edge_proposal.tolist()
    assert shuffled_candidates.physical_edge_id.tolist() == candidates.physical_edge_id.tolist()
