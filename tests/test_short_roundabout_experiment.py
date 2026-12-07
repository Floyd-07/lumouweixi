import importlib.util
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import LineString, Point


def load(name):
    path = Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_experiment_requires_short_originally_unnumbered_roundabout():
    module = load("29_experiment_short_roundabout_connectors")
    row = {"all_source_ways_found": True, "all_original_ways_lack_ref": True,
           "all_missing_edges_are_roundabout_or_circular": True, "missing_reference_length_m": 30.}
    assert module.is_eligible(row, 50)
    for change in [{"missing_reference_length_m": 51.}, {"all_source_ways_found": False},
                   {"all_original_ways_lack_ref": False}, {"all_missing_edges_are_roundabout_or_circular": False}]:
        assert not module.is_eligible(row | change, 50)


def test_temporary_connector_preserves_baseline_graph_and_original_reference():
    module = load("29_experiment_short_roundabout_connectors")
    router = load("24_reconstruct_major_road_routes")
    roads = gpd.GeoDataFrame([
        {"physical_edge_id": "left", "u": 1, "v": 2, "ref": "A1", "geometry": LineString([(0, 0), (100, 0)])},
        {"physical_edge_id": "gap", "u": 2, "v": 3, "ref": None, "geometry": LineString([(100, 0), (120, 0)])},
        {"physical_edge_id": "right", "u": 3, "v": 4, "ref": "A1", "geometry": LineString([(120, 0), (220, 0)])},
    ], geometry="geometry", crs=27700)
    nodes = gpd.GeoDataFrame(geometry=[Point(x, 0) for x in [0, 100, 120, 220]], index=[1, 2, 3, 4], crs=27700)
    graphs, records = router.build_reference_graphs(roads, nodes)
    initial_count = graphs["A1"].number_of_edges()
    extended, extended_records = module.extend_reference_graph(router, graphs, records, roads, nodes, "A1", ["gap"], .1)
    assert extended["A1"].number_of_edges() == initial_count + 3
    assert graphs["A1"].number_of_edges() == initial_count
    assert "gap" not in records and "gap" in extended_records
    assert roads.loc[roads.physical_edge_id.eq("gap"), "ref"].isna().all()
    with pytest.raises(ValueError, match="existing source road reference"):
        module.extend_reference_graph(router, graphs, records, roads, nodes, "A1", ["left"], .1)
