import importlib.util
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import LineString, Point


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_interval_agreement_counts_each_route_once_and_preserves_partial_edges():
    module = load("26_diagnose_major_road_routes")
    frame = pd.DataFrame([
        ["a", "e", 0., 80.], ["a", "e", 40., 20.],  # Revisited interval is one vote.
        ["b", "e", 100., 20.], ["b", "other", 0., 10.],
    ], columns=["route_id", "physical_edge_id", "from_m", "to_m"])
    result = module.coverage_intervals(frame, ["a", "b"])
    assert sum(row["length_m"] for row in result) == pytest.approx(110)
    core = [row for row in result if row["in_all_enumerated_passing_candidates"]]
    assert len(core) == 1 and core[0]["from_m"] == 20 and core[0]["to_m"] == 80
    absent_third = module.coverage_intervals(frame, ["a", "b", "c"])
    assert not any(row["in_all_enumerated_passing_candidates"] for row in absent_third)
    assert module.coverage_intervals(frame.sample(frac=1, random_state=1), ["b", "a"]) == result
    with pytest.raises(ValueError, match="candidate set"):
        module.coverage_intervals(frame, ["a"])


def test_directions_require_consistent_traversal_and_self_loop_is_unknown():
    module = load("26_diagnose_major_road_routes")
    directed = pd.DataFrame({"physical_edge_id": ["a", "b", "ring"], "u": [1, 3, 5], "v": [2, 2, 5]})
    physical = pd.DataFrame({"physical_edge_id": ["a", "b", "ring"], "u": [1, 2, 5], "v": [2, 3, 5]})
    flags = module.direction_evidence(directed, physical)
    frame = pd.DataFrame({"physical_edge_id": ["a", "b"], "from_m": [0., 0.], "to_m": [10., 10.]})
    assert module.inspect_route_direction(frame, flags)["osm_edge_direction_status"] == "neither_order"
    frame.loc[1, ["from_m", "to_m"]] = [10., 0.]
    assert module.inspect_route_direction(frame, flags)["osm_edge_direction_status"] == "source_first_to_last_only"
    frame.loc[0, "physical_edge_id"] = "ring"
    assert module.inspect_route_direction(frame, flags)["osm_edge_direction_status"] == "self_loop_direction_unknown"


def test_missing_ref_search_uses_real_topology_and_rejects_other_numbered_roads():
    module = load("26_diagnose_major_road_routes")
    rows = [
        {"physical_edge_id": "left", "u": 1, "v": 2, "ref": "A1", "geometry": LineString([(0, 0), (100, 0)])},
        {"physical_edge_id": "gap", "u": 2, "v": 3, "ref": None, "geometry": LineString([(100, 0), (120, 0)])},
        {"physical_edge_id": "right", "u": 3, "v": 4, "ref": "A1", "geometry": LineString([(120, 0), (220, 0)])},
    ]
    physical = gpd.GeoDataFrame(rows, geometry="geometry", crs=27700)
    records = {row.physical_edge_id: {"u": row.u, "v": row.v, "geometry": row.geometry, "length": row.geometry.length}
               for row in physical.itertuples()}
    args = (records, {"A1"}, Point(10, 0), Point(210, 0), ["left"], ["right"], 300)
    result = module.connector_diagnosis(module.full_graph(physical), *args)
    assert result["connector_status"] == "path_using_missing_reference_edges"
    assert result["missing_reference_length_m"] == pytest.approx(20)
    assert result["diagnostic_length_m"] == pytest.approx(200)
    assert not result["diagnostic_path_promoted"]
    physical.loc[1, "ref"] = "A10"
    blocked = module.connector_diagnosis(module.full_graph(physical), *args)
    assert blocked["connector_status"] == "no_path_with_exact_or_missing_refs_within_budget"
    physical.loc[1, "ref"] = None
    budget = module.connector_diagnosis(module.full_graph(physical), *args[:-1], 100)
    assert budget["connector_status"] == "no_path_with_exact_or_missing_refs_within_budget"
    # Geometrically identical endpoint coordinates with different node IDs remain disconnected.
    physical.loc[1, ["u", "v"]] = [20, 30]
    disconnected = module.connector_diagnosis(module.full_graph(physical), *args)
    assert disconnected["connector_status"] == "no_path_with_exact_or_missing_refs_within_budget"


def test_directed_source_identity_keeps_reciprocal_edges_separate_from_physical_dedup():
    builder = load("09_build_road_units")
    frame = gpd.GeoDataFrame({"u": [1, 2], "v": [2, 1], "key": [0, 0], "osmid": [7, 7]},
                             geometry=[LineString([(0, 0), (10, 0)]), LineString([(10, 0), (0, 0)])], crs=27700)
    directed = builder.directed_road_sources(frame)
    physical = builder.physical_roads(frame)
    assert len(directed) == 2 and len(physical) == 1
    assert directed.physical_edge_id.nunique() == 1
    assert set(directed.physical_edge_id) == set(physical.physical_edge_id)
