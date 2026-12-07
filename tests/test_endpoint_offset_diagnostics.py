import importlib.util
from pathlib import Path


def module():
    path = Path(__file__).resolve().parents[1] / "scripts/37_diagnose_endpoint_offsets.py"
    spec = importlib.util.spec_from_file_location("endpoint_offsets", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_diagnostic_witness_requires_both_official_distance_and_actual_path():
    m = module()
    witnesses = [{"osm_node_id": 1, "official_endpoint_distance_m": 40.},
                 {"osm_node_id": 2, "official_endpoint_distance_m": 5.},
                 {"osm_node_id": 3, "official_endpoint_distance_m": 5.}]
    reached = {1: [10.], 2: [100.]}
    assert not m.node_evidence_within(witnesses, reached, 150, "source_first", 30)
    at50 = m.node_evidence_within(witnesses, reached, 150, "source_first", 50)
    assert [row["osm_node_id"] for row in at50] == [1]
    last50 = m.node_evidence_within(witnesses, reached, 150, "source_last", 50)
    assert [row["osm_node_id"] for row in last50] == [2]
    assert last50[0]["path_endpoint_distance_m"] == 50
    assert witnesses[0] == {"osm_node_id": 1, "official_endpoint_distance_m": 40.}


def test_offset_categories_never_promote_unqualified_routes_or_off_path_nodes():
    m = module()
    classify = m.classify_missing_pair
    assert classify(False, True, True, True, True, True) == "geometry_or_direction_checks_incomplete"
    assert classify(True, True, True, True, True, True) == "both_endpoint_evidence_at_baseline_distance_manual_review_open"
    assert classify(True, False, True, True, True, True) == "both_endpoint_evidence_only_in_50m_diagnostic"
    assert classify(True, False, False, True, True, True) == "both_endpoint_evidence_only_in_100m_diagnostic"
    assert classify(True, False, False, False, True, True) == "both_endpoint_evidence_only_in_250m_diagnostic"
    assert classify(True, False, False, False, False, True) == "nearby_descriptor_pair_exists_but_not_same_qualified_path"
    assert classify(True, False, False, False, False, False) == "descriptor_pair_not_found_in_250m_search"
