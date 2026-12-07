"""回查固定PBF原始way标签/限制关系，核对端点附近真实节点的交叉道路编号。"""

from __future__ import annotations

import importlib.util
import json
from collections import defaultdict
from pathlib import Path

import geopandas as gpd
import osmium
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/route_source_evidence_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class WayEvidence(osmium.SimpleHandler):
    def __init__(self, targets):
        super().__init__()
        self.targets = set(targets)
        self.ways = {}
        self.restrictions = []

    def way(self, way):
        if way.id in self.targets:
            self.ways[int(way.id)] = {"way_id": int(way.id), "tags": dict(way.tags),
                                      "node_refs": [int(node.ref) for node in way.nodes]}

    def relation(self, relation):
        tags = dict(relation.tags)
        if tags.get("type") != "restriction" or not any(
            member.type == "w" and member.ref in self.targets for member in relation.members
        ):
            return
        self.restrictions.append({"relation_id": int(relation.id), "tags": tags,
                                  "members": [{"type": member.type, "ref": int(member.ref), "role": member.role}
                                              for member in relation.members],
                                  "applied_to_routing": False})


def summarize_source_edge(edge_id, way_ids, ways):
    found = [ways[value] for value in way_ids if value in ways]
    refs = [row["tags"].get("ref", "").strip() for row in found]
    junctions = [row["tags"].get("junction", "") for row in found]
    return {"physical_edge_id": edge_id, "source_way_count": len(way_ids), "found_way_count": len(found),
            "all_source_ways_found": len(found) == len(way_ids),
            "all_original_ways_lack_ref": bool(found) and len(found) == len(way_ids) and not any(refs),
            "any_original_way_has_ref": any(refs),
            "all_original_ways_roundabout_or_circular": bool(found) and len(found) == len(way_ids) and
            all(value in {"roundabout", "circular"} for value in junctions),
            "original_ref_values_json": json.dumps(sorted(set(refs)), ensure_ascii=False),
            "original_highways_json": json.dumps(sorted({row['tags'].get('highway', '') for row in found})),
            "original_layer_values_json": json.dumps(sorted({row['tags']['layer'] for row in found if 'layer' in row['tags']})),
            "layer_tag_missing_on_any_source_way": any("layer" not in row["tags"] for row in found) or len(found) != len(way_ids),
            "way_ids_json": json.dumps(way_ids), "diagnostic_path_promoted": False}


def incident_references(physical):
    road_refs = load_script("18_audit_aadf_road_corridors").road_refs
    result = defaultdict(set)
    for row in physical.itertuples(index=False):
        refs = road_refs(row.ref)
        result[int(row.u)].update(refs)
        result[int(row.v)].update(refs)
    return result


def junction_reference_evidence(endpoints, points, nodes, incident, distance_m):
    if any(frame.crs.to_epsg() != 27700 for frame in [endpoints, points, nodes]):
        raise ValueError("Junction evidence requires EPSG:27700")
    road_refs = load_script("18_audit_aadf_road_corridors").road_refs
    point_lookup = points.set_index("count_point_id")
    endpoints = endpoints.reset_index(drop=True)
    pi, ni = nodes.sindex.query(endpoints.geometry, predicate="dwithin", distance=distance_m)
    nearby = defaultdict(list)
    for point_index, node_index in zip(pi, ni):
        nearby[int(point_index)].append(int(node_index))
    rows, witnesses = [], []
    for index, row in enumerate(endpoints.itertuples(index=False)):
        point = point_lookup.loc[row.count_point_id]
        target = road_refs(point.road_name)
        expected = {"named_start": road_refs(point.start_junction_road_name) - target,
                    "named_end": road_refs(point.end_junction_road_name) - target}
        record = {"count_point_id": row.count_point_id, "year": int(row.year), "source_endpoint": row.source_endpoint,
                  "endpoint_is_named_junction_verified": False}
        for label, required in expected.items():
            matches = []
            for node_index in nearby[index]:
                node_id = int(nodes.index[node_index])
                refs = incident.get(node_id, set())
                # Both the target and crossing reference must be incident to this SAME node.
                if required & refs and target & refs:
                    matches.append(node_id)
                    witnesses.append({"count_point_id": row.count_point_id, "year": int(row.year),
                                      "source_endpoint": row.source_endpoint, "expected_label": label,
                                      "osm_node_id": node_id,
                                      "distance_m": float(row.geometry.distance(nodes.geometry.iloc[node_index])),
                                      "matched_cross_refs_json": json.dumps(sorted(required & refs)),
                                      "incident_refs_json": json.dumps(sorted(refs))})
            record[label + "_discriminating_refs_json"] = json.dumps(sorted(required))
            record[label + "_has_discriminating_ref"] = bool(required)
            record[label + "_topological_ref_witness"] = bool(matches)
            record[label + "_witness_node_count"] = len(matches)
        rows.append(record)
    evidence = pd.DataFrame(rows)
    links = []
    for (year, point_id), group in evidence.groupby(["year", "count_point_id"]):
        if set(group.source_endpoint) != {"source_first", "source_last"} or len(group) != 2:
            raise ValueError("Expected exactly two official endpoints")
        by_side = group.set_index("source_endpoint")
        first, last = by_side.loc["source_first"], by_side.loc["source_last"]
        discriminating = bool(first.named_start_has_discriminating_ref and first.named_end_has_discriminating_ref)
        direct = bool(first.named_start_topological_ref_witness and last.named_end_topological_ref_witness)
        swapped = bool(first.named_end_topological_ref_witness and last.named_start_topological_ref_witness)
        status = ("named_refs_not_discriminating" if not discriminating else "both_orders_have_witnesses" if direct and swapped else
                  "source_order_has_witnesses" if direct else "swapped_order_has_witnesses" if swapped else "no_complete_reference_pair")
        links.append({"year": int(year), "count_point_id": point_id, "junction_reference_status": status,
                      "both_names_have_discriminating_refs": discriminating,
                      "source_order_has_reference_witnesses": direct, "swapped_order_has_reference_witnesses": swapped,
                      "endpoint_order_finalized": False})
    return evidence, pd.DataFrame(links), pd.DataFrame(witnesses, columns=["count_point_id", "year", "source_endpoint", "expected_label",
                                                                       "osm_node_id", "distance_m", "matched_cross_refs_json", "incident_refs_json"])


def main():
    config = json.loads((ROOT / "configs/risk/route_source_evidence.json").read_text(encoding="utf-8"))
    builder = load_script("09_build_road_units")
    router = load_script("24_reconstruct_major_road_routes")
    edges = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    physical = builder.physical_roads(edges)
    physical_by_id = physical.set_index("physical_edge_id")
    nodes = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_nodes.parquet")
    incident = incident_references(physical)
    OUT.mkdir(parents=True, exist_ok=True)
    targets, year_inputs, failure_tables = set(), {}, {}
    for year in config["years"]:
        folder = ROOT / "data/processed/major_road_diagnostics_v1"
        failed_path = folder / f"failed_link_diagnosis_{year}.parquet"
        failed = pd.read_parquet(failed_path)
        failure_tables[year] = failed
        missing_ids = {value for text in failed.missing_reference_edge_ids_json.dropna() for value in json.loads(text)}
        targets.update(missing_ids)
        direction_path = folder / f"route_direction_evidence_{year}.parquet"
        directions = pd.read_parquet(direction_path)
        conflicts = set(directions.loc[directions.candidate_passes_geometric_checks & directions.osm_edge_direction_status.eq("neither_order"), "route_id"])
        intervals_path = ROOT / f"data/processed/major_road_routes_v1/route_source_intervals_{year}.parquet"
        intervals = pd.read_parquet(intervals_path)
        targets.update(intervals.loc[intervals.route_id.isin(conflicts), "physical_edge_id"])
        year_inputs[str(year)] = {"failures": router.file_sha256(failed_path), "directions": router.file_sha256(direction_path),
                                  "route_intervals": router.file_sha256(intervals_path)}
    if not targets <= set(physical_by_id.index):
        raise ValueError("Evidence refers to unknown physical source edges")
    way_ids_by_edge = {key: sorted({int(value) for value in builder.tag_values(physical_by_id.loc[key, "osmid"])}) for key in sorted(targets)}
    way_ids = {value for values in way_ids_by_edge.values() for value in values}
    pbf_config = json.loads((ROOT / "configs/risk/osm_snapshot.json").read_text(encoding="utf-8"))
    pbf_path = ROOT / "data/raw/osm" / pbf_config["filename"]
    pbf_manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    pbf_sha = router.file_sha256(pbf_path)
    if pbf_sha != pbf_manifest["sha256"]:
        raise ValueError("Fixed PBF checksum changed")
    print(f"[原始来源] 核查{len(way_ids)}个way及关联转弯限制关系", flush=True)
    handler = WayEvidence(way_ids)
    # Windows libosmium does not reliably accept Chinese file paths.
    handler.apply_buffer(pbf_path.read_bytes(), "pbf", locations=False)
    raw_evidence = {"pbf_sha256": pbf_sha, "target_way_ids": sorted(way_ids),
                    "ways": [handler.ways[key] for key in sorted(handler.ways)],
                    "restrictions": sorted(handler.restrictions, key=lambda row: row["relation_id"]),
                    "source_tags_are_unmodified": True, "restrictions_applied": False}
    (OUT / "original_way_and_restriction_evidence.json").write_text(json.dumps(raw_evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    edge_evidence = pd.DataFrame([summarize_source_edge(key, values, handler.ways) for key, values in way_ids_by_edge.items()])
    edge_evidence.to_parquet(OUT / "source_edge_tag_evidence.parquet", index=False)
    summaries = []
    for year in config["years"]:
        print(f"[原始来源] {year} 短缺编号连接与端点交叉道路编号", flush=True)
        failed = failure_tables[year]
        connectors = failed.loc[failed.connector_status.eq("path_using_missing_reference_edges")]
        link_rows = []
        for row in connectors.itertuples(index=False):
            ids = json.loads(row.missing_reference_edge_ids_json)
            evidence = edge_evidence.set_index("physical_edge_id").loc[ids]
            link_rows.append({"year": year, "count_point_id": row.count_point_id,
                              "missing_reference_length_m": row.missing_reference_length_m,
                              "short_missing_reference_clue": row.missing_reference_length_m <= config["short_missing_reference_total_m"],
                              "all_original_ways_lack_ref": bool(evidence.all_original_ways_lack_ref.all()),
                              "all_missing_edges_are_roundabout_or_circular": bool(evidence.all_original_ways_roundabout_or_circular.all()),
                              "any_original_way_has_ref": bool(evidence.any_original_way_has_ref.any()),
                              "all_source_ways_found": bool(evidence.all_source_ways_found.all()),
                              "diagnostic_path_promoted": False})
        connector_table = pd.DataFrame(link_rows)
        connector_table.to_parquet(OUT / f"connector_original_tag_audit_{year}.parquet", index=False)
        connector_table.to_csv(OUT / f"connector_original_tag_audit_{year}.csv", index=False, encoding="utf-8-sig")
        endpoint_path = ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"
        point_path = ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet"
        year_inputs[str(year)].update({"official_endpoints": router.file_sha256(endpoint_path), "annual_points": router.file_sha256(point_path)})
        endpoint_table, junction_table, witnesses = junction_reference_evidence(
            gpd.read_parquet(endpoint_path), gpd.read_parquet(point_path), nodes, incident, config["junction_node_distance_m"])
        endpoint_table.to_parquet(OUT / f"endpoint_reference_evidence_{year}.parquet", index=False)
        junction_table.to_parquet(OUT / f"link_junction_reference_audit_{year}.parquet", index=False)
        witnesses.to_parquet(OUT / f"junction_reference_witness_nodes_{year}.parquet", index=False)
        summary = {"year": year, "missing_reference_clues": len(connector_table),
                   "short_missing_reference_clues": int(connector_table.short_missing_reference_clue.sum()),
                   "all_missing_edges_roundabout_or_circular_clues": int(connector_table.all_missing_edges_are_roundabout_or_circular.sum()),
                   "original_refs_absent_on_all_source_ways_clues": int(connector_table.all_original_ways_lack_ref.sum()),
                   "source_ways_missing_clues": int((~connector_table.all_source_ways_found).sum()),
                   "junction_reference_status": junction_table.junction_reference_status.value_counts().to_dict(),
                   "witness_node_rows": len(witnesses), "exposure_assignment_finalized": False}
        summaries.append(summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    audit = {"config": config, "pbf_sha256": pbf_sha,
             "osm_edges_sha256": router.file_sha256(ROOT / "data/processed/osm_20250101/road_edges.parquet"),
             "input_sha256": year_inputs, "target_physical_edges": len(targets), "target_ways": len(way_ids),
             "ways_found": len(handler.ways), "restriction_relations_found": len(handler.restrictions),
             "years": summaries, "restrictions_applied": False, "diagnostic_paths_promoted": False}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(audit)
    print("ROUTE SOURCE EVIDENCE AUDIT COMPLETED (no automatic acceptance)")


def write_report(audit):
    lines = ["# 原始道路标签与端点交叉道路编号核查", "",
             "回查已校验的固定2025-01-01 PBF，抽取缺编号连接和方向冲突候选所用way的原始标签及相关restriction关系。保留完整标签、way节点ID、关系成员和来源SHA256，不修改OSM原件或原候选。", "",
             f"目标物理源边{audit['target_physical_edges']:,}条，原始way {audit['target_ways']:,}个，找到{audit['ways_found']:,}个；相关转弯限制关系{audit['restriction_relations_found']:,}条（只提取，未应用）。", "",
             "| 年份 | 缺编号连接线索 | 缺编号总长≤50m | 所有缺编号边为环岛/环行 | 原始way均无ref |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for row in audit["years"]:
        lines.append(f"| {row['year']} | {row['missing_reference_clues']} | {row['short_missing_reference_clues']} | {row['all_missing_edges_roundabout_or_circular_clues']} | {row['original_refs_absent_on_all_source_ways_clues']} |")
    lines += ["", "## 端点路口编号证据", "",
              "只在官方端点30米内查找真实OSM节点；同一个节点必须同时连接目标道路编号与官方命名交叉道路编号。相近但不共享节点的道路不能拼成路口。起终路口名称的编号与源几何首尾作两种顺序比较，保留正序、倒序、两种均支持、无完整证据或无可区分编号。", ""]
    lines += [f"- {row['year']}：`{json.dumps(row['junction_reference_status'], ensure_ascii=False)}`" for row in audit["years"]]
    lines += ["", "## 仍需核查", "",
              "短连接和环岛缺编号不等于已证明属于目标道路；50米是线索分组阈值，不是新匹配接受距离。没有补ref、修改路网或提升候选。",
              "端点附近节点的编号证据仅提示复核次序，尚未证明候选路径到达该节点；同编号多路口、桥隧、端点偏移、普通街名和纯数字路口仍可能无法判定。不作模糊名称匹配，也不按几何首尾顺序强行绑定start/end。",
              "限制关系只针对本轮目标way被选中，不代表全伦敦完整转弯限制库。包含via-way、条件限制、车辆例外等关系，未应用到路由，因此方向检查仍仅是源边证据。缺layer标签为未知，不当作地面层。",
              "2025固定原件不能作为2024及更早路网真值，AADF历史发布日期仍待核验。", "",
              "复现：`.venv/Scripts/python.exe scripts/28_audit_route_source_evidence.py`。产物 `data/processed/route_source_evidence_v1/`；配置 `configs/risk/route_source_evidence.json`。", "",
              "短环岛连接的独立重建实验见 `short_roundabout_experiment.md`。下一步核查实验候选转弯限制及端点路口，改变正式赋值口径前再提交具体方案。", ""]
    (ROOT / "docs/route_source_evidence_audit.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
