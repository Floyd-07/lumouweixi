"""用可检查的合成 PBF 验证道路筛选、单向边和米制投影，不冒充真实路网验证。"""

import importlib.util
import shutil
from pathlib import Path

import geopandas as gpd
import osmium
import osmnx as ox


def test_drive_pbf_excludes_footway_and_preserves_oneway(tmp_path):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "road_graph", root / "scripts" / "06_build_road_graph.py"
    )
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    pbf = tmp_path / "synthetic.osm.pbf"
    locations = {
        1: (-0.101, 51.50), 2: (-0.100, 51.50), 3: (-0.099, 51.50),
        4: (-0.100, 51.501), 5: (-0.100, 51.499), 6: (-0.098, 51.50),
    }
    writer = osmium.SimpleWriter(str(pbf))
    for osmid, location in locations.items():
        writer.add_node(osmium.osm.mutable.Node(id=osmid, location=location))
    writer.add_way(osmium.osm.mutable.Way(
        id=100, nodes=[1, 2, 3], tags={"highway": "residential", "maxspeed": "30 mph"}
    ))
    writer.add_way(osmium.osm.mutable.Way(
        id=200, nodes=[4, 2, 5], tags={"highway": "secondary", "oneway": "yes"}
    ))
    writer.add_way(osmium.osm.mutable.Way(
        id=300, nodes=[3, 6], tags={"highway": "footway"}
    ))
    writer.close()

    chinese_directory = tmp_path / "中文目录"
    chinese_directory.mkdir()
    chinese_pbf = chinese_directory / "道路.osm.pbf"
    shutil.copyfile(pbf, chinese_pbf)

    output_dir = tmp_path / "output"
    result = builder.build_graph(chinese_pbf, output_dir)
    graph = ox.load_graphml(output_dir / "drive_graph_27700.graphml")
    assert 6 not in graph.nodes
    assert graph.has_edge(4, 2) and graph.has_edge(2, 5)
    assert not graph.has_edge(2, 4) and not graph.has_edge(5, 2)
    assert graph.has_edge(1, 2) and graph.has_edge(2, 1)
    nodes = gpd.read_parquet(output_dir / "road_nodes.parquet")
    edges = gpd.read_parquet(output_dir / "road_edges.parquet")
    assert nodes.crs.to_epsg() == edges.crs.to_epsg() == 27700
    assert edges["geometry_length_m"].between(10, 500).all()
    assert result["graphml_roundtrip_verified"] is True
    assert result["road_units_completed"] is False
