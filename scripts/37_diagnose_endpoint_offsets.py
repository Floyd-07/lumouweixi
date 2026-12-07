"""对尚缺双端证据的实验链路量化位置差异；扩大搜索仅作诊断，不改正式阈值。"""

from __future__ import annotations

import importlib.util
import json
from collections import defaultdict
from pathlib import Path

import geopandas as gpd
import osmium
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import Point

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/endpoint_offset_diagnostics_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def node_evidence_within(witnesses, reached, route_length, side, radius):
    """Both official-to-node and along-path distances must pass; nearby off-path nodes never count."""
    results = []
    for witness in witnesses:
        if witness["official_endpoint_distance_m"] > radius:
            continue
        for position in reached.get(int(witness["osm_node_id"]), []):
            gap = position if side == "source_first" else route_length - position
            if -.00001 <= gap <= radius + .00001:
                results.append({**witness, "path_endpoint_distance_m": max(0., gap)})
    return results


def classify_missing_pair(has_qualified, pair30, pair50, pair100, pair250, nearby_pair250):
    if not has_qualified:
        return "geometry_or_direction_checks_incomplete"
    if pair30:
        return "both_endpoint_evidence_at_baseline_distance_manual_review_open"
    if pair50:
        return "both_endpoint_evidence_only_in_50m_diagnostic"
    if pair100:
        return "both_endpoint_evidence_only_in_100m_diagnostic"
    if pair250:
        return "both_endpoint_evidence_only_in_250m_diagnostic"
    if nearby_pair250:
        return "nearby_descriptor_pair_exists_but_not_same_qualified_path"
    return "descriptor_pair_not_found_in_250m_search"


def main():
    config = json.loads((ROOT / "configs/risk/endpoint_offset_diagnostics.json").read_text(encoding="utf-8"))
    source = load_script("35_audit_endpoint_descriptor_semantics")
    refiner = load_script("33_audit_via_way_and_endpoint_witnesses")
    router, builder = load_script("24_reconstruct_major_road_routes"), load_script("09_build_road_units")
    source_folder = ROOT / "data/processed/endpoint_descriptor_audit_v1"
    previous_path = source_folder / "audit.json"
    previous = json.loads(previous_path.read_text(encoding="utf-8"))
    if previous["config"] != json.loads((ROOT / "configs/risk/endpoint_descriptor_audit.json").read_text(encoding="utf-8")):
        raise ValueError("Typed descriptor configuration changed")
    radius = config["diagnostic_search_radius_m"]
    thresholds = config["comparison_thresholds_m"]
    if thresholds != [30., 50., 100., 250.] or thresholds[-1] > radius:
        raise ValueError("Review comparison thresholds explicitly before changing diagnostics")
    edge_path = ROOT / "data/processed/osm_20250101/road_edges.parquet"
    source_audit = json.loads((ROOT / "data/processed/route_source_evidence_v1/audit.json").read_text(encoding="utf-8"))
    if router.file_sha256(edge_path) != source_audit["osm_edges_sha256"]:
        raise ValueError("OSM geometry changed")
    node_path = ROOT / "data/processed/osm_20250101/road_nodes.parquet"
    if router.file_sha256(node_path) != previous["physical_node_parquet_sha256"]:
        raise ValueError("OSM nodes changed")
    physical = builder.physical_roads(gpd.read_parquet(edge_path))
    nodes = gpd.read_parquet(node_path)
    node_geometries = nodes.geometry.to_dict()
    target_nodes, tables, input_hashes = set(), {}, {}
    for year in config["years"]:
        point_path = ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet"
        endpoint_path = ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"
        team_path = source_folder / f"typed_endpoint_team_review_{year}.parquet"
        points, endpoints, teams = gpd.read_parquet(point_path), gpd.read_parquet(endpoint_path), pd.read_parquet(team_path)
        for label, path in [("annual_points", point_path), ("endpoints", endpoint_path)]:
            if router.file_sha256(path) != previous["input_sha256"][str(year)][label]:
                raise ValueError("Official endpoint or point source changed")
        selected = endpoints.loc[endpoints.count_point_id.isin(teams.count_point_id)].copy()
        _pi, ni = nodes.sindex.query(selected.geometry, predicate="dwithin", distance=radius)
        target_nodes.update(int(nodes.index[index]) for index in ni)
        tables[year] = points, selected, teams
        input_hashes[str(year)] = {"points": router.file_sha256(point_path), "endpoints": router.file_sha256(endpoint_path), "team_review": router.file_sha256(team_path)}
    relevant_edges = physical.loc[physical.u.isin(target_nodes) | physical.v.isin(target_nodes)]
    requested_ways = {int(value) for row in relevant_edges.itertuples() for value in builder.tag_values(row.osmid)}
    manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    pbf_path = ROOT / manifest["file"]
    if router.file_sha256(pbf_path) != manifest["sha256"] or manifest["sha256"] != previous["pbf_sha256"]:
        raise ValueError("PBF source changed")
    print(f"[端点偏移诊断] {len(target_nodes)}个真实节点、{len(requested_ways)}个原始way，搜索仅供比较", flush=True)
    buffer = pbf_path.read_bytes()
    ways = refiner.read_member_ways(buffer, requested_ways)
    node_tags = {}
    processor = osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.NODE)
    processor.with_filter(osmium.filter.IdFilter(target_nodes))
    for node in processor:
        node_tags[int(node.id)] = dict(node.tags)
    incident_ways = defaultdict(dict)
    for way_id, way in ways.items():
        for node_id in set(way["node_refs"]) & target_nodes:
            incident_ways[node_id][way_id] = way
    boundary_path = ROOT / "data/processed/london_lad_dec2024_bfe.parquet"
    if router.file_sha256(boundary_path) != previous["boundary_parquet_sha256"]:
        raise ValueError("Official boundary changed")
    boundary = shapely.union_all(gpd.read_parquet(boundary_path).geometry.boundary.array)
    trace_path = ROOT / "data/processed/experimental_turn_audit_v1/physical_raw_trace_audit.parquet"
    if router.file_sha256(trace_path) != previous["physical_raw_trace_sha256"]:
        raise ValueError("Raw route traces changed")
    traces = {row.physical_edge_id: json.loads(row.segments_json) for row in pd.read_parquet(trace_path).itertuples()}
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    parse_refs = load_script("18_audit_aadf_road_corridors").road_refs
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "diagnostic_original_way_node_tags.json").write_text(json.dumps({
        "pbf_sha256": manifest["sha256"], "requested_way_ids": sorted(requested_ways), "ways": [ways[key] for key in sorted(ways)],
        "requested_node_ids": sorted(target_nodes), "node_tags": [{"node_id": key, "tags": value} for key, value in sorted(node_tags.items())]},
        ensure_ascii=False, indent=2), encoding="utf-8")
    summaries = []
    for year in config["years"]:
        points, endpoints, teams = tables[year]
        point_lookup = points.set_index("count_point_id")
        endpoint_lookup = endpoints.set_index(["count_point_id", "source_endpoint"])
        descriptor_info, node_witnesses, endpoint_rows, candidate_name_rows = {}, {}, [], []
        for row in endpoints.itertuples():
            point = point_lookup.loc[row.count_point_id]
            indexes = nodes.sindex.query(row.geometry, predicate="dwithin", distance=radius)
            node_ids = {int(nodes.index[index]) for index in indexes}
            local_ways = {key: way for node_id in node_ids for key, way in incident_ways[node_id].items()}
            target_refs = parse_refs(point.road_name)
            for label, text in [("named_start", point.start_junction_road_name), ("named_end", point.end_junction_road_name)]:
                info = source.descriptor(text, point.road_name)
                key = row.count_point_id, row.source_endpoint, label
                descriptor_info[key] = info
                matched = source.raw_node_witnesses(info, target_refs, node_ids, local_ways, node_tags)
                for witness in matched:
                    witness["official_endpoint_distance_m"] = float(row.geometry.distance(node_geometries[witness["osm_node_id"]]))
                node_witnesses[key] = matched
                distance = None
                if info["kind"] == "local_authority_boundary":
                    distance = float(row.geometry.distance(boundary))
                elif info["kind"] == "explicit_coordinates":
                    distance = float(row.geometry.distance(Point(*projection.transform(info["longitude"], info["latitude"]))))
                elif matched:
                    distance = min(w["official_endpoint_distance_m"] for w in matched)
                endpoint_rows.append({"count_point_id": row.count_point_id, "year": year, "source_endpoint": row.source_endpoint,
                                      "expected_label": label, "original_text": str(text), "descriptor_kind": info["kind"],
                                      "nearest_descriptor_evidence_distance_m": distance, "node_witness_count_in_search": len(matched),
                                      "nearest_within_30m": distance is not None and distance <= 30,
                                      "nearest_within_50m": distance is not None and distance <= 50,
                                      "nearest_within_100m": distance is not None and distance <= 100,
                                      "nearest_within_250m": distance is not None and distance <= radius,
                                      "baseline_candidate_promoted": False})
                if info["kind"] == "street_name":
                    for node_id in sorted(node_ids):
                        at_node = incident_ways[node_id]
                        if not any(target_refs & parse_refs(way["tags"].get("ref")) for way in at_node.values()):
                            continue
                        for way_id, way in sorted(at_node.items()):
                            if target_refs & parse_refs(way["tags"].get("ref")):
                                continue
                            for field in ["name", "official_name", "alt_name", "name:en"]:
                                if way["tags"].get(field):
                                    candidate_name_rows.append({"count_point_id": row.count_point_id, "year": year,
                                        "source_endpoint": row.source_endpoint, "expected_name": str(text), "osm_node_id": node_id,
                                        "way_id": way_id, "name_field": field, "original_osm_name": way["tags"][field],
                                        "node_distance_m": float(row.geometry.distance(node_geometries[node_id])),
                                        "candidate_name_accepted": False})
        endpoint_table = pd.DataFrame(endpoint_rows)
        endpoint_table.to_parquet(OUT / f"endpoint_offset_evidence_{year}.parquet", index=False)
        pd.DataFrame(candidate_name_rows).to_csv(OUT / f"nearby_original_street_names_{year}.csv", index=False, encoding="utf-8-sig")
        (OUT / f"raw_node_descriptor_witnesses_{year}.json").write_text(json.dumps([
            {"count_point_id": key[0], "source_endpoint": key[1], "expected_label": key[2], "witnesses": value}
            for key, value in sorted(node_witnesses.items())], ensure_ascii=False, indent=2), encoding="utf-8")
        route_path = ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_routes_{year}.parquet"
        interval_path = ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet"
        refined_path = ROOT / f"data/processed/via_way_endpoint_audit_v1/route_refined_findings_{year}.parquet"
        for label, path in [("experimental_routes", route_path), ("experimental_intervals", interval_path), ("refined_findings", refined_path)]:
            if router.file_sha256(path) != previous["input_sha256"][str(year)][label]:
                raise ValueError("Candidate input changed since typed endpoint audit")
            input_hashes[str(year)][label] = router.file_sha256(path)
        routes = gpd.read_parquet(route_path).set_index("route_id")
        intervals = pd.read_parquet(interval_path)
        by_route = {key: group for key, group in intervals.groupby("route_id")}
        refined = pd.read_parquet(refined_path)
        comparisons = []
        for row in refined.itertuples():
            route = routes.loc[row.route_id]
            reached, route_length = refiner.reached_node_measures(by_route[row.route_id], traces, .00001)
            qualified = row.candidate_passes_geometric_checks and row.combined_edge_and_static_turn_status == "no_conflict_in_supported_static_checks"
            for threshold in thresholds:
                flags, nearby_flags = {}, {}
                for side in ["source_first", "source_last"]:
                    window = source.path_endpoint_window(route.geometry, side, threshold)
                    end = endpoint_lookup.loc[(row.count_point_id, side)].geometry
                    for label in ["named_start", "named_end"]:
                        key = row.count_point_id, side, label
                        info = descriptor_info[key]
                        matched = node_witnesses[key]
                        if info["kind"] == "local_authority_boundary":
                            nearby = end.distance(boundary) <= threshold
                            support = nearby and window.intersects(boundary)
                        elif info["kind"] == "explicit_coordinates":
                            stated = Point(*projection.transform(info["longitude"], info["latitude"]))
                            actual = shapely.get_point(next(iter(route.geometry.geoms)), 0) if side == "source_first" else shapely.get_point(list(route.geometry.geoms)[-1], -1)
                            nearby = end.distance(stated) <= threshold
                            support = nearby and actual.distance(stated) <= threshold
                        else:
                            nearby = any(w["official_endpoint_distance_m"] <= threshold for w in matched)
                            support = bool(node_evidence_within(matched, reached, route_length, side, threshold))
                        flags[(side, label)], nearby_flags[(side, label)] = support, nearby
                pair = ((flags[("source_first", "named_start")] and flags[("source_last", "named_end")]) or
                        (flags[("source_first", "named_end")] and flags[("source_last", "named_start")]))
                nearby_pair = ((nearby_flags[("source_first", "named_start")] and nearby_flags[("source_last", "named_end")]) or
                               (nearby_flags[("source_first", "named_end")] and nearby_flags[("source_last", "named_start")]))
                comparisons.append({"route_id": row.route_id, "count_point_id": row.count_point_id, "year": year,
                                    "diagnostic_threshold_m": threshold, "qualified_candidate": qualified,
                                    "both_descriptor_evidence_on_actual_candidate": bool(pair), "nearby_pair_exists": bool(nearby_pair),
                                    "baseline_candidate_promoted": False})
        comparison = pd.DataFrame(comparisons)
        comparison.to_parquet(OUT / f"candidate_distance_comparison_{year}.parquet", index=False)
        links = []
        for point_id, group in comparison.groupby("count_point_id"):
            qualified = group.loc[group.qualified_candidate]
            supports = {threshold: bool(qualified.loc[qualified.diagnostic_threshold_m.eq(threshold), "both_descriptor_evidence_on_actual_candidate"].any()) for threshold in thresholds}
            near = bool(group.loc[group.diagnostic_threshold_m.eq(radius), "nearby_pair_exists"].any())
            link = {"count_point_id": point_id, "year": year, "has_qualified_candidate": not qualified.empty,
                    "nearby_descriptor_pair_in_250m": near,
                    "diagnostic_status": classify_missing_pair(not qualified.empty, *[supports[t] for t in thresholds], near),
                    "baseline_candidate_promoted": False, "manual_review_completed": False}
            link.update({f"pair_evidence_at_{int(t)}m_diagnostic": supports[t] for t in thresholds})
            links.append(link)
        link_table = pd.DataFrame(links).merge(teams[["count_point_id", "road_name", "start_junction_text", "end_junction_text"]], on="count_point_id", validate="one_to_one")
        baseline_ids = set(teams.loc[teams.qualified_candidate_with_both_descriptor_evidence_count.gt(0), "count_point_id"])
        if set(link_table.loc[link_table.pair_evidence_at_30m_diagnostic, "count_point_id"]) != baseline_ids:
            raise ValueError("Expanded evidence changed the baseline 30m findings; inspect before publishing")
        link_table.to_parquet(OUT / f"link_offset_diagnosis_{year}.parquet", index=False)
        link_table.to_csv(OUT / f"link_offset_diagnosis_{year}.csv", index=False, encoding="utf-8-sig")
        summary = {"year": year, "review_links": len(link_table), "link_status_counts": link_table.diagnostic_status.value_counts().to_dict(),
                   "links_with_pair_evidence_by_diagnostic_distance": {str(int(t)): int(link_table[f"pair_evidence_at_{int(t)}m_diagnostic"].sum()) for t in thresholds},
                   "baseline_promotions": 0}
        summaries.append(summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    audit = {"config": config, "typed_endpoint_audit_sha256": router.file_sha256(previous_path), "pbf_sha256": manifest["sha256"],
             "requested_ways": len(requested_ways), "ways_found": len(ways), "requested_nodes": len(target_nodes), "nodes_found": len(node_tags),
             "input_sha256": input_hashes, "years": summaries, "baseline_threshold_unchanged": True, "baseline_promotions": 0}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 端点位置差异与搜索距离诊断", "", "在原有25条短环岛实验上比较30/50/100/250米的证据搜索窗口；正式端点、计数点与路径匹配距离仍30米。没有重新生成候选、补写名称或把扩大窗口的结果纳入正式链路。", "",
             "| 年份 | 原30米双端证据链路 | 50米诊断 | 100米诊断 | 250米诊断 |", "| --- | ---: | ---: | ---: | ---: |"]
    for summary in summaries:
        counts = summary["links_with_pair_evidence_by_diagnostic_distance"]
        lines.append(f"| {summary['year']} | {counts['30']} | {counts['50']} | {counts['100']} | {counts['250']} |")
    lines += ["", "## 原始证据与限制", "", "道路编号和街名仍要求原始way在同一个真实节点连接，街名仍为完整精确名称，不使用编辑距离或缩写猜测。候选还必须实际经过该节点，沿路径距相应首/尾不超过诊断阈值。扩大搜索发现附近路口但不在同一合格路径上的情况单列。",
              "行政边界继续使用官方ONS 2024年12月边界，要求路径相应首/尾窗口与边界相交；明确坐标只验证位置。30米结果必须与上一阶段逐链路名单完全一致，扩大搜索不能悄悄改变基线。",
              "相似或不同街名只列原始标签和way/node ID供查看，不作自动采纳，不把当期名称差异推断为历史改名。未找到证据仅表示在当前原件与搜索范围内未找到，不能证明路口不存在。",
              "", "逐年原因分类：", ""]
    lines += [f"- {s['year']}：`{json.dumps(s['link_status_counts'], ensure_ascii=False)}`" for s in summaries]
    lines += ["", "产物 `data/processed/endpoint_offset_diagnostics_v1/`：原始way/node标签、每个端点与描述的最近证据距离、原始街名清单、逐候选距离比较和逐链路诊断。",
              "复现：`.venv/Scripts/python.exe scripts/37_diagnose_endpoint_offsets.py`。正式阈值与交通量赋值无变更；诊断距离更大不等于匹配准确率提高。", ""]
    (ROOT / "docs/endpoint_offset_diagnostics.md").write_text("\n".join(lines), encoding="utf-8")
    print("ENDPOINT OFFSET DIAGNOSTICS COMPLETED (baseline unchanged)")


if __name__ == "__main__":
    main()
