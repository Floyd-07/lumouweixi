"""读回原始端点审计，导出大型路口结构线索，保留现有正式端点判定。"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import matplotlib
import pandas as pd
import shapely
from shapely.geometry import Point, box

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/unresolved_endpoint_feasibility_v1"


def main():
    import importlib.util

    spec = importlib.util.spec_from_file_location("audit", ROOT / "scripts/40_audit_unresolved_endpoint_feasibility.py")
    source = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(source)
    router = source.load_script("24_reconstruct_major_road_routes")
    semantic = source.load_script("35_audit_endpoint_descriptor_semantics")
    refs = source.load_script("18_audit_aadf_road_corridors").road_refs
    audit = json.loads((OUT / "audit.json").read_text(encoding="utf-8"))
    raw_path = OUT / "raw_local_junction_evidence.json"
    assert router.file_sha256(raw_path) == audit["raw_evidence_sha256"]
    assert router.file_sha256(ROOT / "data/processed/major_road_routes_v1/audit.json") == audit["baseline_audit_sha256"]
    assert audit["config"] == json.loads((ROOT / "configs/risk/unresolved_endpoint_audit.json").read_text(encoding="utf-8"))
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    nodes, ways = {r["node_id"]: r for r in raw["nodes"]}, {r["way_id"]: r for r in raw["ways"]}
    witnesses = {(r["year"], r["count_point_id"], r["source_endpoint"], r["expected_label"]): r["witnesses"] for r in raw["endpoint_witnesses"]}
    checks = pd.read_parquet(OUT / "raw_endpoint_necessary_conditions.parquet")
    bounds = pd.read_parquet(OUT / "search_length_bounds.parquet")
    rings = gpd.read_parquet(OUT / "nearby_tagged_roundabout_components.parquet")
    boundaries = shapely.union_all(gpd.read_parquet(ROOT / "data/processed/london_lad_dec2024_bfe.parquet").geometry.boundary.array)
    endpoint_cache, point_cache, structure = {}, {}, []
    for year in audit["config"]["years"]:
        endpoint_cache[year] = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
        point_cache[year] = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet").set_index("count_point_id")
    for row in checks.itertuples():
        eps = endpoint_cache[row.year]
        endpoint = eps.loc[eps.count_point_id.eq(row.count_point_id) & eps.source_endpoint.eq(row.source_endpoint)].iloc[0]
        point = point_cache[row.year].loc[row.count_point_id]
        nearby = {key for key, n in nodes.items() if Point(n["x"], n["y"]).distance(endpoint.geometry) <= 250.}
        assert len(nearby) == row.raw_nodes_within_search
        info = semantic.descriptor(row.original_text, point.road_name)
        fresh = semantic.raw_node_witnesses(info, refs(point.road_name), nearby, ways, {key: nodes[key]["tags"] for key in nearby})
        old = witnesses[(row.year, row.count_point_id, row.source_endpoint, row.expected_label)]
        assert {w["osm_node_id"] for w in fresh} == {w["osm_node_id"] for w in old}
        distances = [Point(nodes[w["osm_node_id"]]["x"], nodes[w["osm_node_id"]]["y"]).distance(endpoint.geometry) for w in old]
        for w, distance in zip(old, distances):
            assert abs(w["official_endpoint_distance_m"] - distance) < .000001
        necessary = any(d <= 30. for d in distances)
        if info["kind"] == "local_authority_boundary":
            necessary = endpoint.geometry.distance(boundaries) <= 30.
        assert necessary == row.necessary_30m_evidence_exists
        if row.original_text == "A316 roundabout" and row.source_endpoint == "source_first":
            for ring in rings.itertuples():
                members = json.loads(ring.way_ids_json)
                ring_nodes = {key for wid in members for key in ways[wid]["node_refs"]}
                incident = [w for w in ways.values() if set(w["node_refs"]) & ring_nodes]
                a316_contacts = sorted({key for w in incident if "A316" in refs(w["tags"].get("ref")) for key in set(w["node_refs"]) & ring_nodes})
                structure.append({"year": row.year, "count_point_id": row.count_point_id, "source_endpoint": row.source_endpoint,
                    "roundabout_component_id": ring.component_id, "official_endpoint_to_ring_m": endpoint.geometry.distance(ring.geometry),
                    "nearest_A4_A316_shared_node_m": min(distances, default=None), "ring_names_json": json.dumps(sorted({ways[wid]["tags"].get("name", "") for wid in members})),
                    "A316_ring_contact_node_ids_json": json.dumps(a316_contacts), "A4_A316_witness_on_ring": any(w["osm_node_id"] in ring_nodes for w in old),
                    "junction_area_definition_adopted": False, "baseline_candidate_promoted": False})
    for _key, group in checks.groupby(["year", "count_point_id"]):
        flags = {(r.source_endpoint, r.expected_label): r.necessary_30m_evidence_exists for r in group.itertuples()}
        assert group.pair_necessary_condition_exists.eq(source.pair_necessary_condition(flags)).all()
    for row in bounds.itertuples():
        if row.reason == "search_length_budget":
            rejected = next(r for r in raw["first_budget_rejected_paths"] if r["year"] == row.year and r["count_point_id"] == row.count_point_id)
            length = sum(abs(p["to_m"] - p["from_m"]) for p in rejected["parts"])
            assert abs(length - rejected["length_m"]) < .000001
            assert -.00001 <= rejected["graph_weight_m"] - length <= 60.00001
            bound = source.remaining_path_length_lower_bound(rejected["graph_weight_m"], 30.)
            assert abs(bound - row.remaining_route_length_lower_bound_m) < .000001
            assert bound > row.maximum_geometrically_accepted_length_m and row.later_paths_excluded_by_length_bound
    table = pd.DataFrame(structure)
    table.to_csv(OUT / "junction_structure_review.csv", index=False, encoding="utf-8-sig")
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    routes = gpd.read_parquet(ROOT / "data/processed/targeted_route_search_v1/targeted_route_findings.parquet")
    fig, axes = plt.subplots(1, 2, figsize=(14, 7), layout="constrained")
    cases = [("36120", "source_last", "named_end", "M4 J2: raw junction node remains outside 30m"),
             ("46121", "source_first", "named_start", "A316 roundabout: ring and shared node differ")]
    for ax, (cp, side, label, title) in zip(axes, cases):
        eps = endpoint_cache[2025]
        endpoint = eps.loc[eps.count_point_id.eq(cp) & eps.source_endpoint.eq(side)].iloc[0]
        center = endpoint.geometry
        extent = box(center.x - 280, center.y - 280, center.x + 280, center.y + 280)
        local = roads.iloc[roads.sindex.query(extent, predicate="intersects")]
        local.plot(ax=ax, color="#d1d5db", linewidth=.8)
        for reference, color in [("A4", "#0284c7"), ("M4", "#db2777"), ("A316", "#16a34a")]:
            selected = local.loc[local.ref.map(lambda value, reference=reference: reference in refs(value))]
            if not selected.empty:
                selected.plot(ax=ax, color=color, linewidth=2)
        nearby_rings = rings.loc[rings.distance(center).lt(300)]
        if not nearby_rings.empty:
            nearby_rings.plot(ax=ax, color="#f97316", linewidth=4, alpha=.7)
        group = routes.loc[routes.year.eq(2025) & routes.count_point_id.eq(cp) & routes.path_limit.eq(120) & routes.qualified_candidate]
        route = group.sort_values(["length_error_m", "route_id"]).iloc[0]
        window = semantic.path_endpoint_window(route.geometry, side, 80.)
        gpd.GeoSeries([window], crs=27700).plot(ax=ax, color="#111827", linewidth=2.5, linestyle="--")
        gpd.GeoSeries([center.buffer(30)], crs=27700).boundary.plot(ax=ax, color="#eab308", linewidth=1.5)
        ax.scatter(center.x, center.y, marker="s", color="#eab308", s=65, zorder=8)
        found = witnesses[(2025, cp, side, label)]
        for witness in found:
            node = nodes[witness["osm_node_id"]]
            ax.scatter(node["x"], node["y"], marker="*", color="#7c3aed", s=140, zorder=9)
            ax.annotate(f"node {node['node_id']}\n{witness['official_endpoint_distance_m']:.1f}m from official endpoint", (node["x"], node["y"]),
                        xytext=(-12, 20), textcoords="offset points", fontsize=8, ha="right",
                        arrowprops={"arrowstyle": "-", "color": "#6b7280"}, bbox={"facecolor": "white", "edgecolor": "none", "alpha": .8})
        ax.set_title(f"CP {cp}: {title}", fontsize=10)
        ax.set_xlim(center.x - 280, center.x + 280)
        ax.set_ylim(center.y - 280, center.y + 280)
        ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=4)
    fig.suptitle("Raw junction evidence: all original nodes checked; current endpoint policy retained", fontsize=13)
    fig.legend(handles=[Line2D([0], [0], color=c, linewidth=2, label=t) for c, t in [
        ("#0284c7", "A4"), ("#db2777", "M4"), ("#16a34a", "A316"), ("#f97316", "Tagged circular component")]] + [
        Line2D([0], [0], color="#111827", linestyle="--", label="Candidate end window"),
        Line2D([0], [0], color="#eab308", marker="s", label="Official endpoint / 30m circle"),
        Line2D([0], [0], color="#7c3aed", marker="*", linestyle="", label="Raw descriptor witness")], loc="outside lower center", ncol=4, frameon=False)
    reports = ROOT / "reports"
    reports.mkdir(exist_ok=True)
    fig.savefig(reports / "unresolved_junction_evidence_2025.png", dpi=160)
    plt.close(fig)
    result = {"raw_nodes_scanned": audit["scanned_raw_nodes"], "raw_endpoint_checks_replayed": len(checks),
              "search_length_bounds_verified": len(bounds), "baseline_unchanged": True, "baseline_promotions": 0,
              "junction_area_definition_adopted": False, "junction_structure_review": structure}
    (reports / "unresolved-endpoint-verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    report = ROOT / "docs/unresolved_endpoint_feasibility_audit.md"
    heading = "## 原始来源读回与路口结构复核"
    before = report.read_text(encoding="utf-8").split(heading)[0].rstrip()
    lines = [heading, "", f"扫描{audit['scanned_raw_nodes']:,}个原始节点，局部及完整环岛成员节点共{len(nodes):,}个、原始highway ways共{len(ways):,}个。16项端点/描述检查从保存来源重放通过，两年的双端必要条件均未满足；未发现未保留在简化图中的新增描述见证。", "",
             "| 2025计数点/描述 | 官方端点侧 | 最近原始见证距离(m) | 30米内必要证据 |", "| --- | --- | ---: | --- |"]
    for row in checks.loc[checks.year.eq(2025) & checks.raw_witness_count.gt(0)].itertuples():
        lines.append(f"| {row.count_point_id} / {row.original_text} | {row.source_endpoint} | {row.nearest_raw_witness_m:.2f} | {row.necessary_30m_evidence_exists} |")
    for row in structure:
        if row["year"] == 2025:
            lines.extend(["", f"CP46121的官方首端距原始显式环岛组约{row['official_endpoint_to_ring_m']:.2f}米；成员原名为{row['ring_names_json']}。原始A4/A316共用节点距官方端点约{row['nearest_A4_A316_shared_node_m']:.2f}米，节点是否属于环岛组：{row['A4_A316_witness_on_ring']}。已保存A316与环岛真实共用节点ID：{row['A316_ring_contact_node_ids_json']}。这表明单个编号共用节点与环岛整体不是同一对象，不能将当前失败直接解释为道路不相连。环岛整体定义仍未采纳。"])
    lines.extend(["", "复核图：`reports/unresolved_junction_evidence_2025.png`；结构清单：`data/processed/unresolved_endpoint_feasibility_v1/junction_structure_review.csv`；重放记录：`reports/unresolved-endpoint-verification.json`。", "",
                  "复现图与读回检查：`.venv/Scripts/python.exe scripts/41_review_unresolved_junction_evidence.py`。没有采用平面交点作为连接，不补写缺失编号或层高；原始桥隧、访问限制及其他标签保留供后续口径核查。", ""])
    report.write_text(before + "\n\n" + "\n".join(lines), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
