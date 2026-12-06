"""生成参数敏感性、确定性抽查清单和局部图，供交通工程复核。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import matplotlib
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import box

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/road_units_v1"


def main():
    spec = importlib.util.spec_from_file_location("matching", ROOT / "scripts/10_match_accidents_to_units.py")
    matcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(matcher)
    config = json.loads((ROOT / "configs/risk/road_units.json").read_text(encoding="utf-8"))
    build_audit = json.loads((OUT / "audit.json").read_text(encoding="utf-8"))
    match_audit = json.loads((OUT / "matching_audit.json").read_text(encoding="utf-8"))
    points = gpd.read_parquet(ROOT / "data/processed/london_collision_points_2025.parquet")
    units = gpd.read_parquet(OUT / "road_units.parquet")
    nodes = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_nodes.parquet")
    edges = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    units_spec = importlib.util.spec_from_file_location("road_units", ROOT / "scripts/09_build_road_units.py")
    units_builder = importlib.util.module_from_spec(units_spec)
    units_spec.loader.exec_module(units_builder)
    physical = units_builder.physical_roads(edges).set_index("physical_edge_id")
    allocation = pd.read_parquet(OUT / "source_edge_allocation.parquet")
    absorbed = allocation.loc[allocation.absorbed_into_intersection]
    absorbed_geometries = {}
    for unit_id, group in absorbed.groupby("unit_id"):
        absorbed_geometries[unit_id] = shapely.union_all(physical.loc[group.physical_edge_id.unique()].geometry.array)
    baseline = pd.read_parquet(OUT / "accident_unit_matches.parquet")
    samples = []
    # Matching-only sensitivities hold all other factors fixed; no tuning against model outcomes.
    junction_rows = units.index[units.unit_type.eq("intersection")]
    node_geometries = nodes.geometry.to_dict()
    junction_members = [(row.unit_id, [node_geometries[n] for n in json.loads(row.node_ids_json)])
                        for row in units.loc[junction_rows].itertuples(index=False)]
    for radius in [15.0, 20.0, 25.0]:
        alternate_units = units.copy()
        if radius != config["intersection_radius_m"]:
            rebuilt = []
            for unit_id, members in junction_members:
                disks = shapely.union_all(shapely.buffer(members, radius, quad_segs=16))
                # Recover whole absorbed source paths; a smaller buffer must not lose hidden line parts.
                lines = [absorbed_geometries[unit_id]] if unit_id in absorbed_geometries else []
                rebuilt.append(shapely.union_all([disks, *lines]))
            alternate_units.loc[junction_rows, "geometry"] = rebuilt
        variant_config = dict(config, intersection_radius_m=radius)
        variant, _ = matcher.match_units(points, alternate_units, variant_config)
        for threshold in [20.0, 30.0, 40.0]:
            # Same ranked segment candidate; only acceptance distance changes.
            intersection = variant.intersection_priority
            segment_available = ~intersection & variant.nearest_distance_m.notna()
            matched = intersection | (segment_available & variant.nearest_distance_m.le(threshold))
            samples.append({"intersection_radius_m": radius, "segment_max_distance_m": threshold,
                            "matched": int(matched.sum()), "fraction": float(matched.mean()),
                            "intersection_matches": int(intersection.sum()),
                            "segment_matches": int((matched & ~intersection).sum()),
                            "multiple_covering_intersections": int(variant.covering_intersection_count.gt(1).sum()),
                            "changes_vs_baseline_assignment": int(variant.unit_id.fillna("").ne(baseline.unit_id.fillna("")).sum())
                            if threshold == config["match_distance_m"] else None})
    sensitivity = pd.DataFrame(samples)
    sensitivity.to_csv(OUT / "parameter_sensitivity.csv", index=False, encoding="utf-8-sig")

    # Choose examples across distinct problems. These are review samples, not a prevalence estimate.
    merged = points.merge(baseline.drop(columns="matching_finalized"), on="collision_index", validate="one_to_one")
    groups = {
        "未匹配": merged.unit_id.isna(),
        "多个路口覆盖": merged.covering_intersection_count.gt(1),
        "类型不一致": merged.junction_detail_type_agreement.eq("disagree_review"),
        "无歧义候选": merged.unit_id.notna() & ~merged.ambiguous & merged.junction_detail_type_agreement.eq("agree"),
    }
    selected = []
    for category, mask in groups.items():
        subset = merged.loc[mask].sort_values("collision_index").head(6).copy()
        subset["review_category"] = category
        selected.append(subset)
    examples = pd.concat(selected, ignore_index=True)
    fields = ["review_category", "collision_index", "date", "time", "junction_detail", "unit_id",
              "unit_type", "nearest_distance_m", "second_distance_m", "covering_intersection_count",
              "ambiguous", "junction_detail_type_agreement", "longitude", "latitude"]
    examples[fields].to_csv(OUT / "manual_review_examples.csv", index=False, encoding="utf-8-sig")
    preview = examples.groupby("review_category", sort=False).head(2).reset_index(drop=True)
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(4, 2, figsize=(13, 18), constrained_layout=True)
    for ax, (_, row) in zip(axes.flat, preview.iterrows()):
        point = row.geometry
        bbox = box(point.x - 110, point.y - 110, point.x + 110, point.y + 110)
        edge_ids = edges.sindex.query(bbox, predicate="intersects")
        roads = edges.iloc[edge_ids]
        roads.plot(ax=ax, color="#929eaa", linewidth=1)
        local_indices = units.sindex.query(bbox, predicate="intersects")
        local = units.iloc[local_indices]
        junctions = local.loc[local.unit_type.eq("intersection")]
        if len(junctions):
            junctions.plot(ax=ax, color="#f4c563", alpha=0.28, edgecolor="#c7983b", linewidth=0.8)
        if pd.notna(row.unit_id):
            chosen = local.loc[local.unit_id.eq(row.unit_id)]
            if len(chosen):
                chosen.plot(ax=ax, color="#2f86b3", alpha=0.55, linewidth=3)
        ax.scatter([point.x], [point.y], color="#bd2929", marker="*", s=110, zorder=10)
        ax.set_xlim(point.x - 110, point.x + 110)
        ax.set_ylim(point.y - 110, point.y + 110)
        ax.set_aspect("equal")
        ax.tick_params(labelsize=7)
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.set_title(f"{row.review_category}  {row.collision_index}\n"
                     f"单元类型: {row.unit_type if pd.notna(row.unit_type) else '未分配'}  "
                     f"事故路口码: {row.junction_detail}", fontsize=10)
        ax.plot([point.x - 90, point.x - 40], [point.y - 90, point.y - 90], color="#333333", linewidth=3)
        ax.text(point.x - 65, point.y - 85, "50米", ha="center", fontsize=8)
    fig.suptitle("道路单元初版：局部复核样例（每格220米 × 220米）\n"
                 "红星=事故；黄区=路口；蓝色=当前候选单元；灰线=原始道路", fontsize=16)
    fig.supxlabel("OSM © OpenStreetMap contributors / ODbL；EPSG:27700。仅作空间审计，不认定匹配正确。", fontsize=10)
    figure_path = ROOT / "reports/road_unit_review_examples.png"
    fig.savefig(figure_path, dpi=130)
    plt.close(fig)

    matches = baseline.unit_id.notna()
    units_with_accidents = int(baseline.loc[matches, "unit_id"].nunique())
    segment_lengths = units.loc[units.unit_type.eq("segment"), "length_m"]
    summary = {
        "units": len(units), "intersections": build_audit["intersections"], "segments": build_audit["segments"],
        "units_with_provisionally_matched_accidents": units_with_accidents,
        "zero_record_units_are_not_confirmed_negative_samples": True,
        "segment_length_quantiles_m": {str(q): float(segment_lengths.quantile(q)) for q in [0, .1, .5, .9, .99, 1]},
        "short_unabsorbed_segments": build_audit["short_unabsorbed_segments"],
        "source_length_conserved": bool(np.isclose(build_audit["allocated_length_m"], build_audit["source_length_m"])),
        "prototype_parameters_finalized": False, "training_labels_ready": False,
        "sampled_case_rows": len(examples), "sensitivity": samples,
    }
    (OUT / "review_audit.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 伦敦道路单元与事故匹配初版", "", "状态：待交通工程复核；参数尚未冻结，不能直接作为最终训练标签。", "",
             "## 单元与来源", "",
             f"- 单元数：{len(units):,}，其中交叉口{build_audit['intersections']:,}，路段{build_audit['segments']:,}。",
             f"- 输入去重后物理道路边：{build_audit['physical_edges']:,}；合成拓扑路径：{build_audit['topological_paths']:,}。",
             f"- 来源长度：{build_audit['source_length_m']:,.3f}米；分配到各单元的长度：{build_audit['allocated_length_m']:,.3f}米，守恒检查通过。",
             f"- 未能并入路口的短路段{build_audit['short_unabsorbed_segments']:,}个，保留并标记；合并簇跨度上界超过15米的{build_audit['cluster_span_over_merge_threshold']:,}个，单独复核。",
             "- 单元ID依赖固定快照、配置和原始拓扑来源；小样例乱序输入后的ID一致性已测试。改参数会产生新版本ID。",
             "- 邻接只按原始拓扑端点、分割点及明确的短路段合并关系建立，不把平面相交当作道路相连。", "",
             "## 本次匹配结果", "",
             f"- 全部事故{match_audit['records']:,}条：有候选单元{match_audit['matched']:,}条（{match_audit['matched_fraction']:.2%}）；未匹配{match_audit['unmatched']:,}条。",
             f"- 路口{match_audit['intersection_matches']:,}条，路段{match_audit['segment_matches']:,}条；匹配歧义{match_audit['ambiguous_matches']:,}条。",
             f"- 多个路口覆盖{match_audit['multiple_covering_intersections']:,}条；路口描述与当前单元类型不一致{match_audit['junction_detail_agreement'].get('disagree_review', 0):,}条。",
             "- 类型不一致是诊断提示，不是已验证错误率；小型路口、停车出入口、几何偏差、合并参数与桥隧均可能影响结果。",
             "- 事故原有junction_detail只用于事后审计，不作为未来预测特征。未匹配、歧义、时间待复核的记录均保留。", "",
             "## 参数对比（单因素控制）", "",
             "保持15米拓扑约束合并和50米短路段规则；只比较路口范围与路段接受距离。所有数字为候选覆盖，不是正确率。",
             "", "| 路口半径 | 路段接受距离 | 有候选事故 | 覆盖率 | 多路口覆盖 |", "| ---: | ---: | ---: | ---: | ---: |"]
    for item in samples:
        lines.append(f"| {item['intersection_radius_m']:.0f}米 | {item['segment_max_distance_m']:.0f}米 | {item['matched']:,} | {item['fraction']:.2%} | {item['multiple_covering_intersections']:,} |")
    lines += ["", "## 待复核事项与默认推进方式", "",
              "先保持20米路口范围、30米路段匹配距离，全部标为初版。不要为了提高覆盖率直接扩大阈值。由李谷涛结合样例与道路定义核查后再冻结参数。",
              "单元数量超过原规划5–8万的预估：该预估不是验收真值；当前保持全路网和小型路口，不按数量强行删路。应结合官方边界、路口定义及规模分析再决定最终粒度。",
              "源长度守恒只覆盖道路几何归属；路口和路段的空间区域存在重叠，不代表暴露量或长度特征已做好。限速、车道等属性仍应按原始道路和单位规则提取。",
              "尚未验证方向和层高；短路段并入路口后的部分线状几何在图中可能延伸至原20米范围外。50米内候选的第二距离不是全局第二近距离。",
              "暂不生成小时级标签或训练模型；后续先处理官方边界、交通量覆盖、历史道路可得性及5条时间歧义记录的观测掩码。", "",
              "## 复核与复现文件", "",
              "- `data/processed/road_units_v1/road_units.parquet`：道路单元。",
              "- `source_edge_allocation.parquet`：原始物理边到单元的长度归属。",
              "- `adjacency.parquet`：单元拓扑邻接。",
              "- `accident_unit_matches.parquet`：逐事故候选归属及质量标记。",
              "- `accident_unit_candidates.parquet`：50米内候选与分层排名。",
              "- `manual_review_examples.csv`：4类各6条确定性样例，非随机统计样本。",
              "- `parameter_sensitivity.csv`：9组参数结果。",
              "- `reports/road_unit_review_examples.png`：8个局部图。", "",
              "运行顺序：`09_build_road_units.py` → `10_match_accidents_to_units.py` → `11_review_unit_matching.py`。", ""]
    (ROOT / "docs/road_unit_matching_2025.md").write_text("\n".join(lines), encoding="utf-8")
    print(sensitivity.to_string(index=False))
    print(f"MANUAL REVIEW PACKET SAVED: {figure_path}")


if __name__ == "__main__":
    main()
