import importlib.util
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from shapely.geometry import LineString


def load_script(name):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(name, root / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_history_preserves_time_gaps_invalid_geometry_and_local_date():
    module = load_script("17_audit_multiyear_collisions")
    data = pd.DataFrame({
        "collision_index": ["autumn", "spring", "bad_time", "good", "other_area"],
        "collision_year": ["2025"] * 5,
        "local_authority_ons_district": ["E09000001"] * 4 + ["E06000001"],
        "date": ["26/10/2025", "30/03/2025", "01/01/2025", "01/07/2025", "01/07/2025"],
        "time": ["01:30", "01:30", "bad", "12:00", "12:00"],
        "location_easting_osgr": ["530000", "530000", "", "530000", "530000"],
        "location_northing_osgr": ["180000"] * 5,
    }, dtype="string")
    actual = module.standardize_year(data, 2025)
    assert len(actual) == 4
    assert actual.time_needs_review.tolist() == [True, True, False, False]
    assert actual.time_parse_failed.tolist() == [False, False, True, False]
    assert actual.coordinate_invalid.tolist() == [False, False, True, False]
    assert actual.geometry.isna().tolist() == [False, False, True, False]
    assert actual.local_event_date.notna().all()
    assert actual.loc[3, "event_time_utc"].hour == 11
    assert not actual.road_snapshot_temporally_validated.any()
    with pytest.raises(ValueError, match="year"):
        module.standardize_year(data, 2024)
    with pytest.raises(ValueError, match="duplicated"):
        module.standardize_year(pd.concat([data, data.iloc[:1]]), 2025)


def test_annual_csv_rejects_wrong_year_and_non_csv_response(tmp_path):
    module = load_script("16_download_collision_history")
    path = tmp_path / "sample.csv"
    path.write_text("collision_index,collision_year,date,time,local_authority_ons_district\n"
                    "id1,2024,01/01/2024,12:00,E09000001\n", encoding="utf-8")
    assert module.inspect_csv(path, 2024)["london_rows"] == 1
    with pytest.raises(ValueError, match="year"):
        module.inspect_csv(path, 2025)
    path.write_text("<html>Error</html>", encoding="utf-8")
    with pytest.raises(ValueError, match="Missing"):
        module.inspect_csv(path, 2024)


def test_road_reference_tokens_are_exact():
    module = load_script("18_audit_aadf_road_corridors")
    assert module.road_refs("A1 / A10") == {"A1", "A10"}
    assert module.road_refs('["A1(M)", "A 10"]') == {"A1(M)", "A10"}
    assert module.road_refs("A1") & module.road_refs("A10") == set()
    assert module.road_refs("A1") & module.road_refs("A1(M)") == set()
    assert module.road_refs("U") == module.road_refs("C") == module.road_refs(None) == set()
    assert module.road_refs("M1 spur") == {"M1"}


def test_corridor_stops_at_named_junction_branch_and_length_budget():
    module = load_script("18_audit_aadf_road_corridors")
    rows = {
        "seed": SimpleNamespace(u=1, v=2, geometry=LineString([(0, 0), (100, 0)])),
        "west": SimpleNamespace(u=0, v=1, geometry=LineString([(-100, 0), (0, 0)])),
        "east": SimpleNamespace(u=2, v=3, geometry=LineString([(100, 0), (200, 0)])),
        "cross": SimpleNamespace(u=2, v=4, geometry=LineString([(100, 0), (100, 100)])),
    }
    refs = {"seed": {"A1"}, "west": {"A1"}, "east": {"A1"}, "cross": {"A2"}}
    adjacency = defaultdict(list)
    for key, row in rows.items():
        adjacency[row.u].append((key, row.v))
        adjacency[row.v].append((key, row.u))
    selected, stops = module.walk_corridor("seed", "A1", rows, adjacency, refs, 500, {"A2"})
    assert selected == {"seed", "west"}
    assert "named_endpoint_junction" in stops
    selected, stops = module.walk_corridor("seed", "A1", rows, adjacency, refs, 150, set())
    assert selected == {"seed"}
    assert "length_budget" in stops
    refs["cross"] = {"A1"}
    selected, stops = module.walk_corridor("seed", "A1", rows, adjacency, refs, 500, set())
    assert "same_reference_branch" in stops
    assert "east" not in selected and "cross" not in selected
