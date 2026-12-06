"""道路编号约束的计数点种子与保守走廊建议；不是最终DfT道路链路暴露量。"""

from __future__ import annotations

import importlib.util
import json
import re
from collections import defaultdict
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/aadf_corridor_v1"


def road_refs(value):
    if value is None or pd.isna(value):
        return set()
    # Exact reference tokens: A1 must not match A10; A1(M) remains distinct from A1.
    text = str(value).upper()
    return {re.sub(r"\s+", "", token) for token in
            re.findall(r"(?<![A-Z0-9])(?:A|B|M)\s*\d+(?:\s*\(\s*M\s*\))?(?![A-Z0-9])", text)}


def walk_corridor(seed_id, reference, roads_by_id, adjacency, refs_by_edge,
                  target_length_m, endpoint_refs):
    seed = roads_by_id[seed_id]
    selected = {seed_id}
    seed_length = seed.geometry.length
    per_side_budget = max(0.0, target_length_m - seed_length) / 2
    stops = []
    for initial_node in [int(seed.u), int(seed.v)]:
        node, previous, used = initial_node, seed_id, 0.0
        while True:
            incident = adjacency[node]
            other_references = {r for edge_id, _ in incident for r in refs_by_edge[edge_id]
                                if reference != r}
            if other_references & endpoint_refs:
                stops.append("named_endpoint_junction")
                break
            candidates = [(edge_id, neighbor) for edge_id, neighbor in incident
                          if edge_id != previous and reference in refs_by_edge[edge_id]]
            candidates = sorted(set(candidates))
            if not candidates:
                stops.append("end_of_same_reference")
                break
            if len(candidates) != 1:
                stops.append("same_reference_branch")
                break
            edge_id, neighbor = candidates[0]
            if edge_id in selected:
                stops.append("loop_or_already_visited")
                break
            length = roads_by_id[edge_id].geometry.length
            if used + length > per_side_budget:
                stops.append("length_budget")
                break
            selected.add(edge_id)
            used += length
            previous, node = edge_id, neighbor
    return selected, stops


def main():
    config = json.loads((ROOT / "configs/risk/aadf_corridor.json").read_text(encoding="utf-8"))
    units_config = json.loads((ROOT / "configs/risk/road_units.json").read_text(encoding="utf-8"))
    unit_audit = json.loads((ROOT / "data/processed/road_units_v1/audit.json").read_text(encoding="utf-8"))
    if units_config != unit_audit["config"]:
        raise ValueError("Rebuild road units before matching changed configuration")
    spec = importlib.util.spec_from_file_location("road_unit_sources", ROOT / "scripts/09_build_road_units.py")
    source = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(source)
    edges = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    roads = source.physical_roads(edges).sort_values("physical_edge_id").reset_index(drop=True)
    roads_by_id = {row.physical_edge_id: row for row in roads.itertuples(index=False)}
    refs_by_edge = {key: road_refs(row.ref) for key, row in roads_by_id.items()}
    adjacency = defaultdict(list)
    for key, row in roads_by_id.items():
        adjacency[int(row.u)].append((key, int(row.v)))
        adjacency[int(row.v)].append((key, int(row.u)))
    lineage = pd.read_parquet(ROOT / "data/processed/road_units_v1/source_edge_allocation.parquet")
    if set(lineage.physical_edge_id) != set(roads_by_id):
        raise ValueError("Road source IDs no longer align with lineage")
    inside = pd.read_parquet(ROOT / "data/processed/boundary_audit_v1/unit_district_assignment.parquet")
    inside_ids = set(inside.loc[~inside.outside_london, "unit_id"])
    OUT.mkdir(parents=True, exist_ok=True)
    summaries = []
    for year in config["years"]:
        print(f"[AADF道路编号] {year} 种子核对与有界走廊", flush=True)
        points = gpd.read_parquet(ROOT / f"data/processed/aadf_audit_v1/count_points_{year}.parquet")
        pi, ri = roads.sindex.query(points.geometry, predicate="dwithin", distance=config["seed_search_m"])
        distances = shapely.distance(points.geometry.array.take(pi), roads.geometry.array.take(ri))
        candidates = pd.DataFrame({"point_row": pi, "road_row": ri, "distance_m": distances})
        candidates["count_point_id"] = points.count_point_id.iloc[pi].to_numpy()
        candidates["physical_edge_id"] = roads.physical_edge_id.iloc[ri].to_numpy()
        candidates["dft_road_name"] = points.road_name.iloc[pi].to_numpy()
        candidates["osm_road_ref"] = roads.ref.iloc[ri].to_numpy()
        candidates["ref_agrees"] = [bool(road_refs(name) & refs_by_edge[edge])
                                      for name, edge in zip(candidates.dft_road_name, candidates.physical_edge_id)]
        candidates.to_parquet(OUT / f"seed_candidates_{year}.parquet", index=False)
        groups = {int(key): group.sort_values(["distance_m", "physical_edge_id"], kind="stable")
                  for key, group in candidates.groupby("point_row")}
        seed_records, corridor_records = [], []
        for index, point in enumerate(points.itertuples(index=False)):
            refs = road_refs(point.road_name)
            record = {"count_point_id": point.count_point_id, "year": year,
                      "dft_road_name": point.road_name, "estimation_method": point.estimation_method,
                      "seed_physical_edge_id": None, "seed_distance_m": None,
                      "nearest_geometric_ref_agrees": None,
                      "seed_tied": False, "status": "no_road_within_search_radius",
                      "usable_as_prediction_feature": False}
            group = groups.get(index)
            if not refs:
                record["status"] = "no_specific_road_reference"
            elif group is not None:
                record["nearest_geometric_ref_agrees"] = bool(group.iloc[0].ref_agrees)
                named = group.loc[group.ref_agrees]
                if named.empty:
                    record["status"] = "no_same_reference_candidate"
                else:
                    chosen = named.iloc[0]
                    record["seed_distance_m"] = float(chosen.distance_m)
                    record["seed_physical_edge_id"] = chosen.physical_edge_id
                    tied = len(named) > 1 and abs(float(named.iloc[1].distance_m) - float(chosen.distance_m)) <= config["seed_tie_tolerance_m"]
                    record["seed_tied"] = tied
                    if chosen.distance_m > config["seed_accept_m"]:
                        record["status"] = "same_reference_beyond_accept_distance"
                    elif tied:
                        record["status"] = "same_reference_tie_review"
                    else:
                        record["status"] = "road_reference_seed_proposal"
                        length = pd.to_numeric(point.link_length_km, errors="coerce")
                        if pd.isna(length) or length <= 0:
                            selected, stops = {chosen.physical_edge_id}, ["no_link_length"]
                            budget = None
                        else:
                            budget = min(float(length) * 1000, config["maximum_corridor_length_m"])
                            reference = min(refs & refs_by_edge[chosen.physical_edge_id])
                            endpoint_refs = road_refs(point.start_junction_road_name) | road_refs(point.end_junction_road_name)
                            selected, stops = walk_corridor(chosen.physical_edge_id, reference, roads_by_id,
                                                            adjacency, refs_by_edge, budget, endpoint_refs)
                        record["corridor_edges"] = len(selected)
                        record["corridor_length_m"] = sum(roads_by_id[key].geometry.length for key in selected)
                        record["dft_link_length_m"] = float(length) * 1000 if pd.notna(length) else None
                        record["diagnostic_length_budget_m"] = budget
                        record["stop_reasons_json"] = json.dumps(stops)
                        record["start_junction_text"] = point.start_junction_road_name
                        record["end_junction_text"] = point.end_junction_road_name
                        for edge_id in sorted(selected):
                            corridor_records.append({"count_point_id": point.count_point_id, "year": year,
                                                      "physical_edge_id": edge_id,
                                                      "seed": edge_id == chosen.physical_edge_id,
                                                      "usable_as_prediction_feature": False})
            seed_records.append(record)
        seeds = pd.DataFrame(seed_records)
        seeds.to_parquet(OUT / f"seed_review_{year}.parquet", index=False)
        seeds.to_csv(OUT / f"seed_review_{year}.csv", index=False, encoding="utf-8-sig")
        corridor = pd.DataFrame(corridor_records)
        corridor.to_parquet(OUT / f"proposed_corridor_edges_{year}.parquet", index=False)
        association = corridor.merge(lineage[["physical_edge_id", "unit_id", "allocated_length_m"]],
                                      on="physical_edge_id", validate="many_to_many")
        association = association.groupby(["count_point_id", "year", "unit_id"]).agg(
            overlapping_source_length_m=("allocated_length_m", "sum"),
            source_edge_count=("physical_edge_id", "nunique")).reset_index()
        association["exposure_assignment_finalized"] = False
        association.to_parquet(OUT / f"proposed_corridor_unit_links_{year}.parquet", index=False)
        linked_inside = set(association.unit_id) & inside_ids
        summaries.append({"year": year, "points": len(points), "seed_status": seeds.status.value_counts().to_dict(),
                          "nearest_geometric_reference_mismatches": int(seeds.nearest_geometric_ref_agrees.eq(False).sum()),
                          "proposed_corridor_source_edges": int(corridor.physical_edge_id.nunique()),
                          "proposed_inside_unit_links": len(linked_inside), "inside_units_denominator": len(inside_ids),
                          "proposed_inside_fraction": len(linked_inside) / len(inside_ids),
                          "multiple_count_points_same_proposed_unit": int(association.groupby("unit_id").count_point_id.nunique().gt(1).sum())})
    audit = {"config": config, "unit_version": unit_audit["version"], "years": summaries,
             "exposure_assignment_finalized": False, "historical_availability_validated": False,
             "notes": ["Reference match does not prove DfT link endpoint, traffic direction or elevation agreement.",
                       "Conservative bounded corridor proposals stop at branches/named junctions/length budget.",
                       "No AADF values are summed or imputed onto units; corridor associations are review-only.",
                       "Same source edge may span multiple units; source-length overlap retained without claiming full unit coverage."]}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# AADF道路编号与链路候选审计", "",
             "在原先点到单元空间关联之外，新增道路编号精确核对和拓扑有界走廊建议。当前均为诊断，不作为已验证暴露量。", "",
             "| 年份 | 计数点 | 道路编号种子建议 | 同编号同距待查 | 无具体道路编号 | 走廊建议触及的区内单元 |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for row in summaries:
        status = row["seed_status"]
        lines.append(f"| {row['year']} | {row['points']:,} | {status.get('road_reference_seed_proposal', 0):,} | {status.get('same_reference_tie_review', 0):,} | {status.get('no_specific_road_reference', 0):,} | {row['proposed_inside_unit_links']:,} |")
    lines += ["", "## 判定与限制", "",
              "A1与A10不会混同，A1(M)保留为不同编号；U、C等没有具体道路编号的行不以空编号冒充匹配。搜索50米内同编号道路，接受30米内且未同距的种子。平行同编号道路同距时单列待查。",
              "走廊只沿唯一的同编号连接继续，遇分叉、记录起终交叉道路编号或长度预算停止。长度预算最多5公里，两侧分配剩余预算；它是保守诊断，不是完整路链重建。部分路口名称仅为文字或数字，无法从编号规则验证；单向与桥隧仍未核验。",
              "原始AADF不写到道路单元，也不因候选数量提高而宣称真实覆盖率提高。一个单元多个计数点保留多关联，不相加。道路来源长度相交部分单独存储，不能视为完整单元暴露量。",
              "需与李谷涛的EB-SPF路口主次路与路段暴露量定义对齐，再评估道路链路端点、长度和方向。2025全年的AADF仍是事后数据，不进入2025预测。", "",
              "配置：`configs/risk/aadf_corridor.json`；复现脚本：`18_audit_aadf_road_corridors.py`；产物：`data/processed/aadf_corridor_v1/`。", ""]
    (ROOT / "docs/aadf_road_corridor_audit.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2), flush=True)
    print("AADF ROAD CORRIDOR AUDIT COMPLETED")


if __name__ == "__main__":
    main()
