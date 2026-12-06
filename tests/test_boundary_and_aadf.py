import importlib.util
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import Point, box


def load_script(filename, name):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(name, root / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_boundary_edges_ties_outside_and_missing_are_not_silently_dropped():
    module = load_script("14_audit_official_boundary.py", "boundary")
    districts = gpd.GeoDataFrame({"LAD24CD": ["E09000002", "E09000001"],
                                  "LAD24NM": ["east", "west"]},
                                 geometry=[box(10, 0, 20, 10), box(0, 0, 10, 10)], crs=27700)
    points = gpd.GeoDataFrame({"id": ["inside", "shared_edge", "outside", "missing"]},
                              geometry=[Point(5, 5), Point(10, 5), Point(25, 5), None], crs=27700)
    result = module.assign_districts(points, districts, "id")
    assert len(result) == 4
    assert result.loc[0, "district_code"] == "E09000001"
    assert result.loc[1, "district_code"] == "E09000001"
    assert result.loc[1, "district_candidate_count"] == 2
    assert result.loc[1, "boundary_tie"]
    assert result.loc[2, "outside_london"]
    assert result.loc[2, "distance_outside_london_m"] == 5
    assert result.loc[3, "missing_geometry"]
    assert not result.loc[3, "outside_london"]  # unknown location is not an observed outside point
    assert pd.isna(result.loc[3, "distance_outside_london_m"])
    again = module.assign_districts(points, districts.iloc[::-1], "id")
    assert result.district_code.fillna("").tolist() == again.district_code.fillna("").tolist()


def test_direction_reconciliation_preserves_zero_missing_duplicates_and_orphans():
    module = load_script("15_audit_aadf_coverage.py", "aadf")
    annual = pd.DataFrame({"count_point_id": ["zero", "rounding", "duplicate", "missing"],
                           "year": ["2024"] * 4, "all_motor_vehicles": ["0", "100", "12", "5"]})
    directions = pd.DataFrame({
        "count_point_id": ["zero", "rounding", "rounding", "duplicate", "duplicate", "missing", "orphan"],
        "year": ["2024"] * 7, "direction_of_travel": ["N", "N", "S", "N", "N", "N", "N"],
        "all_motor_vehicles": ["0", "50", "49", "6", "6", "", "10"],
    })
    actual = module.reconcile_directions(annual, directions).set_index("count_point_id")
    assert len(actual) == 5
    assert actual.loc["zero", "comparison_eligible"]
    assert actual.loc["zero", "within_two_vehicles_rounding"]
    assert actual.loc["rounding", "absolute_difference"] == 1
    assert actual.loc["rounding", "within_two_vehicles_rounding"]
    assert not actual.loc["duplicate", "comparison_eligible"]
    assert not actual.loc["missing", "comparison_eligible"]
    assert not actual.loc["orphan", "comparison_eligible"]
    assert pd.isna(actual.loc["orphan", "annual_flow"])
    assert actual.loc["missing", "missing_direction_flow"] == 1
    with pytest.raises(ValueError, match="duplicate"):
        module.reconcile_directions(pd.concat([annual, annual.head(1)]), directions)
