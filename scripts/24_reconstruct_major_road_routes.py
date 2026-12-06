"""在真实OSM节点拓扑中重建官方链路候选，保留截断搜索和方向未核验标记。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

import geopandas as gpd
import networkx as nx
import pandas as pd
import shapely
from shapely.geometry import MultiLineString
from shapely.ops import substring

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/major_road_routes_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def file_sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def position_node(edge_id, measure, row):
    if measure <= 1e-6:
        return row["u"]
    if row["length"] - measure <= 1e-6:
        return row["v"]
    return ("position", edge_id, round(measure, 6))


def edge_breaks(row, additional=()):
    length = row["length"]
    values = sorted({round(value, 6) for value in [0, length / 3, 2 * length / 3, length, *additional]})
    values[0], values[-1] = 0.0, length
    return values


def add_edge_parts(graph, edge_id, row, additional=()):
    breaks = edge_breaks(row, additional)
    for lo, hi in pairwise(breaks):
        a, b = position_node(edge_id, lo, row), position_node(edge_id, hi, row)
        if a == b:
            continue
        graph.add_edge(a, b, weight=hi - lo, physical_edge_id=edge_id,
                       from_m=lo, to_m=hi, forward_from=a)


def build_reference_graphs(roads, nodes, tolerance_m=0.1):
    """Edge interior nodes preserve parallel edges and self-loops in a simple graph."""
    if roads.crs.to_epsg() != 27700 or nodes.crs.to_epsg() != 27700:
        raise ValueError("Route inputs require metre CRS EPSG:27700")
    if roads.physical_edge_id.duplicated().any():
        raise ValueError("Duplicate physical edge IDs")
    road_refs = load_script("18_audit_aadf_road_corridors").road_refs
    coordinates = {int(index): point for index, point in nodes.geometry.items()}
    graphs, records = {}, {}
    for source in roads.sort_values("physical_edge_id").itertuples(index=False):
        refs = road_refs(source.ref)
        if not refs:
            continue
        u, v = int(source.u), int(source.v)
        geometry = source.geometry
        first, last = shapely.get_point(geometry, 0), shapely.get_point(geometry, -1)
        forward = max(first.distance(coordinates[u]), last.distance(coordinates[v]))
        backward = max(last.distance(coordinates[u]), first.distance(coordinates[v]))
        if min(forward, backward) > tolerance_m:
            raise ValueError(f"Road geometry endpoints disagree with u/v: {source.physical_edge_id}")
        if backward < forward:
            geometry = shapely.reverse(geometry)
        length = float(geometry.length)
        if not math.isfinite(length) or length < 1e-4:
            raise ValueError("Invalid physical road length")
        row = {"u": u, "v": v, "geometry": geometry, "length": length, "refs": refs}
        records[source.physical_edge_id] = row
        for reference in sorted(refs):
            graph = graphs.setdefault(reference, nx.Graph())
            add_edge_parts(graph, source.physical_edge_id, row)
    return graphs, records


def attach_endpoints(base, records, reference, first, last, first_ids, last_ids, accept_m):
    """Virtual terminals attach only at the ends of a simple path; no road-to-road teleport."""
    graph = base.copy()
    snaps = defaultdict(list)
    terminal_snaps = []
    for side, point, edge_ids in [("first", first, first_ids), ("last", last, last_ids)]:
        for edge_id in sorted(set(edge_ids)):
            row = records[edge_id]
            if reference not in row["refs"]:
                continue
            distance = float(point.distance(row["geometry"]))
            if distance > accept_m:
                continue
            measure = float(row["geometry"].project(point))
            snaps[edge_id].append(measure)
            terminal_snaps.append((side, edge_id, measure, distance))
    for edge_id, measures in snaps.items():
        row = records[edge_id]
        original = edge_breaks(row)
        graph.remove_edges_from([(position_node(edge_id, lo, row), position_node(edge_id, hi, row))
                                 for lo, hi in pairwise(original)])
        add_edge_parts(graph, edge_id, row, measures)
    for side in ["first", "last"]:
        graph.add_node(("terminal", side))
    for side, edge_id, measure, distance in terminal_snaps:
        terminal = ("terminal", side)
        node = position_node(edge_id, round(measure, 6), records[edge_id])
        previous = graph.get_edge_data(terminal, node)
        if previous is None or distance < previous["weight"]:
            graph.add_edge(terminal, node, weight=distance, physical_edge_id=None)
    return graph


def path_parts(graph, path):
    result = []
    for a, b in pairwise(path):
        edge = graph[a][b]
        edge_id = edge["physical_edge_id"]
        if edge_id is None:
            continue
        lo, hi = (edge["from_m"], edge["to_m"]) if a == edge["forward_from"] else (edge["to_m"], edge["from_m"])
        if result and result[-1]["physical_edge_id"] == edge_id and abs(result[-1]["to_m"] - lo) < 1e-5:
            result[-1]["to_m"] = hi
        else:
            result.append({"physical_edge_id": edge_id, "from_m": lo, "to_m": hi})
    return result


def route_link(graphs, records, references, first, last, first_ids, last_ids, count_point,
               reported_length_m, config):
    routes, searches, seen = [], [], set()
    if not math.isfinite(reported_length_m) or reported_length_m <= 0:
        return [], [{"reason": "missing_reported_length", "search_exhausted": False}]
    budget = reported_length_m * config["maximum_search_length_ratio"] + config["maximum_search_extra_m"]
    for reference in sorted(references):
        if reference not in graphs:
            searches.append({"reference": reference, "reason": "no_reference_graph", "search_exhausted": True})
            continue
        graph = attach_endpoints(graphs[reference], records, reference, first, last,
                                 first_ids, last_ids, config["endpoint_accept_distance_m"])
        source, target = ("terminal", "first"), ("terminal", "last")
        enumerated, exhausted, stop_reason = 0, False, "path_limit"
        try:
            generator = nx.shortest_simple_paths(graph, source, target, weight="weight")
            while enumerated < config["max_enumerated_paths_per_reference"]:
                try:
                    path = next(generator)
                except StopIteration:
                    exhausted, stop_reason = True, "exhausted_reference_paths"
                    break
                weight = sum(graph[a][b]["weight"] for a, b in pairwise(path))
                if weight > budget + 2 * config["endpoint_accept_distance_m"]:
                    stop_reason = "search_length_budget"
                    break
                enumerated += 1
                parts = path_parts(graph, path)
                if not parts:
                    continue
                length = sum(abs(part["to_m"] - part["from_m"]) for part in parts)
                if length > budget:
                    continue
                signature = json.dumps([[part["physical_edge_id"], round(part["from_m"], 6), round(part["to_m"], 6)]
                                        for part in parts], separators=(",", ":"))
                if signature in seen:
                    continue
                seen.add(signature)
                pieces = [substring(records[part["physical_edge_id"]]["geometry"], part["from_m"], part["to_m"])
                          for part in parts]
                if any(piece.geom_type != "LineString" for piece in pieces):
                    raise ValueError("Unexpected zero-length road piece")
                if any(shapely.get_point(a, -1).distance(shapely.get_point(b, 0)) > config["geometry_node_tolerance_m"]
                       for a, b in pairwise(pieces)):
                    raise ValueError("Routed geometry is not continuous at graph nodes")
                geometry = MultiLineString(pieces)
                if abs(geometry.length - length) > 0.001:
                    raise ValueError("Routed geometry length does not conserve source intervals")
                distance = float(geometry.distance(count_point))
                error = abs(length - reported_length_m)
                length_ok = error <= max(config["length_review_absolute_tolerance_m"],
                                         reported_length_m * config["length_review_relative_tolerance"])
                point_ok = math.isfinite(distance) and distance <= config["count_point_accept_distance_m"]
                routes.append({"reference": reference, "parts": parts, "geometry": geometry,
                               "source_intervals_signature": signature, "length_m": length,
                               "reported_length_m": reported_length_m, "length_error_m": error,
                               "length_relative_error": error / reported_length_m,
                               "count_point_distance_m": distance, "count_point_constraint_passes": point_ok,
                               "length_constraint_passes": length_ok,
                               "candidate_passes_geometric_checks": point_ok and length_ok,
                               "first_endpoint_snap_m": graph[path[0]][path[1]]["weight"],
                               "last_endpoint_snap_m": graph[path[-2]][path[-1]]["weight"],
                               "graph_connected": True, "direction_and_level_validated": False,
                               "routed_path_finalized": False, "exposure_assignment_finalized": False})
            searches.append({"reference": reference, "enumerated_graph_paths": enumerated,
                             "search_exhausted": exhausted, "reason": stop_reason})
        except nx.NetworkXNoPath:
            searches.append({"reference": reference, "enumerated_graph_paths": 0,
                             "search_exhausted": True, "reason": "no_same_reference_topological_path"})
    routes.sort(key=lambda row: (not row["candidate_passes_geometric_checks"], row["length_error_m"],
                                 row["count_point_distance_m"], row["source_intervals_signature"]))
    return routes, searches


def main():
    config = json.loads((ROOT / "configs/risk/major_road_routes.json").read_text(encoding="utf-8"))
    endpoint_config = json.loads((ROOT / "configs/risk/major_road_endpoint_candidates.json").read_text(encoding="utf-8"))
    endpoint_audit = json.loads((ROOT / "data/processed/major_road_endpoint_candidates_v1/audit.json").read_text(encoding="utf-8"))
    if endpoint_config != endpoint_audit["config"]:
        raise ValueError("Endpoint configuration differs from generated candidates")
    if config["endpoint_accept_distance_m"] > endpoint_config["search_distance_m"]:
        raise ValueError("Endpoint search radius is too small for routing configuration")
    print("[道路路径] 构建保留并行边和闭环的同编号拓扑", flush=True)
    roads = load_script("09_build_road_units").physical_roads(gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet"))
    nodes = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_nodes.parquet")
    graphs, records = build_reference_graphs(roads, nodes, config["geometry_node_tolerance_m"])
    lineage = pd.read_parquet(ROOT / "data/processed/road_units_v1/source_edge_allocation.parquet")
    if set(roads.physical_edge_id) != set(lineage.physical_edge_id):
        raise ValueError("OSM source edge IDs differ from road-unit provenance")
    road_refs = load_script("18_audit_aadf_road_corridors").road_refs
    OUT.mkdir(parents=True, exist_ok=True)
    summaries, inputs = [], {}
    for year in config["years"]:
        points_path = ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet"
        endpoints_path = ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"
        candidates_path = ROOT / f"data/processed/major_road_endpoint_candidates_v1/all_endpoint_road_candidates_{year}.parquet"
        hashes = {"annual_points": file_sha256(points_path), "official_endpoints": file_sha256(endpoints_path),
                  "endpoint_candidates": file_sha256(candidates_path)}
        if hashes["official_endpoints"] != endpoint_audit["official_endpoint_parquet_sha256"][str(year)]:
            raise ValueError("Official endpoints changed since candidate generation")
        inputs[str(year)] = hashes
        points = gpd.read_parquet(points_path)
        endpoints = gpd.read_parquet(endpoints_path)
        candidates = pd.read_parquet(candidates_path)
        if not set(candidates.physical_edge_id) <= set(roads.physical_edge_id):
            raise ValueError("Endpoint candidates contain unknown OSM edges")
        accepted = candidates.loc[candidates.road_reference_agrees & candidates.distance_m.le(config["endpoint_accept_distance_m"])]
        by_endpoint = {key: group.physical_edge_id.tolist() for key, group in accepted.groupby("endpoint_id")}
        by_point = {key: group.set_index("source_endpoint") for key, group in endpoints.groupby("count_point_id")}
        reviews, route_rows, source_rows = [], [], []
        for index, point in enumerate(points.itertuples(index=False), 1):
            record = {"count_point_id": point.count_point_id, "year": year, "road_name": point.road_name,
                      "estimation_method": point.estimation_method, "status": "no_official_major_road_link",
                      "route_candidate_count": 0, "passing_candidate_count": 0,
                      "search_truncated_or_not_exhausted": False, "routed_path_finalized": False,
                      "direction_and_level_validated": False, "exposure_assignment_finalized": False,
                      "historical_road_validity_verified": False}
            if point.official_id_link_found:
                pair = by_point[point.count_point_id]
                first, last = pair.loc["source_first", "geometry"], pair.loc["source_last", "geometry"]
                first_ids = by_endpoint.get(f"{year}/{point.count_point_id}/source_first", [])
                last_ids = by_endpoint.get(f"{year}/{point.count_point_id}/source_last", [])
                if not first_ids or not last_ids:
                    record["status"] = "endpoint_candidates_missing"
                else:
                    length = float(point.reported_link_length_m)
                    routes, searches = route_link(graphs, records, road_refs(point.road_name), first, last,
                                                  first_ids, last_ids, point.geometry, length, config)
                    passing = sum(route["candidate_passes_geometric_checks"] for route in routes)
                    record.update({"route_candidate_count": len(routes), "passing_candidate_count": passing,
                                   "searches_json": json.dumps(searches, ensure_ascii=False),
                                   "search_truncated_or_not_exhausted": any(not row["search_exhausted"] for row in searches),
                                   "status": "geometric_route_candidates" if passing else "route_geometry_review" if routes else "no_route_found_within_search"})
                    for rank, route in enumerate(routes, 1):
                        text = f"{year}/{point.count_point_id}/" + route["source_intervals_signature"]
                        route_id = "route_" + hashlib.sha256(text.encode()).hexdigest()[:24]
                        parts = route.pop("parts")
                        for sequence, part in enumerate(parts):
                            source_rows.append({"route_id": route_id, "count_point_id": point.count_point_id,
                                                "year": year, "sequence": sequence, **part,
                                                "source_interval_length_m": abs(part["to_m"] - part["from_m"]),
                                                "candidate_passes_geometric_checks": route["candidate_passes_geometric_checks"]})
                        route_rows.append({"route_id": route_id, "count_point_id": point.count_point_id,
                                           "year": year, "review_rank": rank, **route})
            reviews.append(record)
            if index % 200 == 0:
                print(f"[道路路径] {year} 已处理 {index}/{len(points)} 个计数点", flush=True)
        review = pd.DataFrame(reviews)
        routes_frame = gpd.GeoDataFrame(route_rows, geometry="geometry", crs=27700)
        intervals = pd.DataFrame(source_rows)
        review.to_parquet(OUT / f"link_route_review_{year}.parquet", index=False)
        review.to_csv(OUT / f"link_route_review_{year}.csv", index=False, encoding="utf-8-sig")
        routes_frame.to_parquet(OUT / f"route_candidates_{year}.parquet", index=False)
        intervals.to_parquet(OUT / f"route_source_intervals_{year}.parquet", index=False)
        lengths = intervals.groupby("route_id").source_interval_length_m.sum()
        if not routes_frame.set_index("route_id").length_m.sub(lengths).abs().lt(0.001).all():
            raise ValueError("Route source interval lengths not conserved")
        summary = {"year": year, "annual_count_points": len(review), "status_counts": review.status.value_counts().to_dict(),
                   "route_candidates": len(routes_frame), "passing_candidates": int(routes_frame.candidate_passes_geometric_checks.sum()),
                   "links_with_passing_candidates": int(review.passing_candidate_count.gt(0).sum()),
                   "links_with_multiple_passing_candidates": int(review.passing_candidate_count.gt(1).sum()),
                   "links_with_truncated_or_unexhausted_search": int(review.search_truncated_or_not_exhausted.sum()),
                   "source_interval_rows": len(intervals), "training_exposure_ready": False}
        summaries.append(summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    audit = {"config": config, "input_sha256": inputs, "years": summaries,
             "routing_graph": "Undirected physical OSM u/v topology, exact road reference; parallel edges and self-loops preserved",
             "osm_snapshot": "2025-01-01T21:21:00Z", "exposure_assignment_finalized": False,
             "search_is_exhaustive": False, "historical_road_validity_verified": False}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(audit)
    print("MAJOR ROAD ROUTE RECONSTRUCTION COMPLETED (candidates only)")


def write_report(audit):
    lines = ["# 官方主干道路链路的OSM拓扑路径候选", "",
             "在官方端点候选基础上，沿真实OSM u/v节点搜索同道路编号路径；保留并行边、自环和端点落在边中部时的精确来源区间。没有用平面交点创建新路口，也没有用官方端点直线代替道路。", "",
             "| 年份 | 全部年度计数点 | 有合格候选的链路 | 其中检出多个合格候选 | 候选路径数 | 合格候选数 | 搜索未穷尽/截断链路 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in audit["years"]:
        lines.append(f"| {row['year']} | {row['annual_count_points']} | {row['links_with_passing_candidates']} | {row['links_with_multiple_passing_candidates']} | {row['route_candidates']} | {row['passing_candidates']} | {row['links_with_truncated_or_unexhausted_search']} |")
    lines += ["", "## 候选判据", "",
              "- 两个官方端点各距所附真实道路不超过30米，虚拟接入只用于路径起终点；不会在道路之间增加虚假连接。",
              "- 计数点距实际候选路径不超过30米；路径长与申报链路长的差不超过max(50米,20%)。这些是可调整的审计阈值，不是已冻结交通工程口径。",
              "- 每个编号最多枚举12条图上简单路径，搜索长度预算为2倍申报长度加100米。搜索截断、无候选和全部几何检查失败分别保留，不能把没有搜到解释成证明不存在。",
              "- 每条候选都导出有序来源边及起止里程，部分边只计实际经过的区间；几何长度与区间总长度守恒，端点离路间隙不计入道路长度。",
              "", "## 尚未通过的验证", "",
              "合格只表示通过当前拓扑及几何候选检查。搜索不保证穷尽；检出一条不能宣称唯一，review_rank=1不是最终选择。多个端点投影可能形成同一走廊的不同范围，不能直接当作互不相同的完整交通链路。",
              "为审计双向合计AADF而使用无向物理道路图，行车方向尚未核验。缺编号连接不跨越补齐，桥隧层高、路口名称、端点与命名路口对应、单元暴露量和历史发布时间仍待复核；没有把AADF值填入任何单元。",
              "215个次要道路计数点仍逐年保留为无官方主干道链路，不作零流量。2025快照对2024是回溯地图，不能直接当作历史有效路网。",
              "", "复现：`.venv/Scripts/python.exe scripts/24_reconstruct_major_road_routes.py`（先运行21、23）。配置 `configs/risk/major_road_routes.json`；产物 `data/processed/major_road_routes_v1/`。", "",
              "下一步复核路径图、平行车道、端点路口与方向，分析有候选/缺候选的差异，再确定交通量到路段和路口的赋值口径。", ""]
    (ROOT / "docs/major_road_routes_audit.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
