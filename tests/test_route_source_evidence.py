import importlib.util
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import LineString, Point


def load_module():
    path = Path(__file__).resolve().parents[1] / "scripts/28_audit_route_source_evidence.py"
    spec = importlib.util.spec_from_file_location("source_evidence", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_original_tags_distinguish_absent_ref_and_missing_way():
    module = load_module()
    ways = {1: {"tags": {"highway": "primary", "junction": "roundabout"}},
            2: {"tags": {"highway": "primary", "ref": "A1", "layer": "1"}}}
    result = module.summarize_source_edge("e", [1], ways)
    assert result["all_original_ways_lack_ref"]
    assert result["all_original_ways_roundabout_or_circular"]
    assert result["layer_tag_missing_on_any_source_way"]
    mixed = module.summarize_source_edge("e", [1, 2], ways)
    assert mixed["any_original_way_has_ref"] and not mixed["all_original_ways_lack_ref"]
    missing = module.summarize_source_edge("e", [1, 3], ways)
    assert not missing["all_source_ways_found"]
    assert not missing["all_original_ways_lack_ref"]


def test_junction_reference_witness_requires_same_real_node_and_compares_both_orders():
    module = load_module()
    endpoints = gpd.GeoDataFrame({"count_point_id": ["1", "1"], "year": [2025, 2025],
                                 "source_endpoint": ["source_first", "source_last"]},
                                geometry=[Point(0, 0), Point(100, 0)], crs=27700)
    points = gpd.GeoDataFrame({"count_point_id": ["1"], "road_name": ["A1"],
                              "start_junction_road_name": ["A10 High Street"], "end_junction_road_name": ["A2"]},
                             geometry=[Point(50, 0)], crs=27700)
    nodes = gpd.GeoDataFrame(geometry=[Point(0, 0), Point(100, 0), Point(1, 1)], index=[10, 20, 30], crs=27700)
    # Nearby A10 on node 30 cannot be merged with target A1 at node 10.
    incident = {10: {"A1", "A2"}, 20: {"A1", "A10"}, 30: {"A10"}}
    _endpoints, links, witnesses = module.junction_reference_evidence(endpoints, points, nodes, incident, 30)
    assert links.iloc[0].junction_reference_status == "swapped_order_has_witnesses"
    assert not links.iloc[0].endpoint_order_finalized
    assert 30 not in witnesses.osm_node_id.values
    incident[10] = {"A1"}
    _endpoints, links, _witnesses = module.junction_reference_evidence(endpoints, points, nodes, incident, 30)
    assert links.iloc[0].junction_reference_status == "no_complete_reference_pair"
    points.loc[0, "start_junction_road_name"] = "12"
    _endpoints, links, _witnesses = module.junction_reference_evidence(endpoints, points, nodes, incident, 30)
    assert links.iloc[0].junction_reference_status == "named_refs_not_discriminating"
    with pytest.raises(ValueError, match="EPSG"):
        module.junction_reference_evidence(endpoints.to_crs(4326), points, nodes, incident, 30)


def test_raw_pbf_way_and_restriction_extraction_with_unicode_path(tmp_path):
    module = load_module()
    path = tmp_path / "原始路网.osm"
    path.write_text('''<?xml version="1.0"?><osm version="0.6">
      <node id="1" lat="51" lon="0"/><node id="2" lat="51" lon="0.1"/>
      <way id="11"><nd ref="1"/><nd ref="2"/><tag k="highway" v="primary"/><tag k="layer" v="1"/></way>
      <way id="12"><nd ref="2"/><nd ref="1"/><tag k="highway" v="primary"/></way>
      <relation id="99"><member type="way" ref="11" role="from"/><member type="node" ref="2" role="via"/>
      <member type="way" ref="12" role="to"/><tag k="type" v="restriction"/><tag k="restriction" v="no_left_turn"/>
      <tag k="except" v="bicycle"/></relation></osm>''', encoding="utf-8")
    handler = module.WayEvidence({11})
    handler.apply_buffer(path.read_bytes(), "osm", locations=False)
    assert set(handler.ways) == {11}
    assert handler.ways[11]["tags"]["layer"] == "1"
    assert handler.ways[11]["node_refs"] == [1, 2]
    assert handler.restrictions[0]["tags"]["except"] == "bicycle"
    assert not handler.restrictions[0]["applied_to_routing"]


def test_incident_refs_do_not_connect_geometric_crossings():
    module = load_module()
    roads = gpd.GeoDataFrame({"u": [1, 3], "v": [2, 4], "ref": ["A1", "A10"]},
                             geometry=[LineString([(-1, 0), (1, 0)]), LineString([(0, -1), (0, 1)])], crs=27700)
    incident = module.incident_references(roads)
    assert incident[1] == {"A1"} and incident[3] == {"A10"}
