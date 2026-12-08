import importlib.util
from pathlib import Path


def load():
    path = Path(__file__).resolve().parents[1] / "scripts" / "58_diagnose_geometry_direction_failures.py"
    spec = importlib.util.spec_from_file_location("geometry_direction_failure_diagnosis", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_failure_classification_separates_geometry_and_direction():
    module = load()
    assert module.classify_candidate_group(12, 12, {"neither_order": 12}) == "geometric_candidates_but_none_direction_compatible"
    assert module.classify_candidate_group(12, 0, {"neither_order": 12}) == "all_enumerated_candidates_fail_geometry"
    assert module.classify_candidate_group(0, 0, {}) == "no_candidate_enumerated"
    assert module.classify_candidate_group(12, 8, {"source_first_to_last_only": 2, "neither_order": 10}) == "mixed_candidate_failures_need_candidate_level_review"
