"""四条链路12/120路径枚举比较，保持原始端点与短环岛实验源边集合。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import osmium
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import Point

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/targeted_route_search_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def choose_status(baseline_pair, expanded_pair, searches_exhausted):
    if expanded_pair and not baseline_pair:
        return "additional_qualified_endpoint_candidate_found_in_expanded_search"
    if expanded_pair:
        return "qualified_endpoint_candidate_present_at_both_limits"
    return "no_qualified_endpoint_candidate_in_exhausted_graph_search" if searches_exhausted else "no_qualified_endpoint_candidate_found_search_still_limited"


def compare_endpoint_evidence(route, reached, route_length, raw_witnesses, descriptor_rows, boundary, projection, threshold, semantic, offsets):
    flags, witnesses = {}, []
    for side in ["source_first", "source_last"]:
        window = semantic.path_endpoint_window(route["geometry"], side, threshold)
        for label in ["named_start", "named_end"]:
            key = side, label
            item = descriptor_rows[key]
            if item.descriptor_kind == "local_authority_boundary":
                flags[key] = pd.notna(item.nearest_descriptor_evidence_distance_m) and item.nearest_descriptor_evidence_distance_m <= threshold and window.intersects(boundary)
            elif item.descriptor_kind == "explicit_coordinates":
                parsed = semantic.descriptor(item.original_text, route["reference"])
                stated = Point(*projection.transform(parsed["longitude"], parsed["latitude"]))
                actual = shapely.get_point(next(iter(route["geometry"].geoms)), 0) if side == "source_first" else shapely.get_point(list(route["geometry"].geoms)[-1], -1)
                flags[key] = item.nearest_descriptor_evidence_distance_m <= threshold and actual.distance(stated) <= threshold
            else:
                matching = offsets.node_evidence_within(raw_witnesses.get(key, []), reached, route_length, side, threshold)
                flags[key] = bool(matching)
                witnesses.extend({"source_endpoint": side, "expected_label": label, **w} for w in matching)
    pair = ((flags[("source_first", "named_start")] and flags[("source_last", "named_end")]) or
            (flags[("source_first", "named_end")] and flags[("source_last", "named_start")]))
    return bool(pair), witnesses


def main():
    config = json.loads((ROOT / "configs/risk/targeted_route_search.json").read_text(encoding="utf-8"))
    router, builder = load_script("24_reconstruct_major_road_routes"), load_script("09_build_road_units")
    connector = load_script("29_experiment_short_roundabout_connectors")
    direction = load_script("26_diagnose_major_road_routes")
    turns = load_script("31_audit_experimental_turn_restrictions")
    via = load_script("33_audit_via_way_and_endpoint_witnesses")
    semantic, offsets = load_script("35_audit_endpoint_descriptor_semantics"), load_script("37_diagnose_endpoint_offsets")
    route_config = json.loads((ROOT / "configs/risk/major_road_routes.json").read_text(encoding="utf-8"))
    experiment_audit_path = ROOT / "data/processed/short_roundabout_experiment_v1/audit.json"
    experiment = json.loads(experiment_audit_path.read_text(encoding="utf-8"))
    baseline_path = ROOT / "data/processed/major_road_routes_v1/audit.json"
    baseline_sha = router.file_sha256(baseline_path)
    if baseline_sha != experiment["baseline_audit_sha256"] or route_config != experiment["baseline_route_config"]:
        raise ValueError("Baseline inputs changed")
    if route_config["endpoint_accept_distance_m"] != config["routing_endpoint_distance_m"] or route_config["max_enumerated_paths_per_reference"] != config["comparison_path_limits"][0]:
        raise ValueError("Comparison must start at the actual baseline configuration")
    offset_folder = ROOT / "data/processed/endpoint_offset_diagnostics_v1"
    offset_audit_path = offset_folder / "audit.json"
    offset_audit = json.loads(offset_audit_path.read_text(encoding="utf-8"))
    if config["endpoint_evidence_comparison_m"][-1] > offset_audit["config"]["diagnostic_search_radius_m"]:
        raise ValueError("Stored endpoint witness search is too narrow")
    edge_path = ROOT / "data/processed/osm_20250101/road_edges.parquet"
    source = json.loads((ROOT / "data/processed/route_source_evidence_v1/audit.json").read_text(encoding="utf-8"))
    if router.file_sha256(edge_path) != source["osm_edges_sha256"]:
        raise ValueError("OSM source edges changed")
    print("[定向搜索] 原端点30米和相同短环岛源边，独立比较12/120条路径", flush=True)
    directed = builder.directed_road_sources(gpd.read_parquet(edge_path))
    physical = directed.drop_duplicates("physical_edge_id").reset_index(drop=True)
    nodes = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_nodes.parquet")
    graphs, records = router.build_reference_graphs(physical, nodes, route_config["geometry_node_tolerance_m"])
    flags = direction.direction_evidence(directed, physical)
    refs = load_script("18_audit_aadf_road_corridors").road_refs
    interval_rows, route_rows, search_rows, all_parts, inputs = [], [], [], {}, {}
    endpoint_sources = {}
    for year in config["years"]:
        point_path = ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet"
        endpoint_path = ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"
        candidate_path = ROOT / f"data/processed/major_road_endpoint_candidates_v1/all_endpoint_road_candidates_{year}.parquet"
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        for label, path in [("annual_points", point_path), ("official_endpoints", endpoint_path), ("endpoint_candidates", candidate_path)]:
            if router.file_sha256(path) != baseline["input_sha256"][str(year)][label]:
                raise ValueError("Original route input changed")
        connector_path = ROOT / f"data/processed/major_road_diagnostics_v1/failed_link_diagnosis_{year}.parquet"
        if router.file_sha256(connector_path) != experiment["input_sha256"][str(year)]["failure_diagnosis"]:
            raise ValueError("Experimental connector diagnosis changed")
        inputs[str(year)] = {"official_points": router.file_sha256(point_path), "official_endpoints": router.file_sha256(endpoint_path),
                             "endpoint_candidates": router.file_sha256(candidate_path), "connector_diagnosis": router.file_sha256(connector_path)}
        points, endpoints = gpd.read_parquet(point_path).set_index("count_point_id"), gpd.read_parquet(endpoint_path)
        candidates = pd.read_parquet(candidate_path)
        accepted = candidates.loc[candidates.road_reference_agrees & candidates.distance_m.le(30)]
        by_endpoint = {key: group.physical_edge_id.tolist() for key, group in accepted.groupby("endpoint_id")}
        pairs = {key: group.set_index("source_endpoint") for key, group in endpoints.groupby("count_point_id")}
        failed = pd.read_parquet(connector_path).set_index("count_point_id")
        for point_id in config["target_count_point_ids"]:
            point, pair = points.loc[point_id], pairs[point_id]
            connector_ids = json.loads(failed.loc[point_id, "missing_reference_edge_ids_json"])
            for limit in config["comparison_path_limits"]:
                print(f"[定向搜索] {year} CP {point_id} 枚举上限{limit}", flush=True)
                for reference in sorted(refs(point.road_name)):
                    temporary_graphs, temporary_records = connector.extend_reference_graph(router, graphs, records, physical, nodes, reference, connector_ids, .1)
                    routes, searches = router.route_link(temporary_graphs, temporary_records, {reference},
                        pair.loc["source_first", "geometry"], pair.loc["source_last", "geometry"],
                        by_endpoint[f"{year}/{point_id}/source_first"], by_endpoint[f"{year}/{point_id}/source_last"],
                        point.geometry, float(point.reported_link_length_m), route_config | {"max_enumerated_paths_per_reference": limit})
                    search_rows.extend({"year": year, "count_point_id": point_id, "path_limit": limit, **row} for row in searches)
                    for route in routes:
                        parts = route.pop("parts")
                        missing_length = sum(abs(p["to_m"] - p["from_m"]) for p in parts if p["physical_edge_id"] in connector_ids)
                        if not 0 < missing_length <= 50.000001:
                            continue
                        # Include limit in identity: identical candidates at both limits remain separately comparable.
                        text = f"{year}/{point_id}/{limit}/" + route["source_intervals_signature"]
                        route_id = "search_" + hashlib.sha256(text.encode()).hexdigest()[:24]
                        all_parts[route_id] = parts
                        route_rows.append({"route_id": route_id, "year": year, "count_point_id": point_id, "path_limit": limit,
                                           **route, **direction.inspect_route_direction(pd.DataFrame(parts), flags),
                                           "missing_reference_length_m": missing_length, "baseline_candidate_promoted": False})
                        interval_rows.extend({"route_id": route_id, "year": year, "count_point_id": point_id,
                                              "path_limit": limit, "sequence": sequence, **part} for sequence, part in enumerate(parts))
        endpoint_sources[year] = points, pairs
    target_edges = {p["physical_edge_id"] for parts in all_parts.values() for p in parts}
    selected = physical.loc[physical.physical_edge_id.isin(target_edges)]
    way_ids_by_edge = {row.physical_edge_id: [int(v) for v in builder.tag_values(row.osmid)] for row in selected.itertuples()}
    requested_ways = {key for values in way_ids_by_edge.values() for key in values}
    pbf_manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    pbf_path = ROOT / pbf_manifest["file"]
    if router.file_sha256(pbf_path) != pbf_manifest["sha256"] or pbf_manifest["sha256"] != offset_audit["pbf_sha256"]:
        raise ValueError("Original PBF changed")
    buffer = pbf_path.read_bytes()
    original = turns.OriginalWaysAndRestrictions(requested_ways)
    original.apply_buffer(buffer, "pbf", locations=False)
    member_ids = {m["ref"] for r in original.relations for m in r["members"] if m["type"] == "w"}
    extra = via.read_member_ways(buffer, member_ids - set(original.ways))
    original.ways.update(extra)
    requested_nodes = {key for way in original.ways.values() for key in way["node_refs"]}
    locations = {}
    processor = osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.NODE)
    processor.with_filter(osmium.filter.IdFilter(requested_nodes))
    for node in processor:
        if node.location.valid():
            locations[int(node.id)] = (float(node.location.lon), float(node.location.lat))
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    xy = {key: projection.transform(*value) for key, value in locations.items()}
    traces = {row.physical_edge_id: turns.physical_trace(row, way_ids_by_edge[row.physical_edge_id], original.ways, xy, .1)
              for row in selected.itertuples()}
    raw_traces = {key: value.get("segments", []) for key, value in traces.items()}
    boundary_path = ROOT / "data/processed/london_lad_dec2024_bfe.parquet"
    typed_audit = json.loads((ROOT / "data/processed/endpoint_descriptor_audit_v1/audit.json").read_text(encoding="utf-8"))
    if router.file_sha256(boundary_path) != typed_audit["boundary_parquet_sha256"]:
        raise ValueError("Boundary source changed")
    boundary = shapely.union_all(gpd.read_parquet(boundary_path).geometry.boundary.array)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "raw_expanded_route_evidence.json").write_text(json.dumps({"pbf_sha256": pbf_manifest["sha256"],
        "target_way_ids": sorted(requested_ways), "ways": [original.ways[key] for key in sorted(original.ways)],
        "restriction_relations": original.relations, "node_locations_wgs84": [{"node_id": key, "longitude": lon, "latitude": lat}
          for key, (lon, lat) in sorted(locations.items())]}, ensure_ascii=False, indent=2), encoding="utf-8")
    pd.DataFrame(interval_rows).to_parquet(OUT / "source_intervals.parquet", index=False)
    pd.DataFrame(search_rows).to_parquet(OUT / "search_termination.parquet", index=False)
    findings, detail_rows = [], []
    for route in route_rows:
        year, point_id, route_id = route["year"], route["count_point_id"], route["route_id"]
        parts = pd.DataFrame(all_parts[route_id]).assign(sequence=range(len(all_parts[route_id])))
        segments, reasons = turns.trace_intervals(parts, traces, .00001)
        forward = via.check_order(segments, original.relations, original.ways, reasons, turns.evaluate_relation)
        reversed_segments = [{"a": s["b"], "b": s["a"], "way_id": s["way_id"]} for s in reversed(segments)]
        reverse = via.check_order(reversed_segments, original.relations, original.ways, reasons, turns.evaluate_relation)
        statuses = []
        if route["all_edges_support_source_order"] and not route["self_loop_direction_unknown"]:
            statuses.append(forward["status"])
        if route["all_edges_support_reverse_order"] and not route["self_loop_direction_unknown"]:
            statuses.append(reverse["status"])
        no_conflict = "no_conflict_in_supported_static_checks" in statuses
        qualified = route["candidate_passes_geometric_checks"] and no_conflict and not reasons
        reached, length = via.reached_node_measures(parts, raw_traces, .00001)
        if abs(length - route["length_m"]) > .001:
            raise ValueError("Route source interval lengths disagree")
        witness_path = offset_folder / f"raw_node_descriptor_witnesses_{year}.json"
        descriptor_path = offset_folder / f"endpoint_offset_evidence_{year}.parquet"
        # Cache small per-year evidence after first access.
        cache_key = f"cache_{year}"
        if cache_key not in inputs:
            raw_witnesses = json.loads(witness_path.read_text(encoding="utf-8"))
            descriptor_table = pd.read_parquet(descriptor_path)
            inputs[cache_key] = ({(r["count_point_id"], r["source_endpoint"], r["expected_label"]): r["witnesses"] for r in raw_witnesses},
                                 {(r.count_point_id, r.source_endpoint, r.expected_label): r for r in descriptor_table.itertuples()})
            inputs[str(year)].update({"raw_endpoint_witnesses": router.file_sha256(witness_path), "endpoint_descriptors": router.file_sha256(descriptor_path)})
        raw_cache, descriptor_cache = inputs[cache_key]
        witnesses = {(side, label): raw_cache.get((point_id, side, label), []) for side in ["source_first", "source_last"] for label in ["named_start", "named_end"]}
        descriptor_rows = {(side, label): descriptor_cache[(point_id, side, label)] for side in ["source_first", "source_last"] for label in ["named_start", "named_end"]}
        evidence = {}
        for threshold in config["endpoint_evidence_comparison_m"]:
            found, _witness_rows = compare_endpoint_evidence(route, reached, length, witnesses, descriptor_rows, boundary, projection, threshold, semantic, offsets)
            evidence[f"pair_evidence_at_{int(threshold)}m"] = bool(found)
        findings.append({**route, "raw_trace_resolved": not reasons, "supported_static_checks_no_conflict": no_conflict,
                         "qualified_candidate": bool(qualified), **evidence, "full_turn_legality_verified": False})
        detail_rows.append({"route_id": route_id, "raw_segments": segments, "trace_reasons": reasons, "forward": forward, "reverse": reverse})
    routes_frame = gpd.GeoDataFrame(findings, geometry="geometry", crs=27700)
    routes_frame.to_parquet(OUT / "targeted_route_findings.parquet", index=False)
    (OUT / "static_turn_details.json").write_text(json.dumps(detail_rows, ensure_ascii=False, indent=2), encoding="utf-8")
    links = []
    searches_table = pd.DataFrame(search_rows)
    previous_routes = {}
    for year in config["years"]:
        previous_routes[year] = gpd.read_parquet(ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_routes_{year}.parquet")
        for point_id in config["target_count_point_ids"]:
            group = routes_frame.loc[routes_frame.year.eq(year) & routes_frame.count_point_id.eq(point_id)]
            small, large = [group.loc[group.path_limit.eq(limit)] for limit in config["comparison_path_limits"]]
            old = previous_routes[year].loc[previous_routes[year].count_point_id.eq(point_id)]
            if set(old.source_intervals_signature) != set(small.source_intervals_signature):
                raise ValueError("12-path reconstruction does not reproduce previous experiment")
            if not set(small.source_intervals_signature) <= set(large.source_intervals_signature):
                raise ValueError("Expanded search lost previous candidates")
            ending = searches_table.loc[searches_table.year.eq(year) & searches_table.count_point_id.eq(point_id) & searches_table.path_limit.eq(config["comparison_path_limits"][-1])]
            exhausted = bool(ending.search_exhausted.all())
            small30 = bool((small.qualified_candidate & small.pair_evidence_at_30m).any())
            large30 = bool((large.qualified_candidate & large.pair_evidence_at_30m).any())
            point = endpoint_sources[year][0].loc[point_id]
            links.append({"year": year, "count_point_id": point_id, "road_name": point.road_name,
                          "candidates_at_12": len(small), "candidates_at_120": len(large),
                          "qualified_candidates_at_12": int(small.qualified_candidate.sum()), "qualified_candidates_at_120": int(large.qualified_candidate.sum()),
                          "qualified_pair_evidence_30m_at_12": small30, "qualified_pair_evidence_30m_at_120": large30,
                          "qualified_pair_evidence_250m_at_120": bool((large.qualified_candidate & large.pair_evidence_at_250m).any()),
                          "expanded_search_exhausted": exhausted, "diagnosis": choose_status(small30, large30, exhausted),
                          "baseline_candidate_promoted": False, "full_turn_legality_verified": False})
    link_table = pd.DataFrame(links)
    link_table.to_parquet(OUT / "targeted_link_comparison.parquet", index=False)
    link_table.to_csv(OUT / "targeted_link_comparison.csv", index=False, encoding="utf-8-sig")
    inputs = {key: value for key, value in inputs.items() if not key.startswith("cache_")}
    if router.file_sha256(baseline_path) != baseline_sha:
        raise ValueError("Baseline audit unexpectedly changed")
    audit = {"config": config, "baseline_audit_sha256": baseline_sha, "experiment_audit_sha256": router.file_sha256(experiment_audit_path),
             "endpoint_offset_audit_sha256": router.file_sha256(offset_audit_path), "pbf_sha256": pbf_manifest["sha256"], "input_sha256": inputs,
             "physical_source_edges": len(selected), "source_ways_requested": len(requested_ways),
             "source_ways_found": len(set(original.ways) & requested_ways), "related_restrictions": len(original.relations),
             "resolved_physical_traces": sum(row["resolved"] for row in traces.values()),
             "link_comparisons": links, "baseline_promotions": 0, "baseline_unchanged": True}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 四条链路的路径枚举上限比较", "", "保持官方端点吸附30米、原有道路编号及相同已核验短环岛连接源边，独立比较每编号12/120条候选上限。新增候选重新从原始way节点还原，并补查全部相关限制关系；不把原有候选的静态检查直接继承给新候选。", "",
             "| 年份 | 计数点 | 12条上限保存候选 | 120条上限保存候选 | 原/新合格候选 | 新搜索穷尽 | 同一合格候选双端证据30m/250m |",
             "| --- | --- | ---: | ---: | --- | --- | --- |"]
    for row in links:
        lines.append(f"| {row['year']} | {row['count_point_id']} | {row['candidates_at_12']} | {row['candidates_at_120']} | {row['qualified_candidates_at_12']}/{row['qualified_candidates_at_120']} | {row['expanded_search_exhausted']} | {row['qualified_pair_evidence_30m_at_120']}/{row['qualified_pair_evidence_250m_at_120']} |")
    lines += ["", "合格候选仅指通过原几何、源边方向、原始节点链及支持范围内静态禁转检查，不等于完整合法通行或最终链路。新候选仍不采纳、不赋交通量。",
              "双端30米证据与250米诊断分别报告；后者不能替代正式阈值。穷尽只限当前同编号+指定短环岛源边图及现有端点吸附，不代表现实道路所有可行路径。",
              "12条重建必须复现上一阶段来源区间签名，120条集合必须保留12条集合；原始基线审计哈希前后保持一致。", "",
              "CP17676（A5109）与CP46817（A222）在原12条上限时没有同一合格候选双端30米证据，扩大枚举后找到；两年结论一致。这说明所选案例存在候选截断遗漏，不能据此直接修改全体正式路径上限或宣布完整合法性。",
              "CP36120（A4）扩大后枚举24条即因search_length_budget停止，仍未穷尽，并非达到120条上限；CP46121（A4）在当前允许源边图及端点吸附下只有1条路径，搜索穷尽仍无双端证据。", "",
              "复现：`.venv/Scripts/python.exe scripts/38_audit_targeted_route_search.py`；产物 `data/processed/targeted_route_search_v1/`；配置 `configs/risk/targeted_route_search.json`。",
              "读回证据重放及四例图：`.venv/Scripts/python.exe scripts/39_review_targeted_route_search.py`；验证记录 `reports/targeted-route-search-verification.json`；图 `reports/targeted_route_search_2025.png` 与同名CSV。图例中的附近见证不代表候选已实际到达，是否双端成立按同一合格路径判定。", ""]
    (ROOT / "docs/targeted_route_search_audit.md").write_text("\n".join(lines), encoding="utf-8")
    print(link_table.to_string(index=False), flush=True)
    print("TARGETED ROUTE SEARCH AUDIT COMPLETED (baseline unchanged)")


if __name__ == "__main__":
    main()
