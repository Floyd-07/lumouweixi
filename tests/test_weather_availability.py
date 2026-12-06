import importlib.util
from pathlib import Path

import pytest


def weather_module():
    path = Path(__file__).resolve().parents[1] / "scripts/20_audit_weather_availability.py"
    spec = importlib.util.spec_from_file_location("weather_audit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sample():
    return {"utc_offset_seconds": 0, "hourly": {
        "time": ["2025-01-02T01:00", "2025-01-02T02:00"],
        "temperature_2m": [1.0, 2.0], "precipitation": [0.0, 0.1],
    }}


def test_success_response_with_null_missing_or_misaligned_variables_is_not_complete():
    module = weather_module()
    payload = sample()
    payload["hourly"]["temperature_2m"] = [None, None]
    payload["hourly"]["precipitation"] = [0.0]
    result = module.inspect_hourly(payload, ["temperature_2m", "precipitation", "wind_speed_10m"])
    assert not result["all_requested_variables_complete"]
    assert result["variables"]["temperature_2m"]["finite_count"] == 0
    assert not result["variables"]["precipitation"]["length_matches_time"]
    assert not result["variables"]["wind_speed_10m"]["present"]


def test_future_run_missing_publication_and_stitched_series_cannot_pass_origin_check():
    module = weather_module()
    args = {"kind": "single_run", "run": "2025-01-01T12:00Z",
            "available_at": "2025-01-01T18:00Z", "origin": "2025-01-02T00:00Z",
            "start": "2025-01-02T01:00Z", "end": "2025-01-02T02:00Z"}
    payload = sample()
    variables = ["temperature_2m", "precipitation"]
    assert module.check_common_origin(payload, variables, **args)["eligible"]
    for changes, reason in [
        ({"available_at": None}, "verified_run_availability_missing"),
        ({"run": "2025-01-02T06:00Z", "available_at": "2025-01-02T12:00Z"}, "run_not_available_at_origin"),
        ({"available_at": "2025-01-01T06:00Z"}, "run_not_available_at_origin"),
        ({"kind": "stitched_history"}, "not_one_common_model_run"),
        ({"kind": "fixed_lead"}, "not_one_common_model_run"),
        ({"end": "2025-01-02T03:00Z"}, "target_window_incomplete"),
        ({"origin": "2025-01-02T01:00Z"}, "target_window_not_strictly_after_origin"),
    ]:
        result = module.check_common_origin(payload, variables, **(args | changes))
        assert not result["eligible"]
        assert reason in result["reasons"]
    payload["hourly"]["precipitation"][1] = None
    assert not module.check_common_origin(payload, variables, **args)["eligible"]


def test_non_utc_duplicate_and_unordered_times_rejected():
    module = weather_module()
    with pytest.raises(ValueError, match="explicit UTC"):
        module.utc_time("2025-01-01T00:00")
    payload = sample()
    payload["utc_offset_seconds"] = 3600
    with pytest.raises(ValueError, match="UTC"):
        module.inspect_hourly(payload, ["temperature_2m"])
    payload = sample()
    payload["hourly"]["time"].reverse()
    with pytest.raises(ValueError, match="unordered"):
        module.inspect_hourly(payload, ["temperature_2m"])
    payload["hourly"]["time"][1] = payload["hourly"]["time"][0]
    with pytest.raises(ValueError, match="duplicated"):
        module.inspect_hourly(payload, ["temperature_2m"])
