import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from server import main


@pytest.fixture
def quality_files(tmp_path, monkeypatch):
    paths = {}
    for attr in ["ROUTE_AUDIT_FILE", "ROUTE_DIAGNOSTICS_FILE", "ROUTE_CONFIG_FILE", "ROUTE_DIAGNOSTICS_CONFIG_FILE"]:
        path = tmp_path / (attr + ".json")
        monkeypatch.setattr(main, attr, path)
        paths[attr] = path
    config = {"years": [2025]}
    route = {"year": 2025, "annual_count_points": 100, "status_counts": {"geometric_route_candidates": 80},
             "links_with_passing_candidates": 80, "links_with_multiple_passing_candidates": 50,
             "links_with_truncated_or_unexhausted_search": 40}
    diagnostic = {"year": 2025, "passing_links": 80, "links_with_direction_compatible_candidate": 70,
                  "passing_direction_status": {"neither_order": 10},
                  "connector_diagnosis_counts": {"path_using_missing_reference_edges": 3},
                  "endpoint_50m_sensitivity_links": 4}
    paths["ROUTE_CONFIG_FILE"].write_text(json.dumps(config), encoding="utf-8")
    paths["ROUTE_DIAGNOSTICS_CONFIG_FILE"].write_text(json.dumps(config), encoding="utf-8")
    paths["ROUTE_AUDIT_FILE"].write_text(json.dumps({"config": config, "years": [route]}), encoding="utf-8")
    paths["ROUTE_DIAGNOSTICS_FILE"].write_text(json.dumps({"config": config, "years": [diagnostic], "input_sha256": {
        "route_audit": hashlib.sha256(paths["ROUTE_AUDIT_FILE"].read_bytes()).hexdigest()}}), encoding="utf-8")
    return paths


def test_quality_api_reads_audits_without_claiming_exposure_ready(quality_files):
    with TestClient(main.app) as client:
        response = client.get("/data/road-links/quality")
    assert response.status_code == 200
    result = response.json()
    assert result["years"][0]["links_with_direction_compatible_candidate"] == 70
    assert result["years"][0]["links_with_geometric_candidates"] == 80
    assert not result["training_exposure_ready"]
    assert not result["exposure_assignment_finalized"]


@pytest.mark.parametrize("change", ["missing", "invalid_json", "stale_hash", "changed_config", "wrong_counts", "wrong_year"])
def test_quality_api_rejects_missing_stale_or_inconsistent_results(quality_files, change):
    path = quality_files["ROUTE_DIAGNOSTICS_FILE"]
    if change == "missing":
        path.unlink()
    elif change == "invalid_json":
        path.write_text("{broken", encoding="utf-8")
    elif change == "changed_config":
        quality_files["ROUTE_CONFIG_FILE"].write_text('{"years":[2024]}', encoding="utf-8")
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
        if change == "stale_hash":
            data["input_sha256"]["route_audit"] = "wrong"
        elif change == "wrong_counts":
            data["years"][0]["passing_links"] = 79
        elif change == "wrong_year":
            data["years"][0]["year"] = 2024
        path.write_text(json.dumps(data), encoding="utf-8")
    with TestClient(main.app) as client:
        response = client.get("/data/road-links/quality")
    assert response.status_code == 503
    assert "detail" in response.json()
