"""补查简化前节点，核验剩余两条链路的端点必要条件和长度截断下界。"""

from __future__ import annotations

import importlib.util
import json
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

import geopandas as gpd
import networkx as nx
import osmium
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import LineString, Point

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/unresolved_endpoint_feasibility_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def remaining_path_length_lower_bound(first_rejected_weight, endpoint_accept_m):
    """Sorted graph weights include two terminal snaps, each at most accept_m."""
    return float(first_rejected_weight) - 2 * endpoint_accept_m


def pair_necessary_condition(flags):
    """A necessary condition only: each descriptor must have a nearby witness."""
    return bool((flags[("source_first", "named_start")] and flags[("source_last", "named_end")]) or
                (flags[("source_first", "named_end")] and flags[("source_last", "named_start")]))


def ring_components(ways, local_node_ids):
    """Keep complete connected components of explicitly tagged roundabout/circular ways."""
    by_node = defaultdict(set)
    for key, way in ways.items():
        for node_id in way["node_refs"]:
            by_node[node_id].add(key)
    remaining = {key for node_id in local_node_ids for key in by_node.get(node_id, [])}
    components = []
    while remaining:
        pending, component = [min(remaining)], set()
        while pending:
            key = pending.pop()
            if key in component:
                continue
            component.add(key)
            pending.extend(neighbor for node_id in ways[key]["node_refs"] for neighbor in by_node[node_id] if neighbor not in component)
        remaining -= component
        components.append(sorted(component))
    return components


def collect_raw_nodes(buffer, endpoints, radius, projection):
    # Iterate all raw nodes: the earlier diagnostic only searched simplified-graph nodes.
    padded = gpd.GeoSeries(endpoints.geometry.buffer(radius + 2), crs=27700).to_crs(4326)
    minx, miny, maxx, maxy = padded.total_bounds
    centers = endpoints.geometry.tolist()
    found, scanned = {}, 0
    for node in osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.NODE):
        scanned += 1
        if not node.location.valid():
            continue
        lon, lat = node.location.lon, node.location.lat
        if not minx <= lon <= maxx or not miny <= lat <= maxy:
            continue
        x, y = projection.transform(lon, lat)
        if any((x - p.x) ** 2 + (y - p.y) ** 2 <= radius ** 2 for p in centers):
            found[int(node.id)] = {"node_id": int(node.id), "longitude": lon, "latitude": lat,
                                   "x": x, "y": y, "tags": dict(node.tags)}
    return found, scanned


def collect_ways(buffer, node_ids):
    incident, rings = {}, {}
    processor = osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.WAY)
    processor.with_filter(osmium.filter.KeyFilter("highway"))
    for way in processor:
        refs = [int(node.ref) for node in way.nodes]
        touches = not node_ids.isdisjoint(refs)
        ring = way.tags.get("junction") in {"roundabout", "circular"}
        if touches or ring:
            record = {"way_id": int(way.id), "node_refs": refs, "tags": dict(way.tags)}
            if touches:
                incident[int(way.id)] = record
            if ring:
                rings[int(way.id)] = record
    components = ring_components(rings, node_ids)
    return incident | {key: rings[key] for component in components for key in component}, components


def replay_search_stops(config, previous_audit, router, builder):
    connector = load_script("29_experiment_short_roundabout_connectors")
    route_config = json.loads((ROOT / "configs/risk/major_road_routes.json").read_text(encoding="utf-8"))
    experiment = json.loads((ROOT / "data/processed/short_roundabout_experiment_v1/audit.json").read_text(encoding="utf-8"))
    if route_config != experiment["baseline_route_config"]:
        raise ValueError("Route configuration changed")
    edge_path = ROOT / "data/processed/osm_20250101/road_edges.parquet"
    source = json.loads((ROOT / "data/processed/route_source_evidence_v1/audit.json").read_text(encoding="utf-8"))
    if router.file_sha256(edge_path) != source["osm_edges_sha256"]:
        raise ValueError("Physical road source changed")
    physical = builder.physical_roads(gpd.read_parquet(edge_path))
    nodes = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_nodes.parquet")
    graphs, records = router.build_reference_graphs(physical, nodes, route_config["geometry_node_tolerance_m"])
    previous_routes = pd.read_parquet(ROOT / "data/processed/targeted_route_search_v1/targeted_route_findings.parquet")
    previous_searches = pd.read_parquet(ROOT / "data/processed/targeted_route_search_v1/search_termination.parquet")
    summaries, rejected = [], []
    for year in config["years"]:
        for path, key in [(ROOT / f"data/processed/major_road_endpoint_candidates_v1/all_endpoint_road_candidates_{year}.parquet", "endpoint_candidates"),
                          (ROOT / f"data/processed/major_road_diagnostics_v1/failed_link_diagnosis_{year}.parquet", "connector_diagnosis")]:
            if router.file_sha256(path) != previous_audit["input_sha256"][str(year)][key]:
                raise ValueError("Original search input changed")
        points = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet").set_index("count_point_id")
        endpoints = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
        candidates = pd.read_parquet(ROOT / f"data/processed/major_road_endpoint_candidates_v1/all_endpoint_road_candidates_{year}.parquet")
        failures = pd.read_parquet(ROOT / f"data/processed/major_road_diagnostics_v1/failed_link_diagnosis_{year}.parquet").set_index("count_point_id")
        for cp in config["count_point_ids"]:
            pair, point = endpoints.loc[endpoints.count_point_id.eq(cp)].set_index("source_endpoint"), points.loc[cp]
            allowed = json.loads(failures.loc[cp, "missing_reference_edge_ids_json"])
            temp_graphs, temp_records = connector.extend_reference_graph(router, graphs, records, physical, nodes, "A4", allowed, .1)
            accepted = candidates.loc[candidates.road_reference_agrees & candidates.distance_m.le(30)]
            ids = [accepted.loc[accepted.endpoint_id.eq(f"{year}/{cp}/{side}"), "physical_edge_id"].tolist() for side in ["source_first", "source_last"]]
            graph = router.attach_endpoints(temp_graphs["A4"], temp_records, "A4", pair.loc["source_first", "geometry"], pair.loc["source_last", "geometry"], *ids, 30.)
            budget = float(point.reported_link_length_m) * route_config["maximum_search_length_ratio"] + route_config["maximum_search_extra_m"]
            max_length = float(point.reported_link_length_m) + max(route_config["length_review_absolute_tolerance_m"], float(point.reported_link_length_m) * route_config["length_review_relative_tolerance"])
            count, signatures, last_weight, first_rejected = 0, set(), -1., None
            reason = "exhausted_reference_paths"
            for path in nx.shortest_simple_paths(graph, ("terminal", "first"), ("terminal", "last"), weight="weight"):
                weight = sum(graph[a][b]["weight"] for a, b in pairwise(path))
                if weight + .000001 < last_weight:
                    raise ValueError("Paths are not sorted by graph weight")
                last_weight = weight
                parts = router.path_parts(graph, path)
                length = sum(abs(p["to_m"] - p["from_m"]) for p in parts)
                if weight > budget + 60.:
                    reason, first_rejected = "search_length_budget", weight
                    rejected.append({"year": year, "count_point_id": cp, "graph_weight_m": weight, "length_m": length,
                                     "parts": parts, "length_constraint_passes": length <= max_length})
                    break
                count += 1
                if count > previous_audit["config"]["comparison_path_limits"][-1]:
                    raise ValueError("This audit cannot silently expand the previous enumeration limit")
                if 0 < sum(abs(p["to_m"] - p["from_m"]) for p in parts if p["physical_edge_id"] in allowed) <= 50.000001:
                    signatures.add(json.dumps([[p["physical_edge_id"], round(p["from_m"], 6), round(p["to_m"], 6)] for p in parts], separators=(",", ":")))
            old = previous_routes.loc[previous_routes.year.eq(year) & previous_routes.count_point_id.eq(cp) & previous_routes.path_limit.eq(120)]
            old_stop = previous_searches.loc[previous_searches.year.eq(year) & previous_searches.count_point_id.eq(cp) & previous_searches.path_limit.eq(120)].iloc[0]
            if signatures != set(old.source_intervals_signature) or count != old_stop.enumerated_graph_paths or reason != old_stop.reason:
                raise ValueError("Search stop replay differs from previous evidence")
            bound = remaining_path_length_lower_bound(first_rejected, 30.) if first_rejected is not None else None
            summaries.append({"year": year, "count_point_id": cp, "enumerated_before_stop": count, "reason": reason,
                              "search_exhausted": reason == "exhausted_reference_paths", "first_rejected_graph_weight_m": first_rejected,
                              "remaining_route_length_lower_bound_m": bound, "maximum_geometrically_accepted_length_m": max_length,
                              "later_paths_excluded_by_length_bound": bool(bound is not None and bound > max_length),
                              "baseline_candidate_promoted": False})
    return summaries, rejected


def main():
    config = json.loads((ROOT / "configs/risk/unresolved_endpoint_audit.json").read_text(encoding="utf-8"))
    if config["accepted_endpoint_evidence_distance_m"] != 30. or config["raw_node_search_radius_m"] < 30. or config["baseline_promotions"] != 0:
        raise ValueError("Review the audit scope before changing the accepted evidence policy")
    router, builder = load_script("24_reconstruct_major_road_routes"), load_script("09_build_road_units")
    semantic = load_script("35_audit_endpoint_descriptor_semantics")
    prior_path = ROOT / "data/processed/targeted_route_search_v1/audit.json"
    prior = json.loads(prior_path.read_text(encoding="utf-8"))
    baseline = ROOT / "data/processed/major_road_routes_v1/audit.json"
    baseline_sha = router.file_sha256(baseline)
    if baseline_sha != prior["baseline_audit_sha256"]:
        raise ValueError("Baseline changed")
    manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    pbf = ROOT / manifest["file"]
    if router.file_sha256(pbf) != prior["pbf_sha256"]:
        raise ValueError("PBF changed")
    sources, inputs = {}, {}
    for year in config["years"]:
        ep = ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"
        pts = ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet"
        if router.file_sha256(ep) != prior["input_sha256"][str(year)]["official_endpoints"] or router.file_sha256(pts) != prior["input_sha256"][str(year)]["official_points"]:
            raise ValueError("Official source changed")
        sources[year] = (gpd.read_parquet(ep).loc[lambda r: r.count_point_id.isin(config["count_point_ids"])], gpd.read_parquet(pts).set_index("count_point_id"))
        inputs[str(year)] = {"official_endpoints": router.file_sha256(ep), "official_points": router.file_sha256(pts)}
    endpoints = pd.concat([pair[0] for pair in sources.values()], ignore_index=True)
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    buffer = pbf.read_bytes()
    print("[原始端点] 扫描全部原始节点，补查简化前的证据", flush=True)
    raw_nodes, scanned = collect_raw_nodes(buffer, endpoints, config["raw_node_search_radius_m"], projection)
    if scanned != manifest["pbf_contents"]["nodes"]:
        raise ValueError("Raw-node scan did not cover the registered original")
    ways, components = collect_ways(buffer, set(raw_nodes))
    # Complete ring coordinates, including member nodes outside the local circles.
    missing = {key for component in components for wid in component for key in ways[wid]["node_refs"]} - set(raw_nodes)
    if missing:
        for node in osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.NODE).with_filter(osmium.filter.IdFilter(missing)):
            x, y = projection.transform(node.location.lon, node.location.lat)
            raw_nodes[int(node.id)] = {"node_id": int(node.id), "longitude": node.location.lon, "latitude": node.location.lat,
                                       "x": x, "y": y, "tags": dict(node.tags)}
    simplified_ids = set(gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_nodes.parquet").index)
    boundaries_path = ROOT / "data/processed/london_lad_dec2024_bfe.parquet"
    boundary = shapely.union_all(gpd.read_parquet(boundaries_path).geometry.boundary.array)
    ref_parser = load_script("18_audit_aadf_road_corridors").road_refs
    checks, details, rings = [], [], []
    for index, component in enumerate(components):
        member_nodes = {key for wid in component for key in ways[wid]["node_refs"]}
        complete = member_nodes <= set(raw_nodes)
        if not complete:
            raise ValueError("Raw roundabout node coordinates missing")
        geoms = [LineString([(raw_nodes[key]["x"], raw_nodes[key]["y"]) for key in ways[wid]["node_refs"]]) for wid in component]
        geometry = shapely.union_all(geoms)
        rings.append({"component_id": index, "way_ids_json": json.dumps(component), "geometry": geometry,
                      "road_refs_json": json.dumps(sorted({ref for wid in component for ref in ref_parser(ways[wid]["tags"].get("ref"))})),
                      "baseline_candidate_promoted": False})
    for year, (eps, points) in sources.items():
        for cp in config["count_point_ids"]:
            point = points.loc[cp]
            flags = {}
            for endpoint in eps.loc[eps.count_point_id.eq(cp)].itertuples():
                nearby = {key for key, row in raw_nodes.items() if Point(row["x"], row["y"]).distance(endpoint.geometry) <= config["raw_node_search_radius_m"]}
                for label, text in [("named_start", point.start_junction_road_name), ("named_end", point.end_junction_road_name)]:
                    info = semantic.descriptor(text, point.road_name)
                    witnesses = semantic.raw_node_witnesses(info, ref_parser(point.road_name), nearby, ways, {key: raw_nodes[key]["tags"] for key in nearby})
                    for witness in witnesses:
                        raw = raw_nodes[witness["osm_node_id"]]
                        witness.update({"official_endpoint_distance_m": Point(raw["x"], raw["y"]).distance(endpoint.geometry), "retained_in_simplified_graph": witness["osm_node_id"] in simplified_ids})
                    nearest = min((w["official_endpoint_distance_m"] for w in witnesses), default=None)
                    boundary_distance = endpoint.geometry.distance(boundary) if info["kind"] == "local_authority_boundary" else None
                    necessary = (boundary_distance is not None and boundary_distance <= 30.) or any(w["official_endpoint_distance_m"] <= 30. for w in witnesses)
                    flags[(endpoint.source_endpoint, label)] = necessary
                    checks.append({"year": year, "count_point_id": cp, "source_endpoint": endpoint.source_endpoint, "expected_label": label,
                                   "original_text": text, "descriptor_kind": info["kind"], "raw_nodes_within_search": len(nearby),
                                   "raw_witness_count": len(witnesses), "nearest_raw_witness_m": nearest,
                                   "nearest_boundary_m": boundary_distance, "necessary_30m_evidence_exists": necessary,
                                   "witnesses_not_retained_in_simplified_graph": sum(not w["retained_in_simplified_graph"] for w in witnesses)})
                    details.append({"year": year, "count_point_id": cp, "source_endpoint": endpoint.source_endpoint, "expected_label": label, "witnesses": witnesses})
            checks_for_cp = [row for row in checks if row["year"] == year and row["count_point_id"] == cp]
            for row in checks_for_cp:
                row["pair_necessary_condition_exists"] = pair_necessary_condition(flags)
    print(f"[原始端点] 已扫描{scanned}节点；重放原候选搜索的停止位置", flush=True)
    stops, rejected = replay_search_stops(config, prior, router, builder)
    OUT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(checks).to_parquet(OUT / "raw_endpoint_necessary_conditions.parquet", index=False)
    pd.DataFrame(checks).to_csv(OUT / "raw_endpoint_necessary_conditions.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(stops).to_parquet(OUT / "search_length_bounds.parquet", index=False)
    gpd.GeoDataFrame(rings, geometry="geometry", crs=27700).to_parquet(OUT / "nearby_tagged_roundabout_components.parquet", index=False)
    raw_path = OUT / "raw_local_junction_evidence.json"
    raw_path.write_text(json.dumps({"pbf_sha256": prior["pbf_sha256"], "scanned_raw_nodes": scanned,
        "nodes": list(raw_nodes.values()), "ways": list(ways.values()), "roundabout_components": components,
        "endpoint_witnesses": details, "first_budget_rejected_paths": rejected}, ensure_ascii=False, indent=2), encoding="utf-8")
    if router.file_sha256(baseline) != baseline_sha:
        raise ValueError("Baseline unexpectedly changed")
    audit = {"config": config, "baseline_audit_sha256": baseline_sha, "targeted_search_audit_sha256": router.file_sha256(prior_path),
             "pbf_sha256": prior["pbf_sha256"], "input_sha256": inputs, "boundary_sha256": router.file_sha256(boundaries_path),
             "raw_evidence_sha256": router.file_sha256(raw_path), "scanned_raw_nodes": scanned, "local_and_ring_nodes": len(raw_nodes),
             "original_highway_ways": len(ways), "tagged_roundabout_components": len(components), "endpoint_checks": checks,
             "search_length_bounds": stops, "baseline_unchanged": True, "baseline_promotions": 0}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 剩余两条A4链路：原始端点证据与搜索长度下界", "",
             "扫描固定PBF全部原始节点，并提取官方端点250米内原始节点的关联highway ways及显式roundabout/circular连通组。该范围补查简化前节点，250米仅是诊断搜索范围，正式证据条件仍30米。", "",
             "| 年份 | 计数点 | 搜索停止 | 已枚举 | 后续道路长度下界(m) | 几何允许最大长度(m) | 后续均因长度不合格 |", "| --- | --- | --- | ---: | ---: | ---: | --- |"]
    for row in stops:
        bound = row["remaining_route_length_lower_bound_m"]
        lines.append(f"| {row['year']} | {row['count_point_id']} | {row['reason']} | {row['enumerated_before_stop']} | {round(bound, 2) if bound is not None else '无后续路径'} | {row['maximum_geometrically_accepted_length_m']} | {row['later_paths_excluded_by_length_bound']} |")
    lines += ["", "最短简单路径按含两端吸附的总权重非递减枚举；每端吸附≤30米，因此首个被长度预算拒绝的路径总权重减60米，是它及其后所有路径的道路长度下界。下界超过原几何允许最大长度时，仅扩大搜索预算无法增加几何合格候选。此结论限同一图、同一端点吸附和当前路径定义，不声称完整道路图穷尽。", "",
              "端点配对的必要条件仅检查相应类型30米内是否存在原始见证；有见证不代表实际路径到达，缺见证也不等于官方路口描述错误。高速出口或大型环岛可能需要路口整体定义，不能自动拿远处节点替换端点，也不能自动修改道路编号。", "",
              "原始证据、必要条件表、长度下界和附近显式环岛组位于 `data/processed/unresolved_endpoint_feasibility_v1/`。复现：`.venv/Scripts/python.exe scripts/40_audit_unresolved_endpoint_feasibility.py`。未更改正式基线、端点阈值或交通量。", ""]
    (ROOT / "docs/unresolved_endpoint_feasibility_audit.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"raw_nodes_scanned": scanned, "checks": len(checks), "stops": stops}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
