import importlib.util
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import LineString, Point


def load_module():
    path = Path(__file__).resolve().parents[1] / "scripts/21_audit_major_road_links.py"
    spec = importlib.util.spec_from_file_location("major_roads", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sample_links():
    return gpd.GeoDataFrame({"CP_Number": [10.0, 20.0], "RoadNumber": ["A1", "A10"]},
                            geometry=[LineString([(0, 0), (100, 0)]), LineString([(0, 10), (100, 10)])], crs=27700)


def test_exact_id_join_preserves_minor_roads_and_does_not_match_a1_to_a10():
    module = load_module()
    links = module.prepare_links(sample_links())
    points = gpd.GeoDataFrame({"count_point_id": ["20", "10", "30"], "year": [2025] * 3,
                              "road_name": ["A10", "A10", "U"], "road_type": ["Major", "Major", "Minor"],
                              "link_length_km": [0.1, 0.2, None],
                              "start_junction_road_name": ["A2"] * 3,
                              "end_junction_road_name": ["A3"] * 3},
                             geometry=[Point(40, 10), Point(40, 70), Point(50, 50)], crs=27700)
    result = module.join_annual_points(points, links, 2025,
                                       {"point_link_review_distance_m": 30, "length_relative_review_threshold": 0.1})
    assert result.official_id_link_found.tolist() == [True, True, False]
    assert result.road_reference_agrees.tolist() == [True, False, False]
    assert result.point_to_endpoint_chord_m.iloc[1] == 70
    assert result.chord_length_discrepancy_review.iloc[1]
    assert not result.exposure_assignment_finalized.any()
    endpoints = module.endpoints_for_links(result)
    assert len(endpoints) == 4
    assert not endpoints.endpoint_order_matches_named_junctions_verified.any()


def test_invalid_ids_duplicate_links_and_wrong_crs_fail_closed():
    module = load_module()
    for value in ["10.5", "-1", "nan", ""]:
        with pytest.raises(ValueError):
            module.canonical_ids(pd.Series([value]))
    links = sample_links()
    links.loc[1, "CP_Number"] = 10
    with pytest.raises(ValueError, match="Duplicated"):
        module.prepare_links(links)
    with pytest.raises(ValueError, match="CRS"):
        module.prepare_links(sample_links().to_crs(4326))


def test_reversed_chord_is_same_geometry_but_changed_endpoint_is_recorded():
    module = load_module()
    previous = module.prepare_links(sample_links())
    current = previous.copy()
    current.loc[0, "geometry"] = LineString([(100, 0), (0, 0)])
    current.loc[1, "geometry"] = LineString([(0, 10), (102, 10)])
    changes = module.compare_years(previous, current)
    assert changes.geometry_changed_above_1cm.tolist() == [False, True]
    assert changes.endpoint_hausdorff_shift_m.tolist() == [0.0, 2.0]
