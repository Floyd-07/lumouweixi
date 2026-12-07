import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from server import main


@pytest.fixture
def files(tmp_path, monkeypatch):
    names = ["TYPED_ENDPOINT_AUDIT_FILE", "ENDPOINT_OFFSET_AUDIT_FILE", "SHORT_CONNECTOR_AUDIT_FILE", "ROUTE_AUDIT_FILE",
             "TYPED_ENDPOINT_CONFIG_FILE", "ENDPOINT_OFFSET_CONFIG_FILE"]
    paths = {name: tmp_path / (name + ".json") for name in names}
    for name, path in paths.items():
        monkeypatch.setattr(main, name, path)
    config = {"years": [2025]}
    typed = {"config": config, "years": [{"year": 2025, "focused_descriptor_classes": {"road_reference": 38},
              "links_with_qualified_candidate_and_both_typed_descriptor_evidence": 5}]}
    paths["TYPED_ENDPOINT_AUDIT_FILE"].write_text(json.dumps(typed), encoding="utf-8")
    offsets = {"config": config, "typed_endpoint_audit_sha256": hashlib.sha256(paths["TYPED_ENDPOINT_AUDIT_FILE"].read_bytes()).hexdigest(),
               "years": [{"year": 2025, "review_links": 25, "links_with_pair_evidence_by_diagnostic_distance": {"30": 5, "50": 8, "100": 10, "250": 12},
                          "link_status_counts": {"both_endpoint_evidence_at_baseline_distance_manual_review_open": 5}}]}
    paths["ENDPOINT_OFFSET_AUDIT_FILE"].write_text(json.dumps(offsets), encoding="utf-8")
    paths["ROUTE_AUDIT_FILE"].write_text('{"version":"baseline"}', encoding="utf-8")
    paths["SHORT_CONNECTOR_AUDIT_FILE"].write_text(json.dumps({"baseline_audit_sha256": hashlib.sha256(paths["ROUTE_AUDIT_FILE"].read_bytes()).hexdigest()}), encoding="utf-8")
    for name in ["TYPED_ENDPOINT_CONFIG_FILE", "ENDPOINT_OFFSET_CONFIG_FILE"]:
        paths[name].write_text(json.dumps(config), encoding="utf-8")
    return paths


def test_endpoint_experiment_counts_do_not_imply_baseline_promotion(files):
    with TestClient(main.app) as client:
        response = client.get("/data/road-links/experiments")
    assert response.status_code == 200
    result = response.json()
    assert result["years"][0]["qualified_links_with_baseline_endpoint_evidence"] == 5
    assert result["years"][0]["diagnostic_pair_evidence_counts_by_distance_m"]["250"] == 12
    assert result["baseline_endpoint_distance_m"] == 30 and result["baseline_promotions"] == 0
    assert not result["training_exposure_ready"] and not result["manual_review_completed"]


@pytest.mark.parametrize("change", ["missing", "stale_typed", "changed_baseline", "changed_config", "wrong_year", "wrong_baseline_count"])
def test_experiment_api_rejects_stale_or_inconsistent_evidence(files, change):
    path = files["ENDPOINT_OFFSET_AUDIT_FILE"]
    if change == "missing":
        path.unlink()
    elif change == "changed_baseline":
        files["ROUTE_AUDIT_FILE"].write_text('{"version":"changed"}', encoding="utf-8")
    elif change == "changed_config":
        files["ENDPOINT_OFFSET_CONFIG_FILE"].write_text('{"years":[2024]}', encoding="utf-8")
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
        if change == "stale_typed":
            data["typed_endpoint_audit_sha256"] = "stale"
        elif change == "wrong_year":
            data["years"][0]["year"] = 2024
        else:
            data["years"][0]["links_with_pair_evidence_by_diagnostic_distance"]["30"] = 6
        path.write_text(json.dumps(data), encoding="utf-8")
    with TestClient(main.app) as client:
        response = client.get("/data/road-links/experiments")
    assert response.status_code == 503
