import importlib.util
from pathlib import Path


def load():
    spec = importlib.util.spec_from_file_location("feasibility", Path(__file__).resolve().parents[1] / "scripts/40_audit_unresolved_endpoint_feasibility.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_weight_order_does_not_imply_road_length_order_but_bound_is_safe():
    module = load()
    # An earlier path can have longer road length when its terminal snaps are shorter.
    weighted_paths = [(100., 0.), (101., 60.), (102., 30.)]
    lengths = [weight - snaps for weight, snaps in weighted_paths]
    assert lengths[1] < lengths[0]
    bound = module.remaining_path_length_lower_bound(100., 30.)
    assert all(length >= bound for length in lengths)
    assert bound == 40.


def test_endpoint_pair_necessary_condition_preserves_endpoint_assignment():
    module = load()
    flags = {(side, label): False for side in ["source_first", "source_last"] for label in ["named_start", "named_end"]}
    flags[("source_first", "named_start")] = flags[("source_first", "named_end")] = True
    assert not module.pair_necessary_condition(flags)
    flags[("source_last", "named_start")] = True
    assert module.pair_necessary_condition(flags)


def test_roundabout_components_use_real_shared_ids_and_include_remote_members():
    module = load()
    ways = {1: {"node_refs": [1, 2]}, 2: {"node_refs": [2, 3]}, 3: {"node_refs": [3, 1]},
            4: {"node_refs": [10, 11]}}
    assert module.ring_components(ways, {1}) == [[1, 2, 3]]
