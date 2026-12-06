"""将已校验的固定 OSM PBF 转为可重复使用的机动车道路图（尚非道路单元）。"""

from __future__ import annotations

import hashlib
import json
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import networkx as nx
import osmnx as ox

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def pbf_reader_path(source: Path):
    """libosmium Windows 中文路径兼容：只在专用临时目录暂存只读输入。"""
    if str(source).isascii():
        yield source
        return
    with TemporaryDirectory(prefix="lumou-osm-") as temporary:
        safe = Path(temporary) / "snapshot.osm.pbf"
        if not str(safe).isascii():
            raise RuntimeError("临时目录也包含非ASCII字符，需要设置ASCII路径的TMP目录")
        shutil.copyfile(source, safe)
        yield safe


def serializable_attributes(frame):
    """Parquet 对同列混合标量/列表支持有限，OSM 属性以确定的字符串序列化。"""
    result = frame.copy()
    for field in result.columns:
        if field == result.geometry.name:
            continue
        if result[field].dtype == "object":
            result[field] = result[field].map(
                lambda value: json.dumps(value, ensure_ascii=False, sort_keys=True)
                if isinstance(value, (list, dict, tuple))
                else str(value) if value is not None else None
            ).astype("string")
    return result


def build_graph(source: Path, output_dir: Path) -> dict:
    # graph_from_pbf 在已安装 2.2.0 的 graph 模块中公开，不能假设顶层存在同名别名。
    print("[道路图] 读取PBF并筛选机动车道路", flush=True)
    with pbf_reader_path(source) as readable:
        raw = ox.graph.graph_from_pbf(
            readable, network_type="drive", simplify=False, retain_all=True
        )
    if raw.number_of_edges() == 0:
        raise ValueError("PBF 中未找到机动车可通行道路")
    print(f"[道路图] 原始 {raw.number_of_nodes():,} 节点，开始简化", flush=True)
    simplified = ox.simplification.simplify_graph(
        raw, node_attrs_include=["highway"], remove_rings=False
    )
    print("[道路图] 投影、写入并读回验证", flush=True)
    projected = ox.project_graph(simplified, to_crs="EPSG:27700")
    nodes, edges = ox.graph_to_gdfs(projected)
    edges["geometry_length_m"] = edges.geometry.length
    output_dir.mkdir(parents=True, exist_ok=True)
    graph_path = output_dir / "drive_graph_27700.graphml"
    ox.save_graphml(projected, graph_path)
    serializable_attributes(nodes).to_parquet(output_dir / "road_nodes.parquet")
    serializable_attributes(edges).to_parquet(output_dir / "road_edges.parquet")
    # GraphML 再读回，确保后续不需要重复解析大 PBF。
    saved = ox.load_graphml(graph_path)
    if saved.number_of_nodes() != projected.number_of_nodes():
        raise AssertionError("道路图读回节点数不一致")
    if saved.number_of_edges() != projected.number_of_edges():
        raise AssertionError("道路图读回边数不一致")
    result = {
        "osmnx_version": ox.__version__,
        "raw_nodes": raw.number_of_nodes(),
        "raw_directed_edges": raw.number_of_edges(),
        "simplified_nodes": projected.number_of_nodes(),
        "simplified_directed_edges": projected.number_of_edges(),
        "weakly_connected_components": nx.number_weakly_connected_components(projected),
        "crs": "EPSG:27700",
        "geometry_length_m": {
            "min": float(edges["geometry_length_m"].min()),
            "median": float(edges["geometry_length_m"].median()),
            "max": float(edges["geometry_length_m"].max()),
        },
        "graphml_roundtrip_verified": True,
        "road_units_completed": False,
        "scope_note": "保留全部连通分量与方向，尚需路口合并、路段切分、稳定unit_id和匹配质量审计。",
    }
    (output_dir / "road_graph_audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


def main() -> None:
    manifest_path = ROOT / "docs" / "osm_snapshot_manifest.json"
    if not manifest_path.exists():
        raise SystemExit("没有经过校验的 OSM 快照清单，请先运行 scripts/05_download_osm.py")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    source = ROOT / manifest["file"]
    with source.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    if sha != manifest["sha256"]:
        raise SystemExit("OSM 原件 SHA256 与清单不符，停止处理")
    result = build_graph(source, ROOT / "data" / "processed" / "osm_20250101")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("ROAD GRAPH BUILD COMPLETED")


if __name__ == "__main__":
    main()
