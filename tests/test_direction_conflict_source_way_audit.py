import importlib.util
from pathlib import Path


def load():
    path = Path(__file__).resolve().parents[1] / "scripts" / "59_audit_direction_conflict_source_ways.py"
    spec = importlib.util.spec_from_file_location("direction_conflict_source_way_audit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_way_direction_class_preserves_explicit_and_implicit_oneway_semantics():
    module = load()
    assert module.way_direction_class({"oneway": "yes", "highway": "primary"}) == "explicit_oneway_forward"
    assert module.way_direction_class({"oneway": "-1", "highway": "primary"}) == "explicit_oneway_reverse"
    assert module.way_direction_class({"oneway": "no", "junction": "roundabout"}) == "explicit_bidirectional"
    assert module.way_direction_class({"junction": "roundabout"}) == "implicit_oneway_roundabout"
    assert module.way_direction_class({"highway": "motorway_link"}) == "implicit_oneway_motorway"
    assert module.way_direction_class({"highway": "primary"}) == "no_explicit_oneway_tag"
