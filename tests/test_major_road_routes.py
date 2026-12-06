import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import networkx as nx
import pytest
from shapely.geometry import LineString, Point


def load_module():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("major_road_routes", root / "scripts/24_reconstruct_major_road_routes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    config = json.loads((root / "configs/risk/major_road_routes.json").read_text(encoding="utf-8"))
    return module, config


def inputs(edges, coordinates):
    roads = gpd.GeoDataFrame(edges, geometry="geometry", crs=27700)
    nodes = gpd.GeoDataFrame({"geometry": [Point(*coordinates[key]) for key in coordinates]}, index=list(coordinates), crs=27700)
    return roads, nodes


def test_interior_snaps_clip_geometry_and_reversed_edge_is_oriented_to_nodes():
    module, config = load_module()
    roads, nodes = inputs([
        {"physical_edge_id": "left", "u": 1, "v": 2, "ref": "A1", "geometry": LineString([(100, 0), (0, 0)])},
        {"physical_edge_id": "right", "u": 2, "v": 3, "ref": "A1", "geometry": LineString([(100, 0), (200, 0)])},
    ], {1: (0, 0), 2: (100, 0), 3: (200, 0)})
    graphs, records = module.build_reference_graphs(roads, nodes)
    routes, searches = module.route_link(graphs, records, {"A1"}, Point(10, 2), Point(190, 3),
                                         ["left"], ["right"], Point(90, 0), 180, config)
    assert len(routes) == 1
    route = routes[0]
    assert route["length_m"] == pytest.approx(180)
    assert route["geometry"].length == pytest.approx(180)
    assert route["parts"][0]["from_m"] == pytest.approx(10)
    assert route["parts"][-1]["to_m"] == pytest.approx(90)
    assert route["first_endpoint_snap_m"] == pytest.approx(2)
    assert route["last_endpoint_snap_m"] == pytest.approx(3)
    assert route["candidate_passes_geometric_checks"]
    assert not route["routed_path_finalized"]
    assert searches[0]["search_exhausted"]
    # A count point near another road cannot certify this path.
    rejected, _ = module.route_link(graphs, records, {"A1"}, Point(10, 2), Point(190, 3),
                                    ["left"], ["right"], Point(90, 60), 180, config)
    assert not rejected[0]["candidate_passes_geometric_checks"]
    over_budget, _ = module.route_link(graphs, records, {"A1"}, Point(10, 0), Point(190, 0),
                                       ["left"], ["right"], Point(90, 0), 10, config)
    assert not over_budget


def test_geometric_crossing_without_shared_node_is_not_connected():
    module, config = load_module()
    roads, nodes = inputs([
        {"physical_edge_id": "east_west", "u": 1, "v": 2, "ref": "A1", "geometry": LineString([(-100, 0), (100, 0)])},
        {"physical_edge_id": "north_south", "u": 3, "v": 4, "ref": "A1", "geometry": LineString([(0, -100), (0, 100)])},
    ], {1: (-100, 0), 2: (100, 0), 3: (0, -100), 4: (0, 100)})
    graphs, records = module.build_reference_graphs(roads, nodes)
    routes, searches = module.route_link(graphs, records, {"A1"}, Point(-90, 0), Point(0, 90),
                                         ["east_west"], ["north_south"], Point(0, 0), 180, config)
    assert not routes
    assert searches[0]["reason"] == "no_same_reference_topological_path"


def test_parallel_edges_preserved_and_path_limit_does_not_prove_uniqueness():
    module, config = load_module()
    roads, nodes = inputs([
        {"physical_edge_id": "straight", "u": 1, "v": 2, "ref": "A1", "geometry": LineString([(0, 0), (100, 0)])},
        {"physical_edge_id": "parallel", "u": 1, "v": 2, "ref": "A1", "geometry": LineString([(0, 0), (50, 5), (100, 0)])},
    ], {1: (0, 0), 2: (100, 0)})
    graphs, records = module.build_reference_graphs(roads, nodes)
    args = (graphs, records, {"A1"}, Point(0, 0), Point(100, 0), ["straight", "parallel"],
            ["straight", "parallel"], Point(50, 2), 100)
    routes, _ = module.route_link(*args, config)
    assert len(routes) == 2
    assert all(route["candidate_passes_geometric_checks"] for route in routes)
    truncated, searches = module.route_link(*args, config | {"max_enumerated_paths_per_reference": 1})
    assert len(truncated) == 1
    assert not searches[0]["search_exhausted"]
    assert searches[0]["reason"] == "path_limit"
    reordered_graphs, reordered_records = module.build_reference_graphs(roads.iloc[::-1], nodes.iloc[::-1])
    reordered, _ = module.route_link(reordered_graphs, reordered_records, *args[2:], config)
    assert [route["source_intervals_signature"] for route in routes] == [route["source_intervals_signature"] for route in reordered]


def test_closed_loop_retained_and_a1_does_not_use_a10_connector():
    module, config = load_module()
    roads, nodes = inputs([
        {"physical_edge_id": "ring", "u": 1, "v": 1, "ref": "A1", "geometry": LineString([(0, 0), (100, 0), (100, 100), (0, 100), (0, 0)])},
        {"physical_edge_id": "wrong_ref", "u": 1, "v": 2, "ref": "A10", "geometry": LineString([(0, 0), (-100, 0)])},
    ], {1: (0, 0), 2: (-100, 0)})
    graphs, records = module.build_reference_graphs(roads, nodes)
    assert nx.cycle_basis(graphs["A1"])
    routes, _ = module.route_link(graphs, records, {"A1"}, Point(50, 0), Point(50, 100),
                                  ["ring"], ["ring"], Point(100, 50), 200, config)
    assert len(routes) == 2
    assert all(route["length_m"] == pytest.approx(200) for route in routes)
    assert all({part["physical_edge_id"] for part in route["parts"]} == {"ring"} for route in routes)
    assert sum(route["candidate_passes_geometric_checks"] for route in routes) == 1


def test_bad_endpoint_node_geometry_and_missing_link_length_rejected():
    module, config = load_module()
    roads, nodes = inputs([
        {"physical_edge_id": "e", "u": 1, "v": 2, "ref": "A1", "geometry": LineString([(0, 0), (100, 0)])},
    ], {1: (0, 0), 2: (100, 0)})
    graphs, records = module.build_reference_graphs(roads, nodes)
    routes, searches = module.route_link(graphs, records, {"A1"}, Point(0, 0), Point(100, 0),
                                         ["e"], ["e"], Point(50, 0), float("nan"), config)
    assert not routes and searches[0]["reason"] == "missing_reported_length"
    nodes.loc[2, "geometry"] = Point(200, 0)
    with pytest.raises(ValueError, match="disagree with u/v"):
        module.build_reference_graphs(roads, nodes)
