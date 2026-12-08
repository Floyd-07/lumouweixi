import copy
import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from server import endpoint_review as module
from server import main
from server.boundary_quality import digest


@pytest.fixture
def evidence():
    config = {"years": [2025], "expected_review_links_per_year": 6, "endpoint_distance_m": 30.,
              "support_stage_priority": module.STAGES, "baseline_promotions": 0, "training_exposure_ready": False}
    records = pd.DataFrame([{"year": 2025, "count_point_id": key, "road_name": "A1", "start_junction_text": "A2", "end_junction_text": "A3",
                             "has_qualified_candidate": key != "F", "diagnostic_status": "diagnostic"} for key in "ABCDEF"])

    def rows(keys, pairs, prefix):
        return pd.DataFrame([{"year": 2025, "count_point_id": key, "route_id": prefix + key, "qualified": True,
                              "pair": key in pairs, "baseline_candidate_promoted": False} for key in keys])

    original = rows("ABCDEF", "A", "original_")
    original.loc[original.count_point_id.eq("F"), "qualified"] = False
    traversal = rows("CDE", "C", "ring_")
    contact = rows("CDE", "CD", "ring_")
    contact["previous_structure_pair_evidence"] = contact.count_point_id.eq("C")
    adjusted = rows("E", "E", "adjusted_").rename(columns={"route_id": "experiment_route_id"})
    adjusted["original_route_id"] = "ring_E"
    adjusted["formal_candidate_modified"] = False
    adjusted["full_turn_legality_verified"] = False
    tables = {"original_typed_endpoints": original, "expanded_candidate_search": rows("B", "B", "expanded_"),
              "ring_traversal": traversal, "ring_contact_node": contact, "adjusted_terminal_interval": adjusted}
    return records, tables, config


def test_stage_counts_are_disjoint_and_witness_ids_remain_attached(evidence):
    records, tables, config = evidence
    result = module.assemble_review(records, tables, config, {})
    year = result["years"][0]
    assert year["first_support_stage_counts"] == dict.fromkeys(module.STAGES, 1)
    assert year["records_with_evidence_under_different_experimental_conditions"] == 5 and year["unresolved_records"] == 1
    assert not result["sample_is_accuracy_estimate"] and not result["training_exposure_ready"]
    row = next(r for r in result["links"] if r["count_point_id"] == "C")
    assert row["first_support_stage"] == "ring_traversal"
    assert row["witness_candidate_ids_by_stage"]["ring_contact_node"] == ["ring_C"]


@pytest.mark.parametrize("change", ["duplicate_record", "wrong_year", "duplicate_candidate", "lost_pair", "parent_link", "promoted", "missing_qualified", "not_boolean"])
def test_review_rejects_inconsistent_source_tables(evidence, change):
    records, tables, config = evidence
    if change == "duplicate_record":
        records.loc[1, "count_point_id"] = "A"
    elif change == "wrong_year":
        records.loc[0, "year"] = 2024
    elif change == "duplicate_candidate":
        tables["ring_traversal"].loc[1, "route_id"] = "ring_C"
    elif change == "lost_pair":
        tables["ring_contact_node"].loc[0, "pair"] = False
    elif change == "parent_link":
        tables["adjusted_terminal_interval"].loc[0, "count_point_id"] = "D"
    elif change == "promoted":
        tables["original_typed_endpoints"].loc[0, "baseline_candidate_promoted"] = True
    elif change == "missing_qualified":
        tables["ring_contact_node"].loc[0, "qualified"] = False
    else:
        tables["expanded_candidate_search"]["pair"] = "true"
    with pytest.raises(ValueError):
        module.assemble_review(records, tables, config, {})


def test_unqualified_pair_does_not_make_record_supported(evidence):
    records, tables, config = evidence
    tables["original_typed_endpoints"].loc[tables["original_typed_endpoints"].count_point_id.eq("F"), "pair"] = True
    result = module.assemble_review(records, tables, config, {})
    row = next(r for r in result["links"] if r["count_point_id"] == "F")
    assert not row["has_candidate_evidence_in_review"] and row["review_status"] == "geometry_or_direction_checks_incomplete"


@pytest.fixture
def bundle(tmp_path, monkeypatch, evidence):
    records, tables, config = evidence
    review = module.assemble_review(records, tables, config, {})
    review["baseline_evidence_version"] = "baseline-version"
    folder = tmp_path / "data/processed/endpoint_evidence_review_v1"
    folder.mkdir(parents=True)
    config_path = tmp_path / "configs/risk/endpoint_evidence_review.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(json.dumps(config), encoding="utf-8")
    source = tmp_path / "data/source.json"
    source.write_text('{"version":1}', encoding="utf-8")
    source_manifest = {"data/source.json": digest(source)}
    (folder / "review.json").write_text(json.dumps(review), encoding="utf-8")
    (folder / "team_review.csv").write_text("year,count_point_id\n2025,A\n", encoding="utf-8")
    audit = {"config": config, "input_sha256": source_manifest, "output_sha256": {name: digest(folder / name) for name in ["review.json", "team_review.csv"]},
             "annual_link_records": 6, "baseline_promotions": 0, "formal_candidates_modified": 0}
    (folder / "audit.json").write_text(json.dumps(audit), encoding="utf-8")

    def builder(_root):
        return copy.deepcopy(review), {"data/source.json": digest(source)}

    monkeypatch.setattr(module, "build_review", builder)
    monkeypatch.setattr(main, "ROOT", tmp_path)
    return folder, source, audit


def test_review_endpoint_returns_separate_stage_conditions(bundle):
    with TestClient(main.app) as client:
        response = client.get("/data/road-links/experiments/review")
    assert response.status_code == 200
    result = response.json()
    assert set(result["stage_conditions"]) == set(module.STAGES)
    assert result["baseline_promotions"] == result["formal_candidates_modified"] == 0
    assert len(result["evidence_version"]) == 64


@pytest.mark.parametrize("change", ["missing", "stale_source", "changed_output", "wrong_count", "rehashed_wrong_review", "promoted"])
def test_review_endpoint_rejects_stale_or_inconsistent_bundle(bundle, change):
    folder, source, audit = bundle
    if change == "missing":
        (folder / "review.json").unlink()
    elif change == "stale_source":
        source.write_text('{"version":2}', encoding="utf-8")
    elif change == "changed_output":
        (folder / "team_review.csv").write_text("changed", encoding="utf-8")
    elif change == "wrong_count":
        audit["annual_link_records"] = 99
    elif change == "promoted":
        audit["baseline_promotions"] = 1
    else:
        path = folder / "review.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["years"][0]["unresolved_records"] = 0
        path.write_text(json.dumps(data), encoding="utf-8")
        audit["output_sha256"]["review.json"] = digest(path)
    (folder / "audit.json").write_text(json.dumps(audit), encoding="utf-8")
    with TestClient(main.app) as client:
        assert client.get("/data/road-links/experiments/review").status_code == 503
