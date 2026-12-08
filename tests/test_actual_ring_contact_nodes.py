import importlib.util
from pathlib import Path

import pandas as pd
from shapely.geometry import Point


def load():
    spec = importlib.util.spec_from_file_location("contact", Path(__file__).resolve().parents[1] / "scripts/50_experiment_actual_ring_contact_nodes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_contact_requires_exact_node_id_and_both_distances():
    m = load()
    xy = {1: (0, 0), 2: (0, 0), 3: (100, 0)}
    assert m.contact_witnesses({1}, xy, Point(0, 0), {1: [0.]}, 100., "source_first")[0]["along_path_from_endpoint_m"] == 0.
    assert not m.contact_witnesses({1}, xy, Point(0, 0), {2: [0.]}, 100., "source_first")
    assert not m.contact_witnesses({1}, xy, Point(0, 0), {1: [50.]}, 100., "source_first")
    assert not m.contact_witnesses({3}, xy, Point(0, 0), {3: [0.]}, 100., "source_first")
    assert m.contact_witnesses({1}, xy, Point(0, 0), {1: [100.]}, 100., "source_last")


def test_unqualified_contact_pair_cannot_promote_link():
    m = load()
    rows = pd.DataFrame([{"qualified_candidate": False, "previous_structure_pair_evidence": False, "contact_augmented_pair_evidence": True, "contact_added_endpoint": True},
                         {"qualified_candidate": True, "previous_structure_pair_evidence": False, "contact_augmented_pair_evidence": False, "contact_added_endpoint": True}])
    assert m.classify_link(rows) == "contact_added_endpoint_but_same_candidate_pair_incomplete"
    rows.loc[1, "contact_augmented_pair_evidence"] = True
    assert m.classify_link(rows) == "additional_same_candidate_pair_from_actual_ring_contact"


def test_raw_node_outside_actual_clipped_interval_does_not_count():
    m = load()
    via = m.load_script("33_audit_via_way_and_endpoint_witnesses")
    parts = pd.DataFrame([{"sequence": 0, "physical_edge_id": "edge", "from_m": 5., "to_m": 20.}])
    traces = {"edge": [{"a": 1, "b": 2, "lo": 0., "hi": 10.}, {"a": 2, "b": 3, "lo": 10., "hi": 30.}]}
    reached, length = via.reached_node_measures(parts, traces, .00001)
    assert not m.contact_witnesses({1}, {1: (0, 0)}, Point(0, 0), reached, length, "source_first")
