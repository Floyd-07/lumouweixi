import importlib.util
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point


def load():
    spec = importlib.util.spec_from_file_location("triage", Path(__file__).resolve().parents[1] / "scripts/46_triage_missing_endpoint_descriptors.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_ring_clue_does_not_replace_exact_node_or_name():
    m = load()
    assert m.endpoint_status(True, True, True, "road_reference") == "exact_raw_node_evidence_within_30m_path_reach_not_assumed"
    assert m.endpoint_status(False, True, True, "road_reference") == "exact_raw_node_evidence_only_outside_30m"
    assert m.endpoint_status(False, False, True, "road_reference") == "explicit_ring_connects_references_but_no_same_node_witness"
    assert m.endpoint_status(False, False, False, "street_name") == "exact_original_street_name_not_found_no_rename_inferred"


def test_ring_contacts_require_same_raw_ids_and_preserve_distinct_refs():
    m = load()
    ring = [{"node_refs": [1, 2, 3, 1]}]
    ways = {10: {"node_refs": [1, 4], "tags": {"ref": "A1"}}, 20: {"node_refs": [2, 5], "tags": {"ref": "A10"}},
            30: {"node_refs": [100, 200], "tags": {"ref": "A100"}}}
    assert m.ring_contacts(ring, ways, lambda x: {x} if x else set()) == {"A1": [1], "A10": [2]}


def test_coordinate_tiles_cover_projected_search_circles():
    m = load()
    from pyproj import Transformer

    projection = Transformer.from_crs(27700, 4326, always_xy=True)
    endpoints = gpd.GeoDataFrame(geometry=[Point(530000, 180000)], crs=27700)
    tiles = m.tile_index(endpoints, 250.)
    for offset in [(0, 0), (250, 0), (0, 250), (-250, 0), (0, -250)]:
        lon, lat = projection.transform(530000 + offset[0], 180000 + offset[1])
        assert (m.math.floor(lon * 1000), m.math.floor(lat * 1000)) in tiles


def test_street_name_on_either_endpoint_is_not_a_name_gap():
    m = load()
    rows = pd.DataFrame([{"descriptor_kind": "street_name", "expected_label": "named_start", "raw_node_witness_count": n} for n in [3, 0]])
    assert not m.street_name_gap(rows)
    rows["raw_node_witness_count"] = 0
    assert m.street_name_gap(rows)
