"""验证往返副本去重、距离相同候选、搜索截断与未覆盖记录保留。"""

import importlib.util
from pathlib import Path

import geopandas as gpd
import numpy as np
from shapely.geometry import LineString, Point


def test_proximity_keeps_uncovered_and_distinct_overlapping_roads():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "road_proximity", root / "scripts/07_audit_road_proximity.py"
    )
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    forward = LineString([(0, 0), (100, 0)])
    reverse = LineString([(100, 0), (0, 0)])
    parallel = LineString([(0, 10), (100, 10)])
    edges = gpd.GeoDataFrame({"osmid": [1, 1, 2, 3]},
                             geometry=[forward, reverse, parallel, forward], crs=27700)
    roads = audit.distinct_road_geometries(edges)
    assert len(roads) == 3
    points = gpd.GeoDataFrame({"collision_index": ["tie", "near", "far", "missing"]},
                             geometry=[Point(50, 0), Point(50, 12), Point(50, 100), None],
                             crs=27700)
    result = audit.audit_proximity(points, roads)
    assert len(result) == 4
    assert result.loc[0, "nearest_distance_m"] == 0
    assert result.loc[0, "second_distance_m_within_50m"] == 0
    assert result.loc[0, "distance_ratio_d1_d2"] == 1
    assert result.loc[1, "nearest_distance_m"] == 2
    assert result.loc[1, "second_distance_m_within_50m"] == 12
    assert np.isclose(result.loc[1, "distance_ratio_d1_d2"], 2 / 12)
    assert not result.loc[2, "has_road_within_50m"]
    assert np.isnan(result.loc[2, "nearest_distance_m"])
    assert not result.loc[3, "geometry_available"]
    assert result.loc[2, "candidate_geometries_within_50m"] == 0
