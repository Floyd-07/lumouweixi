"""保留官方端点到同道路编号OSM边的候选，不把平面相近当作拓扑连接。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/major_road_endpoint_candidates_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def endpoint_candidates(endpoints, roads, config):
    if endpoints.crs.to_epsg() != 27700 or roads.crs.to_epsg() != 27700:
        raise ValueError("Endpoint candidates require metre CRS EPSG:27700")
    if roads.physical_edge_id.duplicated().any():
        raise ValueError("Duplicate physical road edge IDs")
    endpoints = endpoints.reset_index(drop=True).copy()
    endpoints["endpoint_id"] = (endpoints.year.astype("string") + "/" + endpoints.count_point_id.astype("string") + "/" + endpoints.source_endpoint)
    if endpoints.endpoint_id.duplicated().any():
        raise ValueError("Duplicate official endpoint IDs")
    refs = load_script("18_audit_aadf_road_corridors").road_refs
    road_refs = [refs(value) for value in roads.ref]
    point_refs = [refs(value) for value in endpoints.road_name]
    pi, ri = roads.sindex.query(endpoints.geometry, predicate="dwithin", distance=config["search_distance_m"])
    distances = shapely.distance(endpoints.geometry.array.take(pi), roads.geometry.array.take(ri))
    candidates = pd.DataFrame({"endpoint_row": pi, "road_row": ri, "distance_m": distances})
    candidates["endpoint_id"] = endpoints.endpoint_id.iloc[pi].to_numpy()
    candidates["physical_edge_id"] = roads.physical_edge_id.iloc[ri].to_numpy()
    candidates["road_reference_agrees"] = [bool(point_refs[i] & road_refs[j]) for i, j in zip(pi, ri)]
    candidates["within_accept_distance"] = candidates.distance_m.le(config["candidate_accept_distance_m"])
    for column in ["u", "v", "ref", "osmid", "oneway", "bridge", "tunnel"]:
        candidates["osm_" + column] = roads[column].iloc[ri].to_numpy() if column in roads else None
    # The graph has no layer column; absence is recorded, never interpreted as ground level.
    candidates["osm_layer_tag_available"] = "layer" in roads.columns
    if "layer" in roads:
        candidates["osm_layer"] = roads.layer.iloc[ri].to_numpy()
    compatible = candidates.loc[candidates.road_reference_agrees].sort_values(
        ["endpoint_id", "distance_m", "physical_edge_id"], kind="stable")
    groups = {key: group for key, group in compatible.groupby("endpoint_id")}
    records = []
    for row in endpoints.itertuples(index=False):
        group = groups.get(row.endpoint_id)
        count = 0 if group is None else int(group.within_accept_distance.sum())
        distance = None if group is None else float(group.distance_m.iloc[0])
        ties = 0 if group is None else int(group.distance_m.le(distance + config["nearest_tie_tolerance_m"]).sum())
        records.append({"endpoint_id": row.endpoint_id, "same_ref_candidates_in_search": 0 if group is None else len(group),
                        "same_ref_candidates_within_accept": count, "nearest_same_ref_distance_m": distance,
                        "nearest_same_ref_ties": ties, "has_candidates_for_path_search": count > 0,
                        "nearest_edge_proposal": group.physical_edge_id.iloc[0] if count and ties == 1 else None,
                        "nearest_ambiguous": count > 0 and ties > 1,
                        "topology_connection_validated": False, "direction_and_level_validated": False})
    assignments = endpoints.merge(pd.DataFrame(records), on="endpoint_id", validate="one_to_one")
    return assignments, candidates.sort_values(["endpoint_id", "distance_m", "physical_edge_id"], kind="stable").reset_index(drop=True)


def main():
    config = json.loads((ROOT / "configs/risk/major_road_endpoint_candidates.json").read_text(encoding="utf-8"))
    sources = load_script("09_build_road_units")
    print("[官方端点] 读取真实OSM道路和稳定来源边", flush=True)
    edges = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    roads = sources.physical_roads(edges)
    lineage = pd.read_parquet(ROOT / "data/processed/road_units_v1/source_edge_allocation.parquet")
    if set(roads.physical_edge_id) != set(lineage.physical_edge_id):
        raise ValueError("OSM physical edge IDs differ from road unit provenance")
    OUT.mkdir(parents=True, exist_ok=True)
    summaries = []
    hashes = {}
    for year in config["years"]:
        print(f"[官方端点] {year} 同编号道路候选", flush=True)
        source_path = ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"
        with source_path.open("rb") as stream:
            hashes[str(year)] = hashlib.file_digest(stream, "sha256").hexdigest()
        endpoints = gpd.read_parquet(source_path)
        assignments, candidates = endpoint_candidates(endpoints, roads, config)
        assignments.to_parquet(OUT / f"endpoint_assignments_{year}.parquet", index=False)
        candidates.to_parquet(OUT / f"all_endpoint_road_candidates_{year}.parquet", index=False)
        pair = assignments.groupby("count_point_id").agg(
            endpoint_count=("endpoint_id", "size"),
            endpoints_with_candidates=("has_candidates_for_path_search", "sum"),
            endpoints_nearest_ambiguous=("nearest_ambiguous", "sum"),
        ).reset_index()
        if not pair.endpoint_count.eq(2).all():
            raise ValueError("Official links must retain two source endpoints")
        pair["both_ends_have_candidates"] = pair.endpoints_with_candidates.eq(2)
        pair["routed_path_validated"] = False
        pair.to_parquet(OUT / f"link_endpoint_pair_audit_{year}.parquet", index=False)
        assignments.loc[~assignments.has_candidates_for_path_search | assignments.nearest_ambiguous].drop(columns="geometry").to_csv(
            OUT / f"endpoint_review_{year}.csv", index=False, encoding="utf-8-sig")
        summary = {"year": year, "official_link_endpoints": len(assignments),
                   "all_geometric_candidates": len(candidates),
                   "same_ref_candidates_within_30m": int((candidates.road_reference_agrees & candidates.within_accept_distance).sum()),
                   "endpoints_with_same_ref_candidates": int(assignments.has_candidates_for_path_search.sum()),
                   "endpoints_without_same_ref_candidates": int((~assignments.has_candidates_for_path_search).sum()),
                   "nearest_ambiguous_endpoints": int(assignments.nearest_ambiguous.sum()),
                   "links_with_both_end_candidates": int(pair.both_ends_have_candidates.sum()),
                   "links_without_both_end_candidates": int((~pair.both_ends_have_candidates).sum()),
                   "routed_paths_validated": 0, "exposure_assignment_finalized": False}
        summaries.append(summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    audit = {"config": config, "years": summaries, "official_endpoint_parquet_sha256": hashes,
             "osm_snapshot": "2025-01-01T21:21:00Z", "osm_source_edge_count": len(roads),
             "historical_road_validity_verified": False, "training_exposure_ready": False}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 官方链路端点到OSM道路的候选审计", "", "使用官方端点、同道路编号和真实OSM道路几何，供下一步拓扑路径搜索。完整保留75米搜索内候选；同编号且30米内才进入候选集合。", "",
             "| 年份 | 官方端点 | 有同编号30m候选 | 无候选 | 最近同距歧义 | 两端均有候选的链路 |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for row in summaries:
        lines.append(f"| {row['year']} | {row['official_link_endpoints']} | {row['endpoints_with_same_ref_candidates']} | {row['endpoints_without_same_ref_candidates']} | {row['nearest_ambiguous_endpoints']} | {row['links_with_both_end_candidates']} |")
    lines += ["", "同距容差0.01米；A1与A10、A1(M)严格区分。同一路口端点可能自然接触多条同编号边，因此同距候选全部保留，不按行顺序强行选择。最近非同距边也仅是建议，没有宣称正确道路已确定。",
              "平面距离接近不等于道路连通。原始u/v、OSM来源ID、单向、桥和隧道标签随候选保留；当前源图没有layer字段，明确记录缺少，不能据此推断地面层。未执行路径重建、方向/层高核验或交通量分配。",
              "两端均有候选只代表具备尝试拓扑路径搜索的输入，不代表已经找到完整链路。2025固定快照对2024仍是回溯地图，历史有效性未核验。",
              "", "复现：`.venv/Scripts/python.exe scripts/23_audit_link_endpoint_candidates.py`。先运行21生成官方端点；产物 `data/processed/major_road_endpoint_candidates_v1/`。", "",
              "下一步沿真实OSM节点拓扑搜索同编号路径，用计数点位置、链路长度和两端路口共同复核；保留分叉、平行车道和缺编号道路产生的歧义，再确定暴露量如何进入路口/路段模型。", ""]
    (ROOT / "docs/major_road_endpoint_candidates_audit.md").write_text("\n".join(lines), encoding="utf-8")
    print("MAJOR ROAD ENDPOINT CANDIDATES COMPLETED (no validated route or exposure)")


if __name__ == "__main__":
    main()
