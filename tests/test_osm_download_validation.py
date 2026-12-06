"""验证 PBF 结构检查与最小体积保护。"""

import importlib.util
import shutil
from pathlib import Path

import osmium
import pytest


def load_downloader():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "osm_download", root / "scripts" / "05_download_osm.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_inspect_pbf_counts_objects(tmp_path):
    downloader = load_downloader()
    pbf = tmp_path / "valid.pbf"
    writer = osmium.SimpleWriter(str(pbf))
    writer.add_node(osmium.osm.mutable.Node(id=1, location=(0, 0)))
    writer.add_node(osmium.osm.mutable.Node(id=2, location=(0.001, 0)))
    writer.add_way(
        osmium.osm.mutable.Way(
            id=1, nodes=[1, 2], tags={"highway": "residential"}
        )
    )
    writer.close()
    result = downloader.inspect_pbf(pbf, expected_min_bytes=100)
    assert {key: result[key] for key in ["nodes", "ways", "relations"]} == {
        "nodes": 2, "ways": 1, "relations": 0
    }
    chinese_directory = tmp_path / "中文目录"
    chinese_directory.mkdir()
    chinese_pbf = chinese_directory / "原件.osm.pbf"
    shutil.copyfile(pbf, chinese_pbf)
    assert downloader.inspect_pbf(chinese_pbf, expected_min_bytes=100) == result


def test_inspect_pbf_rejects_implausibly_small_file(tmp_path):
    downloader = load_downloader()
    path = tmp_path / "small.pbf"
    path.write_bytes(b"not a regional pbf")
    with pytest.raises(ValueError, match="小于合理下限"):
        downloader.inspect_pbf(path, expected_min_bytes=100)
