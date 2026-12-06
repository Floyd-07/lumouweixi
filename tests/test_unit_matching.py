import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, Point


def test_priority_ambiguity_unmatched_and_stable_ties():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("matching", root / "scripts/10_match_accidents_to_units.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    config = json.loads((root / "configs/risk/road_units.json").read_text(encoding="utf-8"))
    units = gpd.GeoDataFrame({
        "unit_id": ["j_a", "j_b", "s_a", "s_b"],
        "unit_type": ["intersection", "intersection", "segment", "segment"],
        "reference_x": [0, 10, 100, 100], "reference_y": [0, 0, 0, 10],
    }, geometry=[Point(0, 0).buffer(20), Point(10, 0).buffer(20),
                 LineString([(0, 0), (200, 0)]), LineString([(50, 10), (200, 10)])], crs=27700)
    points = gpd.GeoDataFrame({"collision_index": ["overlap", "tie", "beyond", "far", "null"],
                               "junction_detail": pd.Series(["13", "0", "-1", None, "99"], dtype="string[pyarrow]")},
                              geometry=[Point(2, 0), Point(100, 5), Point(100, 45), Point(100, 100), None],
                              crs=27700)
    result, candidates = module.match_units(points, units, config)
    assert len(result) == 5
    assert result.loc[0, "unit_id"] == "j_a"  # intersection priority even though line is at distance zero
    assert result.loc[0, "ambiguous"]
    assert result.loc[1, "unit_id"] == "s_a"
    assert result.loc[1, "ambiguous"]
    assert result.loc[2, "match_status"] == "unmatched_candidate_beyond_match_distance"
    assert result.loc[3, "match_status"] == "unmatched_no_candidate_within_radius"
    assert result.loc[4, "match_status"] == "unmatched_missing_geometry"
    assert result.loc[0, "junction_detail_type_agreement"] == "agree"
    assert int(candidates.selected.sum()) == 2
    again, _ = module.match_units(points, units.iloc[::-1], config)
    assert result.unit_id.fillna("null").tolist() == again.unit_id.fillna("null").tolist()
