"""验证数据接口响应及缺少数据时的可解释状态。"""

import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from server import main


@pytest.fixture
def client():
    with TestClient(main.app) as test_client:
        yield test_client


@pytest.fixture
def sample_api_data(tmp_path, monkeypatch):
    data_file = tmp_path / "collisions.parquet"
    points_file = tmp_path / "collision-points.parquet"
    boundary_file = tmp_path / "boundary-audit.json"

    pd.DataFrame({"local_authority_ons_district": ["A", "A", "B"]}).to_parquet(
        data_file, index=False
    )
    points = pd.DataFrame(
        {
            "collision_index": ["SAMPLE-1", "SAMPLE-2", "SAMPLE-3"],
            "event_time_utc": pd.to_datetime(
                ["2025-01-01T08:00:00Z", None, "2025-01-03T08:00:00Z"], utc=True
            ),
            "time_parse_failed": [False, True, False],
            "time_needs_review": [False, True, False],
            "coordinate_invalid": [False, False, True],
            "coordinate_outside_broad_bounds": [False, False, False],
            "coordinate_inconsistent": [False, False, True],
        }
    )
    points.to_parquet(points_file, index=False)
    boundary_file.write_text(
        json.dumps(
            {
                "accidents": len(points),
                "official_boundary_vintage": "2024-12",
                "accidents_outside_london": 1,
                "inside_accident_district_code_disagreement": 0,
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(main, "DATA_FILE", data_file)
    monkeypatch.setattr(main, "POINTS_FILE", points_file)
    monkeypatch.setattr(main, "BOUNDARY_AUDIT_FILE", boundary_file)
    return points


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


def test_quality_response_matches_current_data(client, sample_api_data):
    data = sample_api_data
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


def test_missing_boundary_audit_does_not_claim_completion(
    client, tmp_path, monkeypatch, sample_api_data
):
    monkeypatch.setattr(main, "BOUNDARY_AUDIT_FILE", tmp_path / "absent-audit.json")
    response = client.get("/data/quality")
    assert response.status_code == 200
    assert response.json()["coordinates"]["official_boundary_check_completed"] is False
    assert response.json()["boundary"]["accidents_outside_london"] is None
