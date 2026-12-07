"""读回13条链路的原始来源，复核节点/环岛分类并生成团队清单与四例图。"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import matplotlib
import pandas as pd
import shapely
from shapely.geometry import LineString, Point, box

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/missing_descriptor_triage_v1"


def main():
    import importlib.util

    spec = importlib.util.spec_from_file_location("triage", ROOT / "scripts/46_triage_missing_endpoint_descriptors.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source, router = module.load_script("35_audit_endpoint_descriptor_semantics"), module.load_script("24_reconstruct_major_road_routes")
    structure = module.load_script("42_experiment_junction_structure_evidence")
    refs = module.load_script("18_audit_aadf_road_corridors").road_refs
    pair_condition = module.load_script("40_audit_unresolved_endpoint_feasibility").pair_necessary_condition
    audit = json.loads((OUT / "audit.json").read_text(encoding="utf-8"))
    assert audit["config"] == json.loads((ROOT / "configs/risk/missing_descriptor_triage.json").read_text(encoding="utf-8"))
    for path, digest in audit["input_sha256"].items():
        assert router.file_sha256(ROOT / path.replace("\\", "/")) == digest
    for name, digest in audit["output_sha256"].items():
        assert router.file_sha256(OUT / name) == digest
    assert router.file_sha256(ROOT / "data/processed/major_road_routes_v1/audit.json") == audit["baseline_audit_sha256"]
    raw = json.loads((OUT / "raw_local_sources.json").read_text(encoding="utf-8"))
    nodes, ways = {r["node_id"]: r for r in raw["nodes"]}, {r["way_id"]: r for r in raw["ways"]}
    rings = {r["component_id"]: r for r in raw["rings"]}
    layers = gpd.read_parquet(OUT / "nearby_explicit_rings.parquet").set_index("component_id")
    table = pd.read_parquet(OUT / "endpoint_descriptor_triage.parquet")
    links = pd.read_csv(OUT / "link_review.csv", dtype={"count_point_id": str})
    assert len(table) == audit["endpoint_descriptor_checks"]
    assert not table.duplicated(["year", "count_point_id", "source_endpoint", "expected_label"]).any()
    assert not table.baseline_candidate_promoted.any() and not table.actual_path_reach_checked.any()
    saved_witnesses = {(r["year"], r["count_point_id"], r["source_endpoint"], r["expected_label"]): r["witnesses"] for r in raw["endpoint_witnesses"]}
    node_frame = gpd.GeoDataFrame([{"node_id": key, "geometry": Point(n["x"], n["y"])} for key, n in nodes.items()], crs=27700)
    eps = {year: gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet") for year in audit["config"]["years"]}
    points = {year: gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet").set_index("count_point_id") for year in audit["config"]["years"]}
    boundary = shapely.union_all(gpd.read_parquet(ROOT / "data/processed/london_lad_dec2024_bfe.parquet").geometry.boundary.array)
    for key, ring in rings.items():
        members = [ways[wid] for wid in ring["way_ids"]]
        assert all(w["tags"].get("junction") in {"roundabout", "circular"} for w in members)
        assert structure.closed_cycle(members) == ring["closed_raw_cycle"]
        assert module.ring_contacts(members, ways, refs) == ring["road_contacts"]
        geometry = shapely.union_all([LineString([(nodes[key]["x"], nodes[key]["y"]) for key in w["node_refs"]]) for w in members])
        assert geometry.equals_exact(layers.loc[key, "geometry"], .000001)
    clues = raw["ring_reference_clues"]
    for row in table.itertuples():
        endpoints = eps[row.year]
        official = endpoints.loc[endpoints.count_point_id.eq(row.count_point_id) & endpoints.source_endpoint.eq(row.source_endpoint)].geometry.iloc[0]
        indexes = node_frame.sindex.query(official, predicate="dwithin", distance=250.)
        node_ids = set(node_frame.iloc[indexes].node_id)
        info = source.descriptor(row.original_text, row.road_name)
        witnesses = source.raw_node_witnesses(info, refs(row.road_name), node_ids, ways, {key: nodes[key]["tags"] for key in node_ids})
        saved = saved_witnesses[(row.year, row.count_point_id, row.source_endpoint, row.expected_label)]
        assert {w["osm_node_id"] for w in witnesses} == {w["osm_node_id"] for w in saved}
        assert len(witnesses) == row.raw_node_witness_count
        distances = [official.distance(Point(nodes[w["osm_node_id"]]["x"], nodes[w["osm_node_id"]]["y"])) for w in saved]
        for w, distance in zip(saved, distances):
            assert abs(w["official_endpoint_distance_m"] - distance) < .000001
        assert any(distance <= 30. for distance in distances) == row.raw_node_evidence_within_30m
        if distances:
            assert abs(min(distances) - row.nearest_raw_witness_m) < .000001
        expected = []
        if info["kind"] == "road_reference":
            target, cross = refs(row.road_name), set(info["road_refs"]) - refs(row.road_name)
            for ring in rings.values():
                if ring["closed_raw_cycle"] and target & set(ring["road_contacts"]) and cross & set(ring["road_contacts"]) and official.distance(layers.loc[ring["component_id"], "geometry"]) <= 250.:
                    expected.append(ring["component_id"])
        matching = [c for c in clues if c["year"] == row.year and c["count_point_id"] == row.count_point_id and c["source_endpoint"] == row.source_endpoint and c["expected_label"] == row.expected_label]
        assert sorted(c["component_id"] for c in matching) == sorted(expected)
        assert row.closed_ring_reference_clues == len(expected)
        assert module.endpoint_status(row.raw_node_evidence_within_30m, bool(witnesses), bool(expected), info["kind"]) == row.status
        if info["kind"] == "local_authority_boundary":
            assert abs(official.distance(boundary) - row.official_to_boundary_m) < .000001
    review = []
    for (year, cp), group in table.groupby(["year", "count_point_id"]):
        point = points[year].loc[cp]
        flags = {(r.source_endpoint, r.expected_label): bool(r.raw_node_evidence_within_30m or (pd.notna(r.official_to_boundary_m) and r.official_to_boundary_m <= 30.)) for r in group.itertuples()}
        pair = pair_condition(flags)
        summary = links.loc[links.year.eq(year) & links.count_point_id.eq(cp)].iloc[0]
        assert summary.same_node_or_boundary_pair_necessary_condition_30m == pair
        assert summary.has_exact_street_name_gap == module.street_name_gap(group)
        category = ("new_exact_raw_witnesses_require_path_replay" if group.additional_raw_witness_nodes.sum() else
                    "exact_name_gap_and_reference_clues_kept_separate" if summary.has_exact_street_name_gap else
                    "explicit_ring_reference_connection_requires_path_replay" if summary.has_closed_ring_reference_clue else
                    "raw_reference_gap_persists_without_explicit_ring_clue")
        relevant = [c for c in clues if c["year"] == year and c["count_point_id"] == cp]
        missing_labels = [label for label in ["named_start", "named_end"] if not group.loc[group.expected_label.eq(label), "raw_node_witness_count"].gt(0).any()
                          and not group.loc[group.expected_label.eq(label), "descriptor_kind"].eq("local_authority_boundary").any()]
        review.append({"year": year, "count_point_id": cp, "road_name": point.road_name,
            "start_junction_text": point.start_junction_road_name, "end_junction_text": point.end_junction_road_name,
            "category": category, "missing_same_node_labels_json": json.dumps(missing_labels),
            "closed_ring_component_ids_json": json.dumps(sorted({c["component_id"] for c in relevant})),
            "additional_raw_witness_records": int(group.additional_raw_witness_nodes.sum()),
            "pair_necessary_condition_30m": pair, "actual_path_reach_checked": False, "baseline_candidate_promoted": False})
    review_table = pd.DataFrame(review)
    review_table.to_csv(OUT / "team_review.csv", index=False, encoding="utf-8-sig")
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    cases = [("17024", "source_last"), ("36803", "source_first"), ("46211", "source_last"), ("97314", "source_last")]
    fig, axes = plt.subplots(2, 2, figsize=(14, 12))
    fig.subplots_adjust(left=.07, right=.97, bottom=.11, top=.88, hspace=.36, wspace=.23)
    for ax, (cp, side) in zip(axes.flat, cases):
        point = points[2025].loc[cp]
        # Fixed diagnostic examples: ring clues at selected ends and a separate exact-name gap.
        endpoints = eps[2025]
        official = endpoints.loc[endpoints.count_point_id.eq(cp) & endpoints.source_endpoint.eq(side)].geometry.iloc[0]
        half = 280.
        extent = box(official.x - half, official.y - half, official.x + half, official.y + half)
        local = roads.iloc[roads.sindex.query(extent, predicate="intersects")]
        local.plot(ax=ax, color="#cbd5e1", linewidth=.8)
        target_refs = refs(point.road_name)
        selected = local.loc[local.ref.map(lambda value, target=target_refs: bool(refs(value) & target))]
        if not selected.empty:
            selected.plot(ax=ax, color="#0284c7", linewidth=2.)
        ring_local = layers.loc[layers.intersects(extent)]
        if not ring_local.empty:
            ring_local.plot(ax=ax, color="#f97316", linewidth=2.8)
        gpd.GeoSeries([official.buffer(30.)], crs=27700).boundary.plot(ax=ax, color="#eab308", linewidth=1.)
        ax.scatter(official.x, official.y, color="#eab308", marker="s", s=55, zorder=8)
        matches = [w for key, ws in saved_witnesses.items() if key[0] == 2025 and key[1] == cp and key[2] == side for w in ws]
        for witness in matches:
            n = nodes[witness["osm_node_id"]]
            ax.scatter(n["x"], n["y"], color="#16a34a", marker="*", s=80, zorder=9)
        ring_count = sum(c["year"] == 2025 and c["count_point_id"] == cp and c["source_endpoint"] == side for c in clues)
        ax.set_title(f"{point.road_name} / CP {cp}: {side}\n{point.start_junction_road_name} -> {point.end_junction_road_name}\nExplicit ring reference clues: {ring_count}; path reach not checked", fontsize=9)
        ax.set_xlim(official.x - half, official.x + half)
        ax.set_ylim(official.y - half, official.y + half)
        ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=3)
    fig.suptitle("Missing descriptor triage: raw node evidence and explicit ring clues remain separate", fontsize=13)
    fig.legend(handles=[Line2D([0], [0], color=c, linewidth=2, marker=marker, label=label) for c, marker, label in [
        ("#0284c7", "", "Target reference roads"), ("#f97316", "", "Explicit circular components"),
        ("#eab308", "s", "Official endpoint / 30m circle"), ("#16a34a", "*", "Exact raw same-node witness")]],
        loc="lower center", bbox_to_anchor=(.5, .015), ncol=2, frameon=False)
    fig.savefig(ROOT / "reports/missing_descriptor_triage_2025.png", dpi=150)
    plt.close(fig)
    category_counts = {str(year): group.category.value_counts().to_dict() for year, group in review_table.groupby("year")}
    proof = {"endpoint_checks_replayed": len(table), "ring_components_replayed": len(rings), "ring_reference_clues_replayed": len(clues),
             "raw_nodes_scanned": audit["raw_nodes_scanned"], "links_reviewed_by_year": category_counts,
             "baseline_unchanged": True, "actual_path_reach_checked": False, "baseline_promotions": 0}
    (ROOT / "reports/missing-descriptor-triage-verification.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 13条端点描述证据缺口的原始来源分类", "",
             f"完整扫描固定PBF的{audit['raw_nodes_scanned']:,}个原始节点，局部250米内{audit['local_raw_nodes']:,}个节点，补全环岛成员后{len(nodes):,}个节点、{len(ways):,}个highway way、{len(rings)}个显式环岛连通组。保留2024/2025各13条目标链路，不缩减研究范围；250米仅为诊断范围，正式条件仍30米。", "",
             "| 2025计数点 | 道路 | 起点原文 | 终点原文 | 新增原始见证记录 | 显式环岛连接线索 |", "| --- | --- | --- | --- | ---: | --- |"]
    for row in review_table.loc[review_table.year.eq(2025)].itertuples():
        lines.append(f"| {row.count_point_id} | {row.road_name} | {row.start_junction_text} | {row.end_junction_text} | {row.additional_raw_witness_records} | {row.closed_ring_component_ids_json} |")
    lines += ["", "2025的26个原始描述包括22个道路编号、2个街名、2个行政边界。每年13条链路中12条有道路编号连接同一显式闭环环岛的线索；CP56694（A316，B353/A205）尚未找到这类闭环线索，需要另查复杂路口结构或原始ref范围。两年共26项环岛配对线索，按端点/描述计数，不是26条道路。", "",
              "MAYLANDS WAY（CP46211）在全部局部原始同节点证据中仍无精确名称；Charlton Church Lane已有3个精确见证节点，不能把另一端没有该街名解释为街名缺失，其待补的是A2204一端的道路连接证据。相同端点文字在2024记录为CP16746、2025为CP97314，按年度保留原ID，不自动合并为同一计数点或声称已证实ID迁移。", "",
              "原始同节点证据与显式环岛线索分别报告。环岛线索要求原始roundabout/circular ways按真实节点闭环，目标与交叉道路分别有真实节点接入同一环岛，且官方端点距其≤250米。接入点可能不同，不能当作两条编号道路的同节点见证；尚未核查同一合格路径是否实际到达，也未确立端点描述的整体路口含义。", "",
              "原始名称只做精确规范化相等；附近名称另存，不据此推断历史改名。行政区边界按官方源单独保留，不把缺节点当作缺边界。各年4种端点/描述配对均保存，未假定MRDB几何顺序就是文字起终顺序。", "",
              f"分类计数：`{json.dumps(category_counts, ensure_ascii=False)}`。这些是复核类别，不是新通过道路数量。", "",
              "复现：运行 `scripts/46_triage_missing_endpoint_descriptors.py`，再运行 `scripts/47_review_missing_descriptor_triage.py`。产物 `data/processed/missing_descriptor_triage_v1/`，团队清单 `team_review.csv`；图 `reports/missing_descriptor_triage_2025.png`；重放记录 `reports/missing-descriptor-triage-verification.json`。基线未变、候选未改、采纳0条。", ""]
    (ROOT / "docs/missing_descriptor_triage.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(proof, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
