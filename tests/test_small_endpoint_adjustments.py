import importlib.util
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import LineString


def load():
    spec = importlib.util.spec_from_file_location("adjustment", Path(__file__).resolve().parents[1] / "scripts/54_experiment_small_endpoint_adjustments.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_adjustment_extends_only_actual_terminal_interval_without_mutating_original():
    m = load()
    parts = pd.DataFrame([{"sequence": 0, "physical_edge_id": "edge", "from_m": 1., "to_m": 8.}])
    hypothesis = {"source_endpoint": "source_last", "physical_edge_id": "edge", "original_terminal_measure_m": 8.,
                  "hypothetical_terminal_measure_m": 10., "source_edge_length_m": 20.}
    adjusted, extension = m.adjust_terminal(parts, hypothesis, 3.)
    assert adjusted.to_m.iloc[0] == 10. and parts.to_m.iloc[0] == 8. and extension["length_m"] == 2.
    with pytest.raises(ValueError):
        m.adjust_terminal(parts, hypothesis | {"hypothetical_terminal_measure_m": 7.}, 3.)
    with pytest.raises(ValueError):
        m.adjust_terminal(parts, hypothesis | {"physical_edge_id": "different"}, 3.)


def test_unit_lengths_use_verified_source_measures_not_bounding_geometry():
    m = load()
    edge = LineString([(0, 0), (10, 0)])
    units = gpd.GeoDataFrame([{"unit_id": "a", "unit_type": "segment", "length_m": 5., "geometry": LineString([(5, 0), (0, 0)])},
                             {"unit_id": "b", "unit_type": "segment", "length_m": 5., "geometry": LineString([(10, 0), (5, 0)])}], crs=27700).set_index("unit_id")
    allocations = pd.DataFrame([{"unit_id": key, "source_path_id": "path", "allocated_length_m": 5., "absorbed_into_intersection": False} for key in ["a", "b"]])
    intervals = m.single_edge_unit_intervals(edge, units, allocations)
    assert sum(m.interval_overlap(4., 6., r["source_from_m"], r["source_to_m"]) for r in intervals) == 2.
    units.loc["b", "geometry"] = LineString([(10, 1), (5, 1)])
    with pytest.raises(ValueError):
        m.single_edge_unit_intervals(edge, units, allocations)


def test_boundary_numerical_contact_is_reported_and_never_replaces_metre_gap():
    m = load()
    boundary = LineString([(0, -1), (0, 1)])
    tiny = m.boundary_evidence(5., LineString([(1., 0), (.0000000001, 0)]), boundary, .000001)
    assert tiny["numerical_contact_only"] and tiny["evidence"] and not tiny["exact_intersects"]
    assert not m.boundary_evidence(5., LineString([(1., 0), (.01, 0)]), boundary, .000001)["evidence"]
    assert not m.boundary_evidence(31., LineString([(-1., 0), (1., 0)]), boundary, .000001)["evidence"]
