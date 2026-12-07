import importlib.util
from pathlib import Path

import pandas as pd
from shapely.geometry import Point


def load():
    spec = importlib.util.spec_from_file_location("structure", Path(__file__).resolve().parents[1] / "scripts/42_experiment_junction_structure_evidence.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_roundabout_requires_closed_shared_node_cycle():
    m = load()
    assert m.closed_cycle([{"node_refs": [1, 2]}, {"node_refs": [2, 3, 1]}])
    assert not m.closed_cycle([{"node_refs": [1, 2]}, {"node_refs": [20, 3, 1]}])
    assert not m.closed_cycle([{"node_refs": [1, 2, 3, 1]}, {"node_refs": [2, 4]}])


def test_ring_overlap_uses_clipped_sources_and_handles_reverse_order():
    m = load()
    traces = {"ring": [{"lo": 0., "hi": 20., "way_ids": [7]}, {"lo": 20., "hi": 100., "way_ids": [8]}]}
    parts = pd.DataFrame([{"sequence": 0, "physical_edge_id": "ring", "from_m": 100., "to_m": 10.}])
    assert m.source_window_overlap(parts, traces, {7}, "source_first", 30.) == 0.
    assert m.source_window_overlap(parts, traces, {7}, "source_last", 30.) == 10.
    # Ambiguous source ownership cannot silently establish membership.
    traces["ring"][0]["way_ids"] = [7, 9]
    assert m.source_window_overlap(parts, traces, {7}, "source_last", 30.) == 0.


def test_motorway_contact_requires_actual_node_id_and_both_distances():
    m = load()
    xy = {1: (0., 0.), 2: (0., 0.), 3: (100., 0.)}
    assert not m.actual_contact_nodes({1}, xy, Point(0, 0), {2: [95.]}, 100., "source_last", 30.)
    assert not m.actual_contact_nodes({1}, xy, Point(0, 0), {1: [40.]}, 100., "source_last", 30.)
    assert not m.actual_contact_nodes({3}, xy, Point(0, 0), {3: [95.]}, 100., "source_last", 30.)
    assert m.actual_contact_nodes({1}, xy, Point(0, 0), {1: [95.]}, 100., "source_last", 30.)[0]["osm_node_id"] == 1
