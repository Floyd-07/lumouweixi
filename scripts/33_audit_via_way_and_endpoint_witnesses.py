"""补全via-way成员，按实际节点顺序核查禁转；核对端点见证节点是否被路径实际到达。"""

from __future__ import annotations

import importlib.util
import json
from itertools import pairwise
from pathlib import Path

import geopandas as gpd
import osmium
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/via_way_endpoint_audit_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_member_ways(buffer, requested):
    result = {}
    processor = osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.WAY)
    processor.with_filter(osmium.filter.IdFilter(requested))
    for way in processor:
        result[int(way.id)] = {"way_id": int(way.id), "node_refs": [int(node.ref) for node in way.nodes], "tags": dict(way.tags)}
    return result


def via_way_evidence(relation, segments, ways, base_evaluator):
    basic = base_evaluator(relation, segments)
    if basic.get("reason") != "via_way_or_multiple_member_restriction":
        return basic
    tags, members = relation["tags"], relation["members"]
    from_ids = [m["ref"] for m in members if m["role"] == "from" and m["type"] == "w"]
    to_ids = [m["ref"] for m in members if m["role"] == "to" and m["type"] == "w"]
    vias = [m for m in members if m["role"] == "via"]
    value = tags.get("restriction", "")
    if len(from_ids) != 1 or len(to_ids) != 1 or not vias or any(m["type"] != "w" for m in vias):
        return {"status": "unresolved", "reason": "via_member_structure_not_supported"}
    if value not in {"no_left_turn", "no_right_turn", "no_straight_on", "no_u_turn"}:
        return {"status": "unresolved", "reason": "only_or_other_via_way_rule_not_supported"}
    ids = [from_ids[0], *[m["ref"] for m in vias], to_ids[0]]
    if len(set(ids)) != len(ids) or any(key not in ways for key in ids):
        return {"status": "unresolved", "reason": "missing_or_repeated_via_way_members"}
    joins = []
    for first, last in pairwise(ids):
        common = set(ways[first]["node_refs"]) & set(ways[last]["node_refs"])
        if len(common) != 1:
            return {"status": "unresolved", "reason": "ambiguous_or_disconnected_member_join"}
        joins.append(next(iter(common)))
    for index, via_id in enumerate(ids[1:-1]):
        nodes = ways[via_id]["node_refs"]
        if joins[index] == joins[index + 1] or len(set(nodes)) != len(nodes):
            return {"status": "unresolved", "reason": "closed_or_repeated_node_via_way"}
    runs = []
    for segment in segments:
        if runs and runs[-1]["way_id"] == segment["way_id"]:
            runs[-1]["segments"].append(segment)
        else:
            runs.append({"way_id": segment["way_id"], "segments": [segment]})
    encounters, incomplete, conflicts, ambiguous = [], [], [], []
    for start, run in enumerate(runs):
        if run["way_id"] != ids[0]:
            continue
        if start + 1 >= len(runs):
            continue  # The route stops on the from-way without making the restricted move.
        next_run = runs[start + 1]
        if next_run["way_id"] != ids[1] or run["segments"][-1]["b"] != joins[0] or next_run["segments"][0]["a"] != joins[0]:
            continue
        event = {"from_way_id": ids[0], "via_way_ids": ids[1:-1], "to_way_id": ids[-1],
                 "shared_node_ids": joins, "route_run_start": start, "restriction": value}
        matched, ended = True, False
        for offset, member_id in enumerate(ids[1:-1], 1):
            position = start + offset
            if position >= len(runs):
                ended, matched = True, False
                break
            current = runs[position]
            if current["way_id"] != member_id:
                matched = False
                break
            node_list = ways[member_id]["node_refs"]
            entry, exit_node = joins[offset - 1], joins[offset]
            begin, end = node_list.index(entry), node_list.index(exit_node)
            expected = node_list[begin:end + 1] if begin < end else list(reversed(node_list[end:begin + 1]))
            actual = [current["segments"][0]["a"], *[s["b"] for s in current["segments"]]]
            if actual != expected:
                matched = False
                if position == len(runs) - 1 and actual == expected[:len(actual)]:
                    ended = True
                elif actual != expected[:len(actual)]:
                    ambiguous.append(event)
                break
        final_position = start + len(ids) - 1
        if matched:
            if final_position >= len(runs):
                ended, matched = True, False
            else:
                outgoing = runs[final_position]
                matched = outgoing["way_id"] == ids[-1] and outgoing["segments"][0]["a"] == joins[-1]
        encounters.append(event)
        if ended:
            incomplete.append(event)
        if matched:
            conflicts.append(event)
    if conflicts:
        return {"status": "violates_supported_static_restriction", "reason": "complete_forbidden_via_way_sequence", "turns": conflicts}
    if incomplete:
        return {"status": "unresolved", "reason": "route_window_ends_inside_via_way_sequence", "turns": incomplete}
    if ambiguous:
        return {"status": "unresolved", "reason": "unexpected_traversal_inside_via_way", "turns": ambiguous}
    return {"status": "supported_relation_no_violation" if encounters else "not_encountered",
            "reason": "entered_via_but_did_not_take_forbidden_exit" if encounters else "restricted_via_way_sequence_not_entered",
            "member_shared_node_ids": joins, "turns": encounters}


def check_order(segments, relations, ways, unresolved_reasons, base_evaluator):
    findings = []
    traversed = {segment["way_id"] for segment in segments}
    for relation in relations:
        if not any(m["role"] == "from" and m["type"] == "w" and m["ref"] in traversed for m in relation["members"]):
            continue
        result = via_way_evidence(relation, segments, ways, base_evaluator)
        # Keep via-way non-entry proof for the two previously unresolved relations.
        via_way = any(m["role"] == "via" and m["type"] == "w" for m in relation["members"])
        if result["status"] != "not_encountered" or via_way:
            findings.append({"relation_id": relation["relation_id"], **result})
    conflict = any(row["status"] == "violates_supported_static_restriction" for row in findings)
    unknown = bool(unresolved_reasons) or any(row["status"] == "unresolved" for row in findings)
    return {"status": "supported_static_restriction_conflict" if conflict else "unresolved" if unknown else "no_conflict_in_supported_static_checks",
            "findings": findings, "raw_trace_unresolved_reasons": unresolved_reasons, "full_turn_legality_verified": False}


def reached_node_measures(intervals, raw_traces, tolerance):
    """A clipped raw segment endpoint counts only when its measure is inside the actual route interval."""
    result, offset = {}, 0.0
    for row in intervals.sort_values("sequence").itertuples(index=False):
        lo, hi = sorted([float(row.from_m), float(row.to_m)])
        for segment in raw_traces[row.physical_edge_id]:
            for node, measure in [(segment["a"], segment["lo"]), (segment["b"], segment["hi"])]:
                if lo - tolerance <= measure <= hi + tolerance:
                    position = offset + abs(measure - row.from_m)
                    result.setdefault(node, []).append(position)
        offset += hi - lo
    return result, offset


def endpoint_path_evidence(intervals, raw_traces, witnesses, window, tolerance):
    reached, length = reached_node_measures(intervals, raw_traces, tolerance)
    rows = []
    flags = {}
    for side in ["source_first", "source_last"]:
        for label in ["named_start", "named_end"]:
            matches = []
            for witness in witnesses.loc[witnesses.source_endpoint.eq(side) & witnesses.expected_label.eq(label)].itertuples(index=False):
                positions = reached.get(int(witness.osm_node_id), [])
                gaps = [position if side == "source_first" else length - position for position in positions]
                accepted = [gap for gap in gaps if -.0001 <= gap <= window + tolerance]
                if accepted:
                    matches.append(int(witness.osm_node_id))
                    rows.append({"source_endpoint": side, "expected_label": label, "osm_node_id": int(witness.osm_node_id),
                                 "path_distance_from_endpoint_m": min(accepted), "official_endpoint_to_node_m": witness.distance_m})
            flags[(side, label)] = bool(matches)
    direct = flags[("source_first", "named_start")] and flags[("source_last", "named_end")]
    swapped = flags[("source_first", "named_end")] and flags[("source_last", "named_start")]
    return {"source_order_has_actual_path_witnesses": direct, "swapped_order_has_actual_path_witnesses": swapped,
            "endpoint_pair_has_actual_path_witnesses": direct or swapped,
            "endpoint_order_finalized": False, "witnesses": rows}


def main():
    config = json.loads((ROOT / "configs/risk/via_way_endpoint_audit.json").read_text(encoding="utf-8"))
    router, base = load_script("24_reconstruct_major_road_routes"), load_script("31_audit_experimental_turn_restrictions")
    previous_folder = ROOT / "data/processed/experimental_turn_audit_v1"
    previous_audit_path = previous_folder / "audit.json"
    previous_audit = json.loads(previous_audit_path.read_text(encoding="utf-8"))
    experiment_audit_path = ROOT / "data/processed/short_roundabout_experiment_v1/audit.json"
    if router.file_sha256(experiment_audit_path) != previous_audit["experiment_audit_sha256"]:
        raise ValueError("Experimental input audit changed")
    experiment_audit = json.loads(experiment_audit_path.read_text(encoding="utf-8"))
    if router.file_sha256(ROOT / "data/processed/major_road_routes_v1/audit.json") != experiment_audit["baseline_audit_sha256"]:
        raise ValueError("Baseline changed")
    raw_path = previous_folder / "original_experimental_way_restrictions.json"
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    ways = {row["way_id"]: row for row in raw["ways"]}
    relations = raw["restrictions"]
    via_relations = [r for r in relations if any(m["role"] == "via" and m["type"] == "w" for m in r["members"])]
    member_ids = {m["ref"] for relation in via_relations for m in relation["members"] if m["type"] == "w"}
    missing_ids = member_ids - set(ways)
    manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    pbf_path = ROOT / manifest["file"]
    pbf_sha = router.file_sha256(pbf_path)
    if pbf_sha != manifest["sha256"] or pbf_sha != raw["pbf_sha256"]:
        raise ValueError("Original PBF provenance mismatch")
    print(f"[多段限制] 补取{len(missing_ids)}个缺失成员way", flush=True)
    supplement = read_member_ways(pbf_path.read_bytes(), missing_ids) if missing_ids else {}
    ways.update(supplement)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "via_way_member_evidence.json").write_text(json.dumps(
        {"pbf_sha256": pbf_sha, "related_relations": via_relations, "requested_additional_way_ids": sorted(missing_ids),
         "additional_ways": [supplement[key] for key in sorted(supplement)]}, ensure_ascii=False, indent=2), encoding="utf-8")
    trace_path = previous_folder / "physical_raw_trace_audit.parquet"
    trace_frame = pd.read_parquet(trace_path)
    if not trace_frame.resolved.all():
        raise ValueError("This refinement requires resolved physical raw traces")
    traces = {row.physical_edge_id: json.loads(row.segments_json) for row in trace_frame.itertuples()}
    source_audit_path = ROOT / "data/processed/route_source_evidence_v1/audit.json"
    source_audit = json.loads(source_audit_path.read_text(encoding="utf-8"))
    if source_audit["pbf_sha256"] != pbf_sha:
        raise ValueError("Junction evidence uses another snapshot")
    summaries, inputs = [], {}
    for year in config["years"]:
        route_path = ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_routes_{year}.parquet"
        interval_path = ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet"
        for label, path in [("routes", route_path), ("intervals", interval_path)]:
            if router.file_sha256(path) != previous_audit["input_sha256"][str(year)][label]:
                raise ValueError("Experimental routes changed since raw node reconstruction")
        details_path = previous_folder / f"turn_relation_details_{year}.json"
        findings_path = previous_folder / f"experimental_turn_findings_{year}.parquet"
        witnesses_path = ROOT / f"data/processed/route_source_evidence_v1/junction_reference_witness_nodes_{year}.parquet"
        inputs[str(year)] = {"routes": router.file_sha256(route_path), "intervals": router.file_sha256(interval_path),
                             "raw_details": router.file_sha256(details_path), "previous_findings": router.file_sha256(findings_path),
                             "junction_witnesses": router.file_sha256(witnesses_path)}
        routes = gpd.read_parquet(route_path).set_index("route_id")
        intervals = pd.read_parquet(interval_path)
        groups = {key: group for key, group in intervals.groupby("route_id")}
        previous = pd.read_parquet(findings_path).set_index("route_id")
        witnesses = pd.read_parquet(witnesses_path)
        by_point = {key: group for key, group in witnesses.groupby("count_point_id")}
        details = json.loads(details_path.read_text(encoding="utf-8"))
        rows, detailed, path_witnesses = [], [], []
        for detail in details:
            route_id = detail["route_id"]
            route = routes.loc[route_id]
            segments = detail["raw_directed_segments"]
            forward = check_order(segments, relations, ways, detail["forward"]["raw_trace_unresolved_reasons"], base.evaluate_relation)
            reverse_segments = [{"a": s["b"], "b": s["a"], "way_id": s["way_id"]} for s in reversed(segments)]
            reverse = check_order(reverse_segments, relations, ways, detail["reverse"]["raw_trace_unresolved_reasons"], base.evaluate_relation)
            allowed = []
            if route.all_edges_support_source_order and not route.self_loop_direction_unknown:
                allowed.append(forward["status"])
            if route.all_edges_support_reverse_order and not route.self_loop_direction_unknown:
                allowed.append(reverse["status"])
            combined = ("edge_direction_incompatible_or_unknown" if not allowed else "no_conflict_in_supported_static_checks"
                        if "no_conflict_in_supported_static_checks" in allowed else "unresolved" if "unresolved" in allowed else "supported_static_restriction_conflict")
            evidence = endpoint_path_evidence(groups[route_id], traces, by_point.get(route.count_point_id, witnesses.iloc[:0]),
                                               config["endpoint_path_window_m"], config["raw_node_measure_tolerance_m"])
            for witness in evidence.pop("witnesses"):
                path_witnesses.append({"route_id": route_id, "count_point_id": route.count_point_id, "year": year, **witness})
            rows.append({"route_id": route_id, "count_point_id": route.count_point_id, "year": year,
                         "candidate_passes_geometric_checks": bool(route.candidate_passes_geometric_checks),
                         "previous_combined_status": previous.loc[route_id, "combined_edge_and_static_turn_status"],
                         "combined_edge_and_static_turn_status": combined, "forward_status": forward["status"], "reverse_status": reverse["status"],
                         **evidence, "full_turn_legality_verified": False, "baseline_candidate_promoted": False})
            detailed.append({"route_id": route_id, "forward": forward, "reverse": reverse})
        table = pd.DataFrame(rows)
        table.to_parquet(OUT / f"route_refined_findings_{year}.parquet", index=False)
        table.to_csv(OUT / f"route_refined_findings_{year}.csv", index=False, encoding="utf-8-sig")
        witness_columns = ["route_id", "count_point_id", "year", "source_endpoint", "expected_label", "osm_node_id",
                           "path_distance_from_endpoint_m", "official_endpoint_to_node_m"]
        pd.DataFrame(path_witnesses, columns=witness_columns).to_parquet(OUT / f"actual_path_junction_witnesses_{year}.parquet", index=False)
        (OUT / f"via_way_findings_details_{year}.json").write_text(json.dumps(detailed, ensure_ascii=False, indent=2), encoding="utf-8")
        link_rows = []
        for point_id, group in table.groupby("count_point_id"):
            good = group.candidate_passes_geometric_checks & group.combined_edge_and_static_turn_status.eq("no_conflict_in_supported_static_checks")
            good_with_junction = good & group.endpoint_pair_has_actual_path_witnesses
            link_rows.append({"count_point_id": point_id, "year": year, "refined_static_no_conflict_candidates": int(good.sum()),
                              "refined_candidates_with_both_actual_junction_witnesses": int(good_with_junction.sum()),
                              "baseline_candidate_promoted": False, "full_turn_legality_verified": False})
        link_table = pd.DataFrame(link_rows)
        link_table.to_parquet(OUT / f"link_refined_review_{year}.parquet", index=False)
        summary = {"year": year, "experimental_candidates": len(table),
                   "previously_unresolved_candidates_now_without_supported_static_conflict": int((table.previous_combined_status.eq("unresolved") & table.combined_edge_and_static_turn_status.eq("no_conflict_in_supported_static_checks")).sum()),
                   "links_with_refined_static_no_conflict_candidates": int(link_table.refined_static_no_conflict_candidates.gt(0).sum()),
                   "links_with_actual_path_witnesses_at_both_named_junctions": int(link_table.refined_candidates_with_both_actual_junction_witnesses.gt(0).sum()),
                   "actual_witness_rows": len(path_witnesses), "baseline_promotions": 0}
        summaries.append(summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    audit = {"config": config, "pbf_sha256": pbf_sha, "previous_turn_audit_sha256": router.file_sha256(previous_audit_path),
             "previous_raw_evidence_sha256": router.file_sha256(raw_path), "physical_trace_sha256": router.file_sha256(trace_path),
             "source_junction_audit_sha256": router.file_sha256(source_audit_path), "input_sha256": inputs,
             "via_way_relations": len(via_relations), "additional_way_ids_requested": len(missing_ids), "additional_ways_found": len(supplement),
             "years": summaries, "full_turn_legality_verified": False, "baseline_promotions": 0}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(audit)
    print("VIA-WAY AND ACTUAL ENDPOINT WITNESS AUDIT COMPLETED (no baseline promotion)")


def write_report(audit):
    lines = ["# 多段禁转与端点路口实际到达核查", "",
             "在首轮静态核查之上补全via-way限制的原始成员way，沿原始节点链比较from→via→to连续顺序。不改变31/32的首轮产物，细化结果单独保存。", "",
             f"本原件内相关via-way关系{audit['via_way_relations']}条；补取成员way {audit['additional_ways_found']}/{audit['additional_way_ids_requested']}个，完整原始标签及节点ID随实验来源保存。", "",
             "| 年份 | 原先未知而本轮未发现支持范围内冲突的候选 | 有静态无冲突候选的实验链路 | 其中同一候选实际到达两个命名路口见证节点 |",
             "| --- | ---: | ---: | ---: |"]
    for row in audit["years"]:
        lines.append(f"| {row['year']} | {row['previously_unresolved_candidates_now_without_supported_static_conflict']} | {row['links_with_refined_static_no_conflict_candidates']} | {row['links_with_actual_path_witnesses_at_both_named_junctions']} |")
    lines += ["", "## via-way限制", "",
              "只支持通用、无条件no_*、单from/to和有序且各不相同的via-way，各成员连接节点必须唯一。按实际有向原始节点链核查是否完整进入并走完指定via-way、再驶入指定to-way。只经过from-way不等于触发禁转；路径在限制序列中途结束保持未知，only_*、条件、车辆专用和歧义成员仍待查。",
              "两条既有待查链路（CP36120、36803）的详细结果保留关系ID、成员共同节点及未进入受限序列的证据；没有删除限制关系，也不把未发生的转向判成违规。", "",
              "## 实际端点路口", "",
              "要求先前官方端点30米内同真实OSM节点的目标/交叉道路编号证据，还要该节点落在同一候选实际经过的原始源边区间内，且沿路径距相应首/尾端不超过30米。部分边区间之外的节点、同坐标不同ID节点、路径中部远处经过都不计端点见证。正序/倒序分别核对，不强行绑定几何首尾与命名start/end。",
              "缺少可区分编号的普通街名、数字路口不模糊匹配。缺少见证是未证实，不是路口一定错误；有编号见证也不等于完整交通工程口径正确。",
              "完整合法通行、历史路网有效性和暴露量赋值仍未核验；正式阈值、链路数量和原始ref不变，实验采纳0条。", "",
              "复现：`.venv/Scripts/python.exe scripts/33_audit_via_way_and_endpoint_witnesses.py`；产物 `data/processed/via_way_endpoint_audit_v1/`；配置 `configs/risk/via_way_endpoint_audit.json`。", ""]
    (ROOT / "docs/via_way_endpoint_audit.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
