import importlib.util
from pathlib import Path

import pytest


def load_module():
    path = Path(__file__).resolve().parents[1] / "scripts/22_audit_weather_run_metadata.py"
    spec = importlib.util.spec_from_file_location("weather_metadata", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_late_archive_creation_is_not_historical_publication():
    module = load_module()
    payload = {"reference_time": "2025-01-02T00:00:00Z", "created_at": "2026-07-01T16:47:32Z"}
    source = {"kind": "single_run", "run_utc": "2025-01-02T00:00:00Z"}
    result = module.inspect_metadata(payload, source, "2026-12-06T14:00:00Z")
    assert result["archive_creation_gap_days"] > 500
    assert not result["historical_publication_time_verified"]
    assert not result["usable_to_backdate_historical_features"]
    with pytest.raises(ValueError, match="requested run"):
        module.inspect_metadata(payload, source | {"run_utc": "2025-01-03T00:00:00Z"}, "2026-12-06T14:00:00Z")


def test_current_rolling_delay_remains_current_evidence_and_checks_time_order():
    module = load_module()
    run = int(module.parse_utc("2026-12-06T00:00:00Z").timestamp())
    payload = {"last_run_initialisation_time": run, "last_run_modification_time": run + 5 * 3600,
               "last_run_availability_time": run + 6 * 3600}
    result = module.inspect_metadata(payload, {"kind": "rolling_latest"}, "2026-12-06T14:00:00Z")
    assert result["reported_delay_hours_this_run"] == 6
    assert result["rolling_buffered_availability"].startswith("2026-12-06T06:10:00")
    assert not result["historical_publication_time_verified"]
    payload["last_run_availability_time"] = run + 15 * 3600
    with pytest.raises(ValueError, match="inconsistent"):
        module.inspect_metadata(payload, {"kind": "rolling_latest"}, "2026-12-06T14:00:00Z")
