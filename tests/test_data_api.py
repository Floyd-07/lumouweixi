"""验证真实接口响应及缺少数据时的可解释状态。"""

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from server import main


@pytest.fixture
def client():
    with TestClient(main.app) as test_client:
        yield test_client


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_missing_data_reports_503(client, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA_FILE", tmp_path / "absent.parquet")
    monkeypatch.setattr(main, "POINTS_FILE", tmp_path / "absent-points.parquet")
    for path in ["/data/summary", "/data/quality"]:
        response = client.get(path)
        assert response.status_code == 503
        assert "detail" in response.json()


def test_quality_response_matches_current_data(client):
    data = pd.read_parquet(main.POINTS_FILE)
    summary_response = client.get("/data/summary")
    quality_response = client.get("/data/quality")
    assert summary_response.status_code == quality_response.status_code == 200
    summary = summary_response.json()
    quality = quality_response.json()
    assert summary["record_count"] == quality["record_count"] == len(data)
    assert quality["time"]["needs_review_count"] == int(data["time_needs_review"].sum())
    assert quality["time"]["valid_utc_count"] == int(data["event_time_utc"].notna().sum())
    assert quality["time"]["parse_failed_count"] == int(data["time_parse_failed"].sum())
    assert quality["coordinates"]["crs"] == "EPSG:27700"
    assert quality["coordinates"]["invalid_count"] == int(data["coordinate_invalid"].sum())
    assert quality["road_matching_completed"] is False
    assert quality["coordinates"]["official_boundary_check_completed"] is True
    assert quality["boundary"]["accidents_outside_london"] == 1
    assert quality["boundary"]["status"] == "audited_not_destructively_clipped"


def test_missing_boundary_audit_does_not_claim_completion(client, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "BOUNDARY_AUDIT_FILE", tmp_path / "absent-audit.json")
    response = client.get("/data/quality")
    assert response.status_code == 200
    assert response.json()["coordinates"]["official_boundary_check_completed"] is False
    assert response.json()["boundary"]["accidents_outside_london"] is None
