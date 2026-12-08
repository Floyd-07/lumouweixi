import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

from shapely.geometry import LineString, Point


def load():
    spec = importlib.util.spec_from_file_location("remaining", Path(__file__).resolve().parents[1] / "scripts/52_audit_remaining_endpoint_gaps.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_exact_global_name_and_reference_do_not_guess_aliases():
    m = load()
    refs = m.load_script("18_audit_aadf_road_corridors").road_refs
    normalize = m.load_script("35_audit_endpoint_descriptor_semantics").normalize_name
    assert m.matches_exact_way({"ref": "B353", "name": "MAYLANDS WAY"}, "B353", "Maylands Way", ["name"], refs, normalize) == (True, True)
    assert m.matches_exact_way({"ref": "B3530", "name": "Maylands Wy"}, "B353", "Maylands Way", ["name"], refs, normalize) == (False, False)


def test_only_real_witness_beyond_actual_endpoint_on_same_source_is_hypothesis():
    m = load()
    segments = [{"a": 1, "b": 2, "lo": 0., "hi": 10.}, {"a": 2, "b": 3, "lo": 10., "hi": 20.}]
    found = m.outside_node_measures(segments, {2, 3}, 0., 8., "source_last")
    assert [(r["node_id"], r["along_source_gap_m"]) for r in found] == [(2, 2.), (3, 12.)]
    assert not m.outside_node_measures(segments, {1}, 0., 8., "source_last")
    assert m.outside_node_measures(segments, {1}, 8., 20., "source_first")[0]["along_source_gap_m"] == 8.


def test_hypothesis_preserves_candidate_and_serializes_numpy_backed_values():
    import numpy as np

    m = load()
    route = SimpleNamespace(year=2025, count_point_id="test", route_id="original", length_m=np.float64(10.), reported_length_m=np.float64(12.))
    part = SimpleNamespace(from_m=np.float64(0.), to_m=np.float64(10.), physical_edge_id="edge")
    hypothesis = m.make_hypothesis(route, part, LineString([(0, 0), (20, 0)]), "source_last", 12., Point(10, 1), Point(10, 0),
                                 {"edge": {"forward": True, "reverse": False}}, "test")
    assert json.loads(json.dumps(hypothesis))["hypothetical_length_within_original_tolerance"] is True
    assert not hypothesis["actual_candidate_modified"] and not hypothesis["hypothetical_pair_validated"]
