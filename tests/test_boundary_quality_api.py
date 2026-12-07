import hashlib
import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from server import main

URL = "/data/road-links/experiments/boundaries"


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_audit(folder, audit):
    audit["output_sha256"] = {name: sha(folder / name) for name in audit["output_sha256"]}
    put(folder / "audit.json", audit)


@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    folder = tmp_path / "data/processed/boundary_endpoint_gap_audit_v1"
    folder.mkdir(parents=True)
    config = {"years": [2025], "official_endpoint_distance_m": 30., "candidate_endpoint_window_m": 30.,
              "proximity_comparison_m": [1., 5., 10., 30.], "baseline_promotions": 0, "focus_count_point_id": "focus"}
    put(tmp_path / "configs/risk/boundary_endpoint_gap_audit.json", config)
    baseline = tmp_path / "data/processed/major_road_routes_v1/audit.json"
    put(baseline, {"version": "one"})
    baseline_sha = sha(baseline)
    typed_path = tmp_path / "data/processed/endpoint_descriptor_audit_v1/audit.json"
    structure_path = tmp_path / "data/processed/junction_structure_experiment_v1/audit.json"
    put(typed_path, {"config": {"years": [2025]}})
    put(structure_path, {"config": {"years": [2025]}, "baseline_audit_sha256": baseline_sha})
    put(tmp_path / "configs/risk/endpoint_descriptor_audit.json", {"years": [2025]})
    put(tmp_path / "configs/risk/junction_structure_experiment.json", {"years": [2025]})
    # One crossing whose actual end is farther away, one nearby endpoint without crossing.
    checks = pd.DataFrame([{"year": 2025, "count_point_id": "focus", "route_id": str(i), "source_endpoint": "source_last",
        "expected_label": "named_end", "official_to_boundary_m": 9., "actual_endpoint_to_boundary_m": distance,
        "actual_window_to_boundary_m": 0. if crossing else distance, "strict_actual_crossing_evidence": crossing,
        "qualified_candidate": True, "baseline_candidate_promoted": False,
        **{f"endpoint_proximity_at_{t}m": distance <= t for t in [1, 5, 10, 30]}}
        for i, (distance, crossing) in enumerate([(12., True), (8., False)])])
    checks.to_parquet(folder / "boundary_endpoint_checks.parquet", index=False)
    summaries = [{"year": 2025, "threshold_m": t, "boundary_descriptor_checks": 2, "qualified_endpoint_checks": 2,
                  "qualified_strict_crossing_checks": 1, "qualified_proximity_checks": int(t >= 8) + int(t >= 12)} for t in [1., 5., 10., 30.]]
    pd.DataFrame(summaries).to_csv(folder / "endpoint_proximity_comparison.csv", index=False)
    hypothesis = {"year": 2025, "count_point_id": "focus", "route_id": "1", "physical_edge_id": "edge",
        "same_source_edge": True, "new_road_edges_needed": 0, "actual_candidate_modified": False, "baseline_candidate_promoted": False,
        "hypothetical_pair_is_not_validated": True, "full_turn_legality_verified": False, "original_from_m": 0., "original_to_m": 20.,
        "measure_m": 29., "source_edge_length_m": 100., "along_edge_gap_m": 9., "euclidean_gap_m": 8.,
        "official_endpoint_to_crossing_m": 10., "original_length_m": 200., "hypothetical_length_to_boundary_m": 209.,
        "before_district_ids": ["a"], "after_district_ids": ["b"], "source_order_direction_supported": True, "extension_crosses_raw_node": False}
    put(folder / "same_source_edge_continuation.json", [hypothesis])
    pd.DataFrame([hypothesis]).to_csv(folder / "same_source_edge_continuation.csv", index=False)
    # Geometry is hashed by this read-only API, not rendered or interpreted here.
    (folder / "focus_geometry_comparison_2025.parquet").write_bytes(b"geometry-source")
    audit = {"config": config, "baseline_audit_sha256": baseline_sha,
        "input_sha256": {str(path.relative_to(tmp_path)): sha(path) for path in [baseline, typed_path, structure_path]},
        "output_sha256": dict.fromkeys(["boundary_endpoint_checks.parquet", "endpoint_proximity_comparison.csv",
            "same_source_edge_continuation.csv", "same_source_edge_continuation.json", "focus_geometry_comparison_2025.parquet"], ""),
        "baseline_unchanged": True, "actual_candidates_modified": 0, "baseline_promotions": 0, "endpoint_checks": 2,
        "sensitivity": summaries, "continuation_hypotheses": [hypothesis]}
    save_audit(folder, audit)
    return tmp_path, folder, audit


def test_boundary_diagnostics_keep_counts_and_hypotheses_distinct(files):
    with TestClient(main.app) as client:
        response = client.get(URL)
    assert response.status_code == 200
    result = response.json()
    assert result["counting_unit"] == "candidate_endpoint_descriptor_check"
    assert result["years"][0]["qualified_actual_crossing_checks"] == 1
    assert result["years"][0]["qualified_endpoint_proximity_checks_by_distance_m"] == {"1": 0, "5": 0, "10": 1, "30": 2}
    assert not result["whole_link_counts_computed"] and not result["training_exposure_ready"]
    assert result["actual_candidates_modified"] == result["baseline_promotions"] == 0
    assert result["continuation_hypotheses"][0]["hypothetical_pair_is_not_validated"]
    assert len(result["evidence_version"]) == 64


@pytest.mark.parametrize("change", ["missing", "config", "baseline", "source_config", "output", "upstream_audit"])
def test_boundary_api_rejects_missing_or_stale_evidence(files, change):
    root, folder, _audit = files
    if change == "missing":
        (folder / "boundary_endpoint_checks.parquet").unlink()
    elif change == "config":
        put(root / "configs/risk/boundary_endpoint_gap_audit.json", {"years": [2024]})
    elif change == "baseline":
        put(root / "data/processed/major_road_routes_v1/audit.json", {"version": "two"})
    elif change == "source_config":
        put(root / "configs/risk/junction_structure_experiment.json", {"years": [2024]})
    elif change == "upstream_audit":
        put(root / "data/processed/endpoint_descriptor_audit_v1/audit.json", {"config": {"years": [2024]}})
    else:
        (folder / "focus_geometry_comparison_2025.parquet").write_bytes(b"changed")
    with TestClient(main.app) as client:
        assert client.get(URL).status_code == 503


@pytest.mark.parametrize("change", ["count", "year", "duplicate", "distance", "crossing_flag", "proximity_flag", "hypothesis_length", "hypothesis_promotion"])
def test_boundary_api_rejects_consistent_hashes_with_invalid_meaning(files, change):
    _root, folder, audit = files
    path = folder / "boundary_endpoint_checks.parquet"
    checks = pd.read_parquet(path)
    if change == "count":
        audit["sensitivity"][0]["qualified_proximity_checks"] = 100
    elif change == "year":
        checks.loc[0, "year"] = 2024
    elif change == "duplicate":
        checks.loc[1, "route_id"] = checks.loc[0, "route_id"]
    elif change == "distance":
        checks.loc[0, "actual_endpoint_to_boundary_m"] = float("nan")
    elif change == "crossing_flag":
        checks.loc[1, "strict_actual_crossing_evidence"] = True
    elif change == "proximity_flag":
        checks.loc[1, "endpoint_proximity_at_5m"] = True
    else:
        row = audit["continuation_hypotheses"][0]
        row["hypothetical_length_to_boundary_m" if change == "hypothesis_length" else "baseline_candidate_promoted"] = 10. if change == "hypothesis_length" else True
        put(folder / "same_source_edge_continuation.json", audit["continuation_hypotheses"])
    checks.to_parquet(path, index=False)
    save_audit(folder, audit)
    with TestClient(main.app) as client:
        assert client.get(URL).status_code == 503


def test_boundary_api_hash_cache_observes_changed_file(files):
    root, _folder, _audit = files
    with TestClient(main.app) as client:
        assert client.get(URL).status_code == 200
        put(root / "data/processed/major_road_routes_v1/audit.json", {"version": "two"})
        assert client.get(URL).status_code == 503
