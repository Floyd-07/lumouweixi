"""从原始way节点还原实验路径的转向；仅核查简单静态限制，复杂关系保持未知。"""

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
from pyproj import Transformer
from shapely.geometry import LineString

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/experimental_turn_audit_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OriginalWaysAndRestrictions(osmium.SimpleHandler):
    def __init__(self, way_ids):
        super().__init__()
        self.way_ids = set(way_ids)
        self.ways = {}
        self.relations = []

    def way(self, way):
        if way.id in self.way_ids:
            self.ways[int(way.id)] = {"way_id": int(way.id), "node_refs": [int(node.ref) for node in way.nodes],
                                      "tags": dict(way.tags)}

    def relation(self, relation):
        tags = dict(relation.tags)
        if not tags.get("type", "").startswith("restriction"):
            return
        if any(member.type == "w" and member.ref in self.way_ids for member in relation.members):
            self.relations.append({"relation_id": int(relation.id), "tags": tags,
                                   "members": [{"type": member.type, "ref": int(member.ref), "role": member.role}
                                               for member in relation.members]})


class OriginalNodeLocations(osmium.SimpleHandler):
    def __init__(self, node_ids):
        super().__init__()
        self.node_ids = set(node_ids)
        self.coordinates = {}

    def node(self, node):
        if node.id in self.node_ids and node.location.valid():
            self.coordinates[int(node.id)] = (float(node.location.lon), float(node.location.lat))


def physical_trace(row, way_ids, ways, xy, tolerance):
    """Validate the raw node chain against the complete physical edge geometry."""
    u, v = int(row.u), int(row.v)
    if u == v:
        return {"resolved": False, "reason": "self_loop_raw_trace_requires_review"}
    if not way_ids or any(key not in ways for key in way_ids):
        return {"resolved": False, "reason": "source_way_missing"}
    graph = nx.Graph()
    segment_ways = defaultdict(set)
    for key in sorted(way_ids):
        for a, b in pairwise(ways[key]["node_refs"]):
            if a == b:
                continue
            graph.add_edge(a, b)
            segment_ways[tuple(sorted([a, b]))].add(key)
    try:
        chain = nx.shortest_path(graph, u, v)
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return {"resolved": False, "reason": "raw_way_nodes_do_not_connect_edge_endpoints"}
    if any(key not in xy for key in chain):
        return {"resolved": False, "reason": "raw_node_location_missing"}
    geometry = LineString([xy[key] for key in chain])
    # u/v are the deterministic physical representative's orientation.
    target = row.geometry
    if geometry.hausdorff_distance(target) > tolerance or abs(geometry.length - target.length) > tolerance:
        return {"resolved": False, "reason": "raw_trace_geometry_or_length_disagrees"}
    cumulative, segments = 0.0, []
    for a, b in pairwise(chain):
        length = LineString([xy[a], xy[b]]).length
        possible = sorted(segment_ways[tuple(sorted([a, b]))])
        segments.append({"a": a, "b": b, "lo": cumulative, "hi": cumulative + length, "way_ids": possible})
        cumulative += length
    return {"resolved": True, "reason": "raw_nodes_and_geometry_agree", "segments": segments,
            "length_m": cumulative}


def trace_intervals(intervals, traces, tolerance):
    directed_segments, reasons = [], []
    for row in intervals.sort_values("sequence").itertuples(index=False):
        trace = traces[row.physical_edge_id]
        if not trace["resolved"]:
            reasons.append(trace["reason"])
            continue
        lo, hi = sorted([float(row.from_m), float(row.to_m)])
        if lo < -tolerance or hi > trace["length_m"] + .1 or hi <= lo:
            reasons.append("route_interval_outside_raw_trace")
            continue
        selected = [segment for segment in trace["segments"] if min(hi, segment["hi"]) - max(lo, segment["lo"]) > tolerance]
        reverse = row.to_m < row.from_m
        if reverse:
            selected = list(reversed(selected))
        for segment in selected:
            if len(segment["way_ids"]) != 1:
                reasons.append("raw_segment_has_multiple_source_ways")
                continue
            item = {"a": segment["b"] if reverse else segment["a"],
                    "b": segment["a"] if reverse else segment["b"], "way_id": segment["way_ids"][0]}
            # Parts split within one raw segment must not create a spurious U-turn.
            if directed_segments and item == directed_segments[-1]:
                continue
            if directed_segments and directed_segments[-1]["b"] != item["a"]:
                reasons.append("raw_route_segments_not_contiguous")
            directed_segments.append(item)
    return directed_segments, sorted(set(reasons))


def evaluate_relation(relation, segments):
    """Return only a narrow static motorcar finding; complex semantics never pass silently."""
    tags, members = relation["tags"], relation["members"]
    from_ids = [member["ref"] for member in members if member["role"] == "from" and member["type"] == "w"]
    if not any(segment["way_id"] in from_ids for segment in segments):
        return {"status": "not_encountered", "reason": "from_way_not_traversed"}
    if tags.get("type") != "restriction":
        return {"status": "unresolved", "reason": "mode_specific_relation_type"}
    if any(key.startswith("restriction:") for key in tags):
        return {"status": "unresolved", "reason": "conditional_or_mode_specific_restriction"}
    exception = {value.strip() for value in tags.get("except", "").split(";") if value.strip()}
    if exception & {"motorcar", "motor_vehicle", "vehicle"}:
        return {"status": "exempt_for_profile", "reason": "explicit_motorcar_or_parent_exception"}
    if exception - {"bicycle", "bus", "psv", "hgv", "motorcycle", "moped", "agricultural"}:
        return {"status": "unresolved", "reason": "exception_semantics_not_supported"}
    via = [member for member in members if member["role"] == "via"]
    to_ids = [member["ref"] for member in members if member["role"] == "to" and member["type"] == "w"]
    if len(from_ids) != 1 or len(to_ids) != 1 or len(via) != 1 or via[0]["type"] != "n":
        return {"status": "unresolved", "reason": "via_way_or_multiple_member_restriction"}
    value = tags.get("restriction", "")
    supported = {"no_left_turn", "no_right_turn", "no_straight_on", "no_u_turn", "only_left_turn", "only_right_turn", "only_straight_on", "only_u_turn"}
    if value not in supported:
        return {"status": "unresolved", "reason": "restriction_value_not_supported"}
    if from_ids[0] == to_ids[0] and value in {"no_left_turn", "no_right_turn", "only_left_turn", "only_right_turn"}:
        return {"status": "unresolved", "reason": "same_way_side_turn_requires_geometry_semantics"}
    encounters, violations = [], []
    for incoming, outgoing in pairwise(segments):
        if incoming["way_id"] != from_ids[0] or incoming["b"] != via[0]["ref"] or outgoing["a"] != via[0]["ref"]:
            continue
        is_uturn = incoming["a"] == outgoing["b"]
        target_matches = outgoing["way_id"] == to_ids[0]
        if value.endswith("u_turn") and from_ids[0] == to_ids[0]:
            target_matches &= is_uturn
        elif from_ids[0] == to_ids[0]:
            target_matches &= not is_uturn
        forbidden = target_matches if value.startswith("no_") else not target_matches
        encounter = {"via_node_id": via[0]["ref"], "incoming_node_id": incoming["a"], "outgoing_node_id": outgoing["b"],
                     "from_way_id": from_ids[0], "outgoing_way_id": outgoing["way_id"], "restriction": value}
        encounters.append(encounter)
        if forbidden:
            violations.append(encounter)
    if violations:
        return {"status": "violates_supported_static_restriction", "reason": value, "turns": violations}
    return {"status": "supported_relation_no_violation" if encounters else "not_encountered",
            "reason": "checked_via_node" if encounters else "via_node_turn_not_traversed", "turns": encounters}


def check_order(segments, relations, unresolved_trace_reasons):
    findings = []
    traversed = {segment["way_id"] for segment in segments}
    for relation in relations:
        if not any(member["type"] == "w" and member["role"] == "from" and member["ref"] in traversed
                   for member in relation["members"]):
            continue
        finding = evaluate_relation(relation, segments)
        if finding["status"] != "not_encountered":
            findings.append({"relation_id": relation["relation_id"], **finding})
    blocked = any(row["status"] == "violates_supported_static_restriction" for row in findings)
    unresolved = bool(unresolved_trace_reasons) or any(row["status"] == "unresolved" for row in findings)
    status = "supported_static_restriction_conflict" if blocked else "unresolved" if unresolved else "no_conflict_in_supported_static_checks"
    return {"status": status, "raw_trace_unresolved_reasons": unresolved_trace_reasons,
            "findings": findings, "full_turn_legality_verified": False}


def main():
    config = json.loads((ROOT / "configs/risk/turn_restriction_audit.json").read_text(encoding="utf-8"))
    router = load_script("24_reconstruct_major_road_routes")
    builder = load_script("09_build_road_units")
    experiment_folder = ROOT / "data/processed/short_roundabout_experiment_v1"
    experiment_audit_path = experiment_folder / "audit.json"
    experiment_audit = json.loads(experiment_audit_path.read_text(encoding="utf-8"))
    if router.file_sha256(ROOT / "data/processed/major_road_routes_v1/audit.json") != experiment_audit["baseline_audit_sha256"]:
        raise ValueError("Baseline audit changed since experiment")
    years, target_edges, inputs = {}, set(), {}
    for year in config["years"]:
        route_path = experiment_folder / f"experimental_routes_{year}.parquet"
        interval_path = experiment_folder / f"experimental_source_intervals_{year}.parquet"
        routes, intervals = gpd.read_parquet(route_path), pd.read_parquet(interval_path)
        if not set(intervals.route_id) == set(routes.route_id) or routes.route_id.duplicated().any():
            raise ValueError("Experimental route/interval identities disagree")
        target_edges.update(intervals.physical_edge_id)
        years[year] = routes, intervals
        inputs[str(year)] = {"routes": router.file_sha256(route_path), "intervals": router.file_sha256(interval_path)}
    edge_path = ROOT / "data/processed/osm_20250101/road_edges.parquet"
    source_audit = json.loads((ROOT / "data/processed/route_source_evidence_v1/audit.json").read_text(encoding="utf-8"))
    if router.file_sha256(edge_path) != source_audit["osm_edges_sha256"]:
        raise ValueError("OSM edge provenance changed")
    print("[转弯核查] 还原所有实验路径的物理源边", flush=True)
    physical = builder.physical_roads(gpd.read_parquet(edge_path))
    selected = physical.loc[physical.physical_edge_id.isin(target_edges)]
    if len(selected) != len(target_edges):
        raise ValueError("Experimental source edge missing")
    way_ids_by_edge = {row.physical_edge_id: [int(value) for value in builder.tag_values(row.osmid)] for row in selected.itertuples()}
    way_ids = {key for values in way_ids_by_edge.values() for key in values}
    pbf_manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    pbf_path = ROOT / pbf_manifest["file"]
    if router.file_sha256(pbf_path) != pbf_manifest["sha256"]:
        raise ValueError("Original PBF checksum changed")
    buffer = pbf_path.read_bytes()
    original = OriginalWaysAndRestrictions(way_ids)
    original.apply_buffer(buffer, "pbf", locations=False)
    node_ids = {key for way in original.ways.values() for key in way["node_refs"]}
    locations = OriginalNodeLocations(node_ids)
    locations.apply_buffer(buffer, "pbf", locations=False)
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    xy = {key: projection.transform(*coordinates) for key, coordinates in locations.coordinates.items()}
    print(f"[转弯核查] 原始way {len(original.ways)}/{len(way_ids)}；限制关系{len(original.relations)}；原始节点{len(xy)}/{len(node_ids)}", flush=True)
    traces = {row.physical_edge_id: physical_trace(row, way_ids_by_edge[row.physical_edge_id], original.ways, xy,
                                                 config["geometry_tolerance_m"]) for row in selected.itertuples()}
    OUT.mkdir(parents=True, exist_ok=True)
    raw = {"pbf_sha256": pbf_manifest["sha256"], "target_way_ids": sorted(way_ids),
           "ways": [original.ways[key] for key in sorted(original.ways)],
           "restrictions": sorted(original.relations, key=lambda row: row["relation_id"]),
           "node_locations_wgs84": [{"node_id": key, "longitude": lon, "latitude": lat}
                                    for key, (lon, lat) in sorted(locations.coordinates.items())],
           "relation_collection_scope": "All restriction-type relations in this PBF referencing any experimental source way"}
    (OUT / "original_experimental_way_restrictions.json").write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    trace_rows = [{"physical_edge_id": key, "resolved": row["resolved"], "reason": row["reason"],
                   "segments_json": json.dumps(row.get("segments", []))} for key, row in sorted(traces.items())]
    pd.DataFrame(trace_rows).to_parquet(OUT / "physical_raw_trace_audit.parquet", index=False)
    summaries = []
    for year, (routes, intervals) in years.items():
        groups = {key: group for key, group in intervals.groupby("route_id")}
        rows, details = [], []
        for route in routes.itertuples(index=False):
            segments, trace_reasons = trace_intervals(groups[route.route_id], traces, config["interval_tolerance_m"])
            forward = check_order(segments, original.relations, trace_reasons)
            backwards = [{"a": segment["b"], "b": segment["a"], "way_id": segment["way_id"]} for segment in reversed(segments)]
            reverse = check_order(backwards, original.relations, trace_reasons)
            supported_orders = []
            if route.all_edges_support_source_order and not route.self_loop_direction_unknown:
                supported_orders.append(forward["status"])
            if route.all_edges_support_reverse_order and not route.self_loop_direction_unknown:
                supported_orders.append(reverse["status"])
            combined = ("edge_direction_incompatible_or_unknown" if not supported_orders else
                        "no_conflict_in_supported_static_checks" if "no_conflict_in_supported_static_checks" in supported_orders else
                        "unresolved" if "unresolved" in supported_orders else "supported_static_restriction_conflict")
            rows.append({"route_id": route.route_id, "count_point_id": route.count_point_id, "year": year,
                         "candidate_passes_geometric_checks": route.candidate_passes_geometric_checks,
                         "osm_edge_direction_status": route.osm_edge_direction_status,
                         "forward_static_turn_status": forward["status"], "reverse_static_turn_status": reverse["status"],
                         "combined_edge_and_static_turn_status": combined, "raw_trace_resolved": not trace_reasons,
                         "turn_restrictions_fully_validated": False, "baseline_candidate_promoted": False})
            details.append({"route_id": route.route_id, "raw_directed_segment_count": len(segments),
                            "raw_directed_segments": segments, "forward": forward, "reverse": reverse})
        table = pd.DataFrame(rows)
        table.to_parquet(OUT / f"experimental_turn_findings_{year}.parquet", index=False)
        table.to_csv(OUT / f"experimental_turn_findings_{year}.csv", index=False, encoding="utf-8-sig")
        (OUT / f"turn_relation_details_{year}.json").write_text(json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8")
        passing = table.loc[table.candidate_passes_geometric_checks]
        clean = passing.loc[passing.combined_edge_and_static_turn_status.eq("no_conflict_in_supported_static_checks")]
        summary = {"year": year, "experimental_routes": len(table), "raw_trace_resolved_routes": int(table.raw_trace_resolved.sum()),
                   "geometric_passing_status_counts": passing.combined_edge_and_static_turn_status.value_counts().to_dict(),
                   "links_with_geometric_edge_and_supported_static_checks_without_conflict": clean.count_point_id.nunique(),
                   "full_turn_legality_verified": False, "baseline_promotions": 0}
        summaries.append(summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    audit = {"config": config, "experiment_audit_sha256": router.file_sha256(experiment_audit_path),
             "pbf_sha256": pbf_manifest["sha256"], "input_sha256": inputs,
             "target_source_edges": len(selected), "source_way_ids": len(way_ids), "source_ways_found": len(original.ways),
             "restriction_relations": len(original.relations), "original_nodes_requested": len(node_ids),
             "original_nodes_found": len(xy), "resolved_physical_traces": sum(row["resolved"] for row in traces.values()),
             "years": summaries, "full_turn_legality_verified": False, "baseline_promotions": 0}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(audit)
    print("EXPERIMENTAL TURN RESTRICTION AUDIT COMPLETED (limited static checks only)")


def write_report(audit):
    lines = ["# 实验路径的原始转弯限制核查", "",
             "针对短环岛实验所有源way重新扫描固定PBF，保存相关restriction类型关系、way原始节点与节点位置。该范围覆盖本原件中引用这些源way的限制关系；不代表地面交通管制完整，也不证明原件裁边之外的关系存在。", "",
             f"目标物理源边{audit['target_source_edges']}条，目标way {audit['source_way_ids']}个，找到{audit['source_ways_found']}个；相关限制关系{audit['restriction_relations']}条。原始节点{audit['original_nodes_found']}/{audit['original_nodes_requested']}；可由原始节点链及几何核验的物理边{audit['resolved_physical_traces']}条。", "",
             "| 年份 | 实验候选数 | 原始路径链可还原数 | 有几何/源边方向通过且简单静态检查未发现冲突的链路 | 纳入正式结果 |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for row in audit["years"]:
        lines.append(f"| {row['year']} | {row['experimental_routes']} | {row['raw_trace_resolved_routes']} | {row['links_with_geometric_edge_and_supported_static_checks_without_conflict']} | 0 |")
    lines += ["", "## 检查的具体含义", "",
              "物理简化边重新还原为原始节点与way有序段，再按候选的部分边里程截取。节点链的长度与几何均须吻合；不能还原的边、自环或多个way共享同一节点段，保留未知，不能无条件通过。",
              "只对明确的单from-way、单to-way、单via-node、无条件通用restriction作静态motorcar证据检查。no_*禁止对应转向，only_*要求对应出口；同way掉头区分返回来路与继续直行。仅在源边方向支持的遍历顺序中汇总，正反结果独立保留。",
              "条件限制、车辆专用标签、via-way、多成员和不支持的例外保持unresolved。车辆profile仅用于静态审计，不代表已决定AADF车辆口径；路径无时间戳，不对时段限制猜测。即使未发现支持范围内冲突，也保持full_turn_legality_verified=False。",
              "only/no规则涉及的via-node转向必须在实际路径中出现；仅附近有关系不当作违规。原始way还原保留简化边内部转向，不只检查简化图节点。", "",
              "逐年候选状态：", ""]
    lines += [f"- {row['year']}：`{json.dumps(row['geometric_passing_status_counts'], ensure_ascii=False)}`" for row in audit["years"]]
    lines += ["", "原始证据、逐物理边还原结果、逐候选正反向检查、关系ID与触发转向节点均保留在 `data/processed/experimental_turn_audit_v1/`。",
              "复现：`.venv/Scripts/python.exe scripts/31_audit_experimental_turn_restrictions.py`（先完成29）。配置 `configs/risk/turn_restriction_audit.json`。",
              "本阶段不重建路线、不改变原始标签、正式阈值或正式链路数量，也未分配交通量。下一步结合端点路口证据及未决关系复核后，再评估实验规则是否适合采纳。",
              "逐链路表与四例复核图：运行 `scripts/32_review_experimental_turn_findings.py`；查看本目录产物的 `link_turn_review_{year}.parquet` 及 `reports/experimental_turn_review_2025.png`。", ""]
    (ROOT / "docs/experimental_turn_restrictions_audit.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
