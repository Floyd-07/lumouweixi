"""量化候选共同区间、源边行车方向证据及缺编号断点；不自动修补道路或赋交通量。"""

from __future__ import annotations

import importlib.util
import json
import math
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

import geopandas as gpd
import networkx as nx
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/major_road_diagnostics_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def coverage_intervals(frame, route_ids):
    """Sweep per-route interval unions so repeated traversal never overcounts agreement."""
    route_ids = set(route_ids)
    if not route_ids or not set(frame.route_id) <= route_ids:
        raise ValueError("Invalid candidate set for interval agreement")
    events = defaultdict(lambda: defaultdict(int))
    for (edge_id, _route_id), group in frame.groupby(["physical_edge_id", "route_id"], sort=True):
        intervals = sorted((min(a, b), max(a, b)) for a, b in zip(group.from_m, group.to_m))
        merged = []
        for lo, hi in intervals:
            if not math.isfinite(lo + hi) or lo < 0 or hi <= lo:
                raise ValueError("Invalid source interval")
            if merged and lo <= merged[-1][1] + 1e-6:
                merged[-1][1] = max(merged[-1][1], hi)
            else:
                merged.append([lo, hi])
        for lo, hi in merged:
            events[edge_id][lo] += 1
            events[edge_id][hi] -= 1
    rows = []
    for edge_id in sorted(events):
        active, previous = 0, None
        for value, delta in sorted(events[edge_id].items()):
            if previous is not None and value > previous and active:
                rows.append({"physical_edge_id": edge_id, "from_m": previous, "to_m": value,
                             "length_m": value - previous, "supporting_candidate_count": active,
                             "enumerated_passing_candidate_count": len(route_ids),
                             "in_all_enumerated_passing_candidates": active == len(route_ids)})
            active += delta
            if not 0 <= active <= len(route_ids):
                raise ValueError("Invalid interval coverage count")
            previous = value
        if active:
            raise ValueError("Unbalanced interval endpoints")
    return rows


def direction_evidence(directed, physical):
    pairs = defaultdict(set)
    for row in directed.itertuples(index=False):
        pairs[row.physical_edge_id].add((int(row.u), int(row.v)))
    flags = {}
    for row in physical.itertuples(index=False):
        u, v = int(row.u), int(row.v)
        flags[row.physical_edge_id] = {"forward": (u, v) in pairs[row.physical_edge_id],
                                       "reverse": (v, u) in pairs[row.physical_edge_id],
                                       "self_loop_direction_unknown": u == v}
    return flags


def inspect_route_direction(intervals, flags):
    forward, reverse, unknown = True, True, False
    for row in intervals.itertuples(index=False):
        evidence = flags[row.physical_edge_id]
        if evidence["self_loop_direction_unknown"]:
            unknown = True
            continue
        along = row.to_m > row.from_m
        forward &= evidence["forward" if along else "reverse"]
        reverse &= evidence["reverse" if along else "forward"]
    status = "self_loop_direction_unknown" if unknown else (
        "both_orders" if forward and reverse else "source_first_to_last_only" if forward else
        "source_last_to_first_only" if reverse else "neither_order")
    return {"osm_edge_direction_status": status, "all_edges_support_source_order": forward,
            "all_edges_support_reverse_order": reverse, "self_loop_direction_unknown": unknown,
            "turn_restrictions_validated": False, "traffic_direction_assignment_finalized": False}


def full_graph(physical):
    refs = load_script("18_audit_aadf_road_corridors").road_refs
    graph = nx.MultiGraph()
    for row in physical.itertuples(index=False):
        graph.add_edge(int(row.u), int(row.v), key=row.physical_edge_id,
                       length=float(row.geometry.length), refs=refs(row.ref))
    return graph


def connector_diagnosis(graph, records, references, first, last, first_ids, last_ids, budget):
    """Allow only exact refs or absent refs, retaining all original nodes and edges."""
    allowed = nx.subgraph_view(graph, filter_edge=lambda u, v, k:
                              not graph[u][v][k]["refs"] or bool(graph[u][v][k]["refs"] & references))
    local = allowed
    # Work with a lazy graph view; a copied adjacency around terminals would be expensive.
    starts, ends = {}, {}
    for target, point, ids in [(starts, first, first_ids), (ends, last, last_ids)]:
        for edge_id in ids:
            row = records[edge_id]
            measure = float(row["geometry"].project(point))
            for node, cost in [(row["u"], measure), (row["v"], row["length"] - measure)]:
                target[node] = min(target.get(node, math.inf), cost)
    best = None
    for source, source_cost in sorted(starts.items()):
        if source_cost > budget:
            continue
        lengths, paths = nx.single_source_dijkstra(local, source, cutoff=budget - source_cost, weight="length")
        for target, end_cost in sorted(ends.items()):
            if target not in lengths:
                continue
            total = source_cost + lengths[target] + end_cost
            if total > budget or best is not None and total >= best[0]:
                continue
            best = (total, paths[target])
    if best is None:
        return {"connector_status": "no_path_with_exact_or_missing_refs_within_budget",
                "diagnostic_path_promoted": False}
    length, nodes = best
    missing, missing_length = [], 0.0
    for a, b in pairwise(nodes):
        key, edge = min(local[a][b].items(), key=lambda item: (item[1]["length"], item[0]))
        if not edge["refs"]:
            missing.append(key)
            missing_length += edge["length"]
    return {"connector_status": "path_using_missing_reference_edges" if missing else "exact_ref_path_diagnostic_only",
            "diagnostic_length_m": length, "missing_reference_length_m": missing_length,
            "missing_reference_edge_count": len(missing), "missing_reference_edge_ids_json": json.dumps(missing),
            "diagnostic_path_promoted": False}


def main():
    config = json.loads((ROOT / "configs/risk/route_diagnostics.json").read_text(encoding="utf-8"))
    route_config = json.loads((ROOT / "configs/risk/major_road_routes.json").read_text(encoding="utf-8"))
    route_audit = json.loads((ROOT / "data/processed/major_road_routes_v1/audit.json").read_text(encoding="utf-8"))
    if route_config != route_audit["config"]:
        raise ValueError("Route configuration differs from generated routes")
    source = load_script("09_build_road_units")
    router = load_script("24_reconstruct_major_road_routes")
    refs = load_script("18_audit_aadf_road_corridors").road_refs
    print("[路径诊断] 读取完整有向来源和真实OSM拓扑", flush=True)
    edge_file = ROOT / "data/processed/osm_20250101/road_edges.parquet"
    directed = source.directed_road_sources(gpd.read_parquet(edge_file))
    physical = directed.drop_duplicates("physical_edge_id").reset_index(drop=True)
    lineage = pd.read_parquet(ROOT / "data/processed/road_units_v1/source_edge_allocation.parquet")
    if set(physical.physical_edge_id) != set(lineage.physical_edge_id):
        raise ValueError("Source physical identities changed")
    flags = direction_evidence(directed, physical)
    nodes = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_nodes.parquet")
    _ref_graphs, records = router.build_reference_graphs(physical, nodes, route_config["geometry_node_tolerance_m"])
    graph = full_graph(physical)
    OUT.mkdir(parents=True, exist_ok=True)
    summaries, hashes = [], {"osm_edges": router.file_sha256(edge_file),
                            "route_audit": router.file_sha256(ROOT / "data/processed/major_road_routes_v1/audit.json")}
    for year in config["years"]:
        print(f"[路径诊断] {year} 方向证据与候选共同区间", flush=True)
        route_dir = ROOT / "data/processed/major_road_routes_v1"
        files = {name: route_dir / f"{name}_{year}.parquet" for name in ["route_candidates", "route_source_intervals", "link_route_review"]}
        hashes[str(year)] = {name: router.file_sha256(path) for name, path in files.items()}
        routes = gpd.read_parquet(files["route_candidates"])
        intervals = pd.read_parquet(files["route_source_intervals"])
        review = pd.read_parquet(files["link_route_review"])
        directions = []
        for route_id, group in intervals.groupby("route_id", sort=True):
            directions.append({"route_id": route_id, **inspect_route_direction(group.sort_values("sequence"), flags)})
        directions = pd.DataFrame(directions).merge(routes.drop(columns="geometry"), on="route_id", validate="one_to_one")
        directions.to_parquet(OUT / f"route_direction_evidence_{year}.parquet", index=False)
        passing = routes.loc[routes.candidate_passes_geometric_checks]
        selected_intervals = intervals.loc[intervals.route_id.isin(passing.route_id)]
        core_rows, ambiguity_rows = [], []
        by_link = {key: group for key, group in selected_intervals.groupby("count_point_id")}
        for point_id, group in passing.groupby("count_point_id", sort=True):
            result = coverage_intervals(by_link[point_id], group.route_id)
            for row in result:
                core_rows.append({"year": year, "count_point_id": point_id, **row})
            union = sum(row["length_m"] for row in result)
            core = sum(row["length_m"] for row in result if row["in_all_enumerated_passing_candidates"])
            statuses = directions.loc[directions.route_id.isin(group.route_id), "osm_edge_direction_status"]
            ambiguity_rows.append({"year": year, "count_point_id": point_id,
                                   "passing_candidate_count": len(group), "enumerated_union_length_m": union,
                                   "enumerated_core_length_m": core, "core_to_union_fraction": core / union if union else 0,
                                   "has_osm_direction_compatible_candidate": statuses.isin(["both_orders", "source_first_to_last_only", "source_last_to_first_only"]).any(),
                                   "search_exhausted": not bool(review.set_index("count_point_id").loc[point_id, "search_truncated_or_not_exhausted"]),
                                   "core_is_verified_exposure": False})
        core = pd.DataFrame(core_rows)
        ambiguity = pd.DataFrame(ambiguity_rows)
        core.to_parquet(OUT / f"candidate_interval_agreement_{year}.parquet", index=False)
        ambiguity.to_parquet(OUT / f"link_ambiguity_review_{year}.parquet", index=False)
        endpoints = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
        candidates = pd.read_parquet(ROOT / f"data/processed/major_road_endpoint_candidates_v1/all_endpoint_road_candidates_{year}.parquet")
        points = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet")
        # Match exactly the files hashed when routes were generated.
        for name, path in [("annual_points", ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet"),
                           ("official_endpoints", ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"),
                           ("endpoint_candidates", ROOT / f"data/processed/major_road_endpoint_candidates_v1/all_endpoint_road_candidates_{year}.parquet")]:
            if router.file_sha256(path) != route_audit["input_sha256"][str(year)][name]:
                raise ValueError("Route input changed since reconstruction")
        accepted = candidates.loc[candidates.road_reference_agrees & candidates.distance_m.le(config["endpoint_review_distance_m"])]
        by_endpoint = {key: group.physical_edge_id.tolist() for key, group in accepted.groupby("endpoint_id")}
        endpoint_groups = {key: group.set_index("source_endpoint") for key, group in endpoints.groupby("count_point_id")}
        point_rows = points.set_index("count_point_id")
        failed = []
        for index, row in enumerate(review.loc[~review.status.eq("geometric_route_candidates")].itertuples(index=False), 1):
            result = {"year": year, "count_point_id": row.count_point_id, "baseline_status": row.status,
                      "diagnostic_path_promoted": False}
            if row.status == "endpoint_candidates_missing":
                distances = []
                for side in ["source_first", "source_last"]:
                    key = f"{year}/{row.count_point_id}/{side}"
                    nearby = candidates.loc[candidates.endpoint_id.eq(key) & candidates.road_reference_agrees]
                    distances.append(float(nearby.distance_m.min()) if not nearby.empty else math.inf)
                result["both_ends_have_same_ref_within_50m"] = max(distances) <= config["endpoint_sensitivity_distance_m"]
                result["endpoint_diagnostic"] = "same_ref_30_to_50m_candidates" if result["both_ends_have_same_ref_within_50m"] else "no_same_ref_within_50m_on_one_or_both_ends"
            elif row.status == "no_route_found_within_search":
                point = point_rows.loc[row.count_point_id]
                pair = endpoint_groups[row.count_point_id]
                first_ids = by_endpoint.get(f"{year}/{row.count_point_id}/source_first", [])
                last_ids = by_endpoint.get(f"{year}/{row.count_point_id}/source_last", [])
                budget = float(point.reported_link_length_m) * config["missing_reference_search_length_ratio"] + config["missing_reference_search_extra_m"]
                result.update(connector_diagnosis(graph, records, refs(point.road_name), pair.loc["source_first", "geometry"],
                                                   pair.loc["source_last", "geometry"], first_ids, last_ids, budget))
            elif row.status == "route_geometry_review":
                subset = routes.loc[routes.count_point_id.eq(row.count_point_id)]
                result["any_point_constraint_passes"] = bool(subset.count_point_constraint_passes.any())
                result["any_length_constraint_passes"] = bool(subset.length_constraint_passes.any())
            failed.append(result)
            if index % 200 == 0:
                print(f"[路径诊断] {year} 已复核 {index} 条未通过记录", flush=True)
        failed = pd.DataFrame(failed)
        failed.to_parquet(OUT / f"failed_link_diagnosis_{year}.parquet", index=False)
        failed.to_csv(OUT / f"failed_link_diagnosis_{year}.csv", index=False, encoding="utf-8-sig")
        missing_ids = {edge_id for value in failed.get("missing_reference_edge_ids_json", pd.Series(dtype=str)).dropna()
                       for edge_id in json.loads(value)}
        physical.loc[physical.physical_edge_id.isin(missing_ids)].to_parquet(
            OUT / f"missing_reference_connector_edges_{year}.parquet", index=False)
        summary = {"year": year, "passing_links": len(ambiguity),
                   "passing_direction_status": directions.loc[directions.candidate_passes_geometric_checks].osm_edge_direction_status.value_counts().to_dict(),
                   "links_with_direction_compatible_candidate": int(ambiguity.has_osm_direction_compatible_candidate.sum()),
                   "links_core_at_least_90pct_of_enumerated_union": int(ambiguity.core_to_union_fraction.ge(.9).sum()),
                   "links_core_zero": int(ambiguity.enumerated_core_length_m.le(1e-6).sum()),
                   "endpoint_50m_sensitivity_links": int(failed.get("both_ends_have_same_ref_within_50m", pd.Series(dtype=bool)).eq(True).sum()),
                   "connector_diagnosis_counts": failed.get("connector_status", pd.Series(dtype=str)).value_counts().to_dict(),
                   "exposure_assignment_finalized": False}
        summaries.append(summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    audit = {"config": config, "input_sha256": hashes, "years": summaries,
             "diagnostic_candidates_promoted": False, "historical_road_validity_verified": False}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 路径歧义、行车方向证据与断点诊断", "", "本阶段分析已保存候选，不改变原有匹配阈值或分配交通量。共同区间仅针对已枚举且通过几何检查的候选；未搜索到的路径可能改变结果。", "",
             "| 年份 | 有几何候选链路 | 至少一个源边方向相容候选 | 共同区间/并集≥90%的链路 | 共同区间为空 | 端点放宽50m可能增加 |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for row in summaries:
        lines.append(f"| {row['year']} | {row['passing_links']} | {row['links_with_direction_compatible_candidate']} | {row['links_core_at_least_90pct_of_enumerated_union']} | {row['links_core_zero']} | {row['endpoint_50m_sensitivity_links']} |")
    lines += ["", "## 含义与限制", "",
              "共同区间按物理源边里程求交，并集按求并；同一候选重复经过一段不会重复投票。不同物理车道即使平行靠近也不视为同一段。高一致性不等于已验证暴露量，搜索截断标记随链路保留。",
              "行车方向从全部原始有向OSM边获取，逐候选检查按几何首到尾和反向是否每一段均可行；不是读取某条物理代表边的oneway值猜测。自环方向单列未知。未核验转弯限制、桥隧层高、命名路口或AADF的N/S/E/W分方向对应，不能称为完整通行验证。",
              "缺端点的50米检查仅作敏感性诊断，正式端点接受距离仍为30米。未找到路径的记录额外搜索同编号或无编号源边，禁止通过其他道路编号；使用原始u/v拓扑，不创建平面交点连接。找到缺编号连接只提供核查线索，不加入原候选，也不保证计数点、完整方向和链路长度最终正确。",
              "", "断点诊断：", ""]
    lines += [f"- {row['year']}：`{json.dumps(row['connector_diagnosis_counts'], ensure_ascii=False)}`" for row in summaries]
    lines += ["", "复现：`.venv/Scripts/python.exe scripts/26_diagnose_major_road_routes.py`。产物 `data/processed/major_road_diagnostics_v1/`；配置 `configs/risk/route_diagnostics.json`。", "",
              "下一步按缺编号连接线索、方向冲突和候选差异制作针对性复核；对端点阈值或赋值口径的变更先给出比较结果，再决定是否采纳。", ""]
    (ROOT / "docs/major_road_diagnostics_audit.md").write_text("\n".join(lines), encoding="utf-8")
    print("ROUTE DIAGNOSTICS COMPLETED (no exposure assignment)")


if __name__ == "__main__":
    main()
