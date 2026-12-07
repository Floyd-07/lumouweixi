"""仅在隔离实验中允许已核原始标签的短无编号环岛连接；保留正式产物。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/short_roundabout_experiment_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def is_eligible(row, maximum_m):
    return (bool(row["all_source_ways_found"]) and bool(row["all_original_ways_lack_ref"])
            and bool(row["all_missing_edges_are_roundabout_or_circular"])
            and 0 < float(row["missing_reference_length_m"]) <= maximum_m)


def extend_reference_graph(router, graphs, records, physical, nodes, reference, allowed_ids, tolerance):
    """The temporary ref supplies graph membership only; original tags are never written back."""
    selected = physical.loc[physical.physical_edge_id.isin(allowed_ids)].copy()
    if set(selected.physical_edge_id) != set(allowed_ids):
        raise ValueError("Unknown connector source edges")
    parse_refs = load_script("18_audit_aadf_road_corridors").road_refs
    if any(parse_refs(value) for value in selected.ref):
        raise ValueError("Experiment cannot override an existing source road reference")
    selected["ref"] = reference
    extra_graphs, extra_records = router.build_reference_graphs(selected, nodes, tolerance)
    graph = graphs[reference].copy()
    graph.add_edges_from(extra_graphs[reference].edges(data=True))
    combined_records = {**records, **extra_records}
    return {reference: graph}, combined_records


def main():
    config = json.loads((ROOT / "configs/risk/short_roundabout_experiment.json").read_text(encoding="utf-8"))
    router = load_script("24_reconstruct_major_road_routes")
    diagnostic = load_script("26_diagnose_major_road_routes")
    builder = load_script("09_build_road_units")
    route_config = json.loads((ROOT / "configs/risk/major_road_routes.json").read_text(encoding="utf-8"))
    baseline_path = ROOT / "data/processed/major_road_routes_v1/audit.json"
    baseline_sha = router.file_sha256(baseline_path)
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    if baseline["config"] != route_config:
        raise ValueError("Baseline route configuration changed")
    source_folder = ROOT / "data/processed/route_source_evidence_v1"
    source_audit_path = source_folder / "audit.json"
    source_audit = json.loads(source_audit_path.read_text(encoding="utf-8"))
    edge_path = ROOT / "data/processed/osm_20250101/road_edges.parquet"
    if router.file_sha256(edge_path) != source_audit["osm_edges_sha256"]:
        raise ValueError("OSM source changed since original-tag evidence extraction")
    directed = builder.directed_road_sources(gpd.read_parquet(edge_path))
    physical = directed.drop_duplicates("physical_edge_id").reset_index(drop=True)
    nodes = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_nodes.parquet")
    graphs, records = router.build_reference_graphs(physical, nodes, route_config["geometry_node_tolerance_m"])
    flags = diagnostic.direction_evidence(directed, physical)
    refs = load_script("18_audit_aadf_road_corridors").road_refs
    raw_source_path = source_folder / "original_way_and_restriction_evidence.json"
    raw = json.loads(raw_source_path.read_text(encoding="utf-8"))
    restriction_relations = raw["restrictions"]
    source_way_ids = {row.physical_edge_id: [int(value) for value in builder.tag_values(row.osmid)]
                      for row in physical.itertuples(index=False)}
    OUT.mkdir(parents=True, exist_ok=True)
    summaries, hashes = [], {}
    for year in config["years"]:
        connector_path = source_folder / f"connector_original_tag_audit_{year}.parquet"
        connectors = pd.read_parquet(connector_path)
        eligible = connectors.loc[connectors.apply(lambda row: is_eligible(row, config["maximum_missing_reference_length_m"]), axis=1)]
        failed_path = ROOT / f"data/processed/major_road_diagnostics_v1/failed_link_diagnosis_{year}.parquet"
        if router.file_sha256(failed_path) != source_audit["input_sha256"][str(year)]["failures"]:
            raise ValueError("Missing-reference diagnosis changed since original-tag extraction")
        failed = pd.read_parquet(failed_path).set_index("count_point_id")
        point_path = ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet"
        endpoint_path = ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"
        candidate_path = ROOT / f"data/processed/major_road_endpoint_candidates_v1/all_endpoint_road_candidates_{year}.parquet"
        for label, path in [("annual_points", point_path), ("official_endpoints", endpoint_path), ("endpoint_candidates", candidate_path)]:
            if router.file_sha256(path) != baseline["input_sha256"][str(year)][label]:
                raise ValueError("Baseline input changed")
        hashes[str(year)] = {"connector_original_tags": router.file_sha256(connector_path), "failure_diagnosis": router.file_sha256(failed_path)}
        points = gpd.read_parquet(point_path).set_index("count_point_id")
        endpoints = gpd.read_parquet(endpoint_path)
        pair_groups = {key: group.set_index("source_endpoint") for key, group in endpoints.groupby("count_point_id")}
        candidates = pd.read_parquet(candidate_path)
        accepted = candidates.loc[candidates.road_reference_agrees & candidates.distance_m.le(route_config["endpoint_accept_distance_m"])]
        by_endpoint = {key: group.physical_edge_id.tolist() for key, group in accepted.groupby("endpoint_id")}
        route_rows, interval_rows, review_rows = [], [], []
        for row in eligible.sort_values("count_point_id").itertuples(index=False):
            print(f"[短环岛实验] {year} CP {row.count_point_id}", flush=True)
            point = points.loc[row.count_point_id]
            pair = pair_groups[row.count_point_id]
            connector_ids = json.loads(failed.loc[row.count_point_id, "missing_reference_edge_ids_json"])
            routes, search_rows = [], []
            for reference in sorted(refs(point.road_name)):
                temporary_graphs, temporary_records = extend_reference_graph(router, graphs, records, physical, nodes,
                    reference, connector_ids, route_config["geometry_node_tolerance_m"])
                reference_routes, searches = router.route_link(temporary_graphs, temporary_records, {reference},
                    pair.loc["source_first", "geometry"], pair.loc["source_last", "geometry"],
                    by_endpoint[f"{year}/{row.count_point_id}/source_first"],
                    by_endpoint[f"{year}/{row.count_point_id}/source_last"],
                    point.geometry, float(point.reported_link_length_m), route_config)
                routes.extend(reference_routes)
                search_rows.extend(searches)
            passing, compatible = 0, 0
            for route in routes:
                parts = route.pop("parts")
                part_frame = pd.DataFrame(parts)
                actual_connector_length = sum(abs(part["to_m"] - part["from_m"]) for part in parts if part["physical_edge_id"] in connector_ids)
                if actual_connector_length <= 0 or actual_connector_length > config["maximum_missing_reference_length_m"] + 1e-6:
                    continue
                direction = diagnostic.inspect_route_direction(part_frame, flags)
                passed = route["candidate_passes_geometric_checks"]
                direction_ok = direction["osm_edge_direction_status"] in {"both_orders", "source_first_to_last_only", "source_last_to_first_only"}
                route_way_ids = {value for part in parts for value in source_way_ids[part["physical_edge_id"]]}
                relevant_restrictions = [relation["relation_id"] for relation in restriction_relations
                                         if any(member["type"] == "w" and member["ref"] in route_way_ids for member in relation["members"])]
                route_id = "experimental_" + hashlib.sha256(f"{year}/{row.count_point_id}/{route['source_intervals_signature']}".encode()).hexdigest()[:24]
                passing += int(passed)
                compatible += int(passed and direction_ok)
                route_rows.append({"route_id": route_id, "count_point_id": row.count_point_id, "year": year, **route, **direction,
                                   "experimental_missing_reference_length_m": actual_connector_length,
                                   "known_related_restriction_ids_json": json.dumps(relevant_restrictions),
                                   "restriction_collection_is_exhaustive_for_this_route": False,
                                   "baseline_candidate_promoted": False})
                for sequence, part in enumerate(parts):
                    interval_rows.append({"route_id": route_id, "count_point_id": row.count_point_id, "year": year,
                                          "sequence": sequence, **part, "experimental_connector": part["physical_edge_id"] in connector_ids})
            review_rows.append({"year": year, "count_point_id": row.count_point_id,
                                "eligible_short_roundabout_clue": True, "geometric_passing_candidate_count": passing,
                                "geometric_and_edge_direction_compatible_count": compatible,
                                "searches_json": json.dumps(search_rows), "baseline_candidate_promoted": False,
                                "turn_restrictions_validated": False, "exposure_assignment_finalized": False})
        review = pd.DataFrame(review_rows)
        routes_frame = gpd.GeoDataFrame(route_rows if route_rows else {"geometry": []}, geometry="geometry", crs=27700)
        intervals = pd.DataFrame(interval_rows)
        review.to_parquet(OUT / f"experimental_link_review_{year}.parquet", index=False)
        routes_frame.to_parquet(OUT / f"experimental_routes_{year}.parquet", index=False)
        intervals.to_parquet(OUT / f"experimental_source_intervals_{year}.parquet", index=False)
        summary = {"year": year, "eligible_links": len(review), "experimental_candidates": len(routes_frame),
                   "links_with_geometric_passing_candidates": int(review.geometric_passing_candidate_count.gt(0).sum()),
                   "links_with_geometric_and_direction_compatible_candidates": int(review.geometric_and_edge_direction_compatible_count.gt(0).sum()),
                   "baseline_promotions": 0, "turn_restrictions_validated": False}
        summaries.append(summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    if router.file_sha256(baseline_path) != baseline_sha:
        raise ValueError("Baseline audit unexpectedly changed")
    audit = {"config": config, "baseline_route_config": route_config, "baseline_audit_sha256": baseline_sha,
             "source_evidence_audit_sha256": router.file_sha256(source_audit_path),
             "raw_way_evidence_sha256": router.file_sha256(raw_source_path), "input_sha256": hashes,
             "years": summaries, "baseline_unchanged": True, "exposure_assignment_finalized": False}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 短无编号环岛连接的独立重建实验", "",
             "仅针对原始PBF标签已核验、缺编号总长≤50米、所有缺编号源way均为roundabout/circular的既有连接线索。正式道路、原始标签、30米端点/计数点阈值及已有路径产物均不变；临时图仅增加这些已知源边的图成员资格。", "",
             "| 年份 | 允许实验的链路 | 实验路径候选 | 有几何通过候选的链路 | 有几何+源边方向相容候选的链路 | 纳入正式结果 |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for row in summaries:
        lines.append(f"| {row['year']} | {row['eligible_links']} | {row['experimental_candidates']} | {row['links_with_geometric_passing_candidates']} | {row['links_with_geometric_and_direction_compatible_candidates']} | 0 |")
    lines += ["", "本实验每条候选保存实际使用的缺编号源边区间，实际经过的缺编号总长度也不得超过50米。路径位置、申报长度、搜索预算和枚举上限沿用正式配置。几何与源边方向通过只是实验检查，不证明官方完整交通链路正确。",
              "原始限制关系若涉及候选源way，ID随候选保留供复核；原件提取仅针对上一轮目标way，不保证覆盖实验路径全部限制。条件限制、via-way和车辆例外尚未应用，全部保持turn_restrictions_validated=False。",
              "未把没有找到限制关系当成无转弯限制，也未将实验候选赋AADF或加入正式结果。是否采纳需要先完成路口及转弯限制核查，再比较明确的赋值方案。", "",
              "复现：`.venv/Scripts/python.exe scripts/29_experiment_short_roundabout_connectors.py`（先完成28）。产物 `data/processed/short_roundabout_experiment_v1/`；配置 `configs/risk/short_roundabout_experiment.json`。",
              "四例对照图：运行 `scripts/30_review_short_roundabout_experiment.py`，查看 `reports/short_roundabout_experiment_2025.png` 和对应CSV。样例按类别选择，不估计总体准确率。", ""]
    (ROOT / "docs/short_roundabout_experiment.md").write_text("\n".join(lines), encoding="utf-8")
    print("SHORT ROUNDABOUT EXPERIMENT COMPLETED (baseline unchanged)")


if __name__ == "__main__":
    main()
