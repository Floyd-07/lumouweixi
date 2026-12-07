import importlib.util
from pathlib import Path

import pandas as pd


def load():
    spec = importlib.util.spec_from_file_location("ring_path", Path(__file__).resolve().parents[1] / "scripts/48_experiment_ring_path_endpoint_evidence.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_nearby_ring_needs_actual_source_window_overlap_and_all_conditions():
    m = load()
    assert m.ring_support(29., 1., True, True)
    assert not m.ring_support(5., 0., True, True)
    assert not m.ring_support(31., 30., True, True)
    assert not m.ring_support(5., 30., False, True)
    assert not m.ring_support(5., 30., True, False)


def test_opposite_endpoint_evidence_on_different_routes_is_not_a_pair():
    m = load()
    first = {(side, label): False for side in ["source_first", "source_last"] for label in ["named_start", "named_end"]}
    second = first.copy()
    first[("source_first", "named_start")] = True
    second[("source_last", "named_end")] = True
    assert not m.pair_flags(first) and not m.pair_flags(second)
    first[("source_last", "named_end")] = True
    assert m.pair_flags(first)


def test_unqualified_route_cannot_make_link_supported_in_experiment():
    m = load()
    group = pd.DataFrame([{"qualified_candidate": False, "strict_pair_evidence": False, "experimental_pair_evidence": True, "structure_added_endpoint": True},
                          {"qualified_candidate": True, "strict_pair_evidence": False, "experimental_pair_evidence": False, "structure_added_endpoint": True}])
    assert m.link_status(group) == "structure_added_endpoint_but_same_candidate_pair_incomplete"
    group.loc[1, "experimental_pair_evidence"] = True
    assert m.link_status(group) == "same_qualified_candidate_pair_supported_in_structure_experiment"
