import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
from shapely.geometry import LineString, Point


def module():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("units", root / "scripts/09_build_road_units.py")
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    config = json.loads((root / "configs/risk/road_units.json").read_text(encoding="utf-8"))
    return result, config


def fixture():
    positions = {1: (0, 0), 2: (10, 0), 3: (-100, 0), 4: (0, 100),
                 5: (510, 0), 6: (10, -100), 7: (10, 2), 8: (110, 2),
                 9: (1000, 1000), 10: (1010, 1000),
                 11: (2000, 0), 12: (2050, 0), 13: (2025, 50)}
    edges = [(1, 2), (1, 3), (1, 4), (2, 5), (2, 6), (7, 8), (9, 10),
             (11, 12), (12, 13), (13, 11)]
    nodes = gpd.GeoDataFrame({"street_count": [3 if n in [1, 2] else 2 if n >= 11 else 1
                                             for n in positions]},
                             geometry=[Point(p) for p in positions.values()],
                             index=list(positions), crs=27700)
    records = []
    for index, (u, v) in enumerate(edges):
        for start, end in [(u, v), (v, u)]:
            records.append({"u": start, "v": end, "key": 0, "osmid": str(index),
                            "highway": "residential", "bridge": "nan", "tunnel": None,
                            "geometry": LineString([positions[start], positions[end]])})
    roads = gpd.GeoDataFrame(records, crs=27700).set_index(["u", "v", "key"])
    return nodes, roads


def test_units_preserve_length_loops_topology_and_stable_ids():
    units_module, config = module()
    nodes, roads = fixture()
    units, lineage, adjacency, audit = units_module.build_units(nodes, roads, config, "snapshot")
    assert audit["physical_edges"] == 10  # reverse-direction duplicates removed
    assert audit["intersections"] == 1  # connected nodes 1/2 merge
    junction = units.loc[units.unit_type.eq("intersection")].iloc[0]
    assert json.loads(junction.node_ids_json) == [1, 2]
    assert 7 not in json.loads(junction.node_ids_json)  # nearby disconnected road stays separate
    assert np.isclose(audit["source_length_m"], audit["allocated_length_m"])
    assert units.unit_id.is_unique and units.geometry.is_valid.all()
    assert len(set(lineage.physical_edge_id)) == 10
    long_pieces = units.loc[units.osmid_tags_json.eq('["3"]')]
    assert len(long_pieces) == 3
    assert long_pieces.length_m.between(160, 170).all()
    assert audit["short_unabsorbed_segments"] == 1
    assert not adjacency.empty
    changed, lineage2, _, audit2 = units_module.build_units(
        nodes.sample(frac=1, random_state=1), roads.sample(frac=1, random_state=2), config, "snapshot"
    )
    assert units.unit_id.tolist() == changed.unit_id.tolist()
    assert audit["version"] == audit2["version"]
    assert np.isclose(lineage.allocated_length_m.sum(), lineage2.allocated_length_m.sum())


def test_short_path_to_intersection_is_absorbed_without_losing_source():
    units_module, config = module()
    nodes, roads = fixture()
    config["short_segment_threshold_m"] = 120
    units, lineage, _, audit = units_module.build_units(nodes, roads, config, "snapshot")
    junction = units.loc[units.unit_type.eq("intersection")].iloc[0]
    assert np.isclose(junction.absorbed_length_m, 310)
    assert junction.geometry.distance(Point(-90, 0)) == 0
    assert lineage.absorbed_into_intersection.any()
    assert np.isclose(audit["source_length_m"], audit["allocated_length_m"])


def test_absorbed_path_preserves_neighbors_at_nonjunction_topology_anchor():
    units_module, config = module()
    nodes, roads = fixture()
    nodes.loc[2, "street_count"] = 2
    units, _, adjacency, _ = units_module.build_units(nodes, roads, config, "snapshot")
    junction = units.loc[units.unit_type.eq("intersection"), "unit_id"].item()
    long_path_units = set(units.loc[units.osmid_tags_json.eq('["3"]'), "unit_id"])
    junction_neighbors = set(adjacency.loc[adjacency.unit_id_a.eq(junction), "unit_id_b"]) | set(
        adjacency.loc[adjacency.unit_id_b.eq(junction), "unit_id_a"]
    )
    assert junction_neighbors & long_path_units
