"""区分环岛源区间遍历与真实接入节点到达，独立实验不改正式判定。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import matplotlib
import pandas as pd
from shapely.geometry import Point, box

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/ring_contact_node_experiment_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def contact_witnesses(contacts, xy, official, reached, length, side, threshold=30.):
    """Both distances apply to the same original node ID inside the clipped path."""
    found = []
    for node_id in sorted(contacts):
        distance = official.distance(Point(*xy[node_id]))
        if distance > threshold:
            continue
        gaps = [position if side == "source_first" else length - position for position in reached.get(node_id, [])]
        valid = [gap for gap in gaps if -.00001 <= gap <= threshold + .00001]
        if valid:
            found.append({"osm_node_id": node_id, "official_endpoint_to_node_m": distance,
                          "along_path_from_endpoint_m": max(0., min(valid))})
    return found


def classify_link(group):
    qualified = group.loc[group.qualified_candidate]
    if qualified.previous_structure_pair_evidence.any():
        return "previous_ring_traversal_pair_already_supported"
    if qualified.contact_augmented_pair_evidence.any():
        return "additional_same_candidate_pair_from_actual_ring_contact"
    if qualified.contact_added_endpoint.any():
        return "contact_added_endpoint_but_same_candidate_pair_incomplete"
    return "no_additional_endpoint_evidence_from_ring_contacts"


def main():
    config = json.loads((ROOT / "configs/risk/ring_contact_node_experiment.json").read_text(encoding="utf-8"))
    if (config["endpoint_distance_m"] != 30. or not config["require_original_target_reference_contact"]
            or not config["require_exact_raw_node_identity"] or not config["require_same_candidate_pair"]
            or config["endpoint_semantics_finalized"] or config["baseline_promotions"] != 0):
        raise ValueError("Review contact-node experiment rules before changing scope")
    router = load_script("24_reconstruct_major_road_routes")
    previous_folder = ROOT / "data/processed/ring_path_evidence_experiment_v1"
    previous_path = previous_folder / "audit.json"
    previous = json.loads(previous_path.read_text(encoding="utf-8"))
    if previous["config"]["years"] != config["years"]:
        raise ValueError("Comparison years changed")
    for name, digest in previous["output_sha256"].items():
        if router.file_sha256(previous_folder / name) != digest:
            raise ValueError("Previous ring-path evidence changed")
    for path, digest in previous["input_sha256"].items():
        if router.file_sha256(ROOT / path.replace("\\", "/")) != digest:
            raise ValueError("Previous candidate sources changed")
    baseline_path = ROOT / "data/processed/major_road_routes_v1/audit.json"
    if router.file_sha256(baseline_path) != previous["baseline_audit_sha256"]:
        raise ValueError("Baseline version changed")
    triage_folder = ROOT / "data/processed/missing_descriptor_triage_v1"
    triage = json.loads((triage_folder / "audit.json").read_text(encoding="utf-8"))
    for name, digest in triage["output_sha256"].items():
        if router.file_sha256(triage_folder / name) != digest:
            raise ValueError("Raw ring sources changed")
    raw = json.loads((triage_folder / "raw_local_sources.json").read_text(encoding="utf-8"))
    xy = {row["node_id"]: (row["x"], row["y"]) for row in raw["nodes"]}
    rings = {row["component_id"]: row for row in raw["rings"]}
    ways = {row["way_id"]: row for row in raw["ways"]}
    refs = load_script("18_audit_aadf_road_corridors").road_refs
    structure = load_script("42_experiment_junction_structure_evidence")
    triage_module = load_script("46_triage_missing_endpoint_descriptors")
    for ring in rings.values():
        members = [ways[key] for key in ring["way_ids"]]
        if structure.closed_cycle(members) != ring["closed_raw_cycle"] or triage_module.ring_contacts(members, ways, refs) != ring["road_contacts"]:
            raise ValueError("Raw ring cycle or reference contacts disagree")
    routes = gpd.read_parquet(previous_folder / "unchanged_route_comparison.parquet")
    old_endpoints = pd.read_parquet(previous_folder / "actual_endpoint_evidence.parquet")
    old_overlaps = pd.read_parquet(previous_folder / "actual_ring_source_overlap.parquet")
    ring_layers = gpd.read_parquet(triage_folder / "nearby_explicit_rings.parquet").set_index("component_id")
    clues = {}
    for clue in raw["ring_reference_clues"]:
        key = clue["year"], clue["count_point_id"], clue["source_endpoint"], clue["expected_label"], clue["component_id"]
        clues[key] = clue
    trace_path = ROOT / "data/processed/experimental_turn_audit_v1/physical_raw_trace_audit.parquet"
    trace_frame = pd.read_parquet(trace_path)
    if not trace_frame.resolved.all():
        raise ValueError("Raw source traces unresolved")
    traces = {row.physical_edge_id: json.loads(row.segments_json) for row in trace_frame.itertuples()}
    via = load_script("33_audit_via_way_and_endpoint_witnesses")
    pair = load_script("48_experiment_ring_path_endpoint_evidence").pair_flags
    inputs = {}
    interval_cache, endpoint_cache = {}, {}
    for year in config["years"]:
        interval_path = ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet"
        endpoint_path = ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"
        interval_cache[year], endpoint_cache[year] = pd.read_parquet(interval_path), gpd.read_parquet(endpoint_path)
        for path in [interval_path, endpoint_path]:
            inputs[str(path.relative_to(ROOT))] = router.file_sha256(path)
    route_rows, endpoint_rows, details = [], [], []
    for route in routes.to_dict("records"):
        year, cp, route_id = route["year"], route["count_point_id"], route["route_id"]
        intervals = interval_cache[year]
        parts = intervals.loc[intervals.route_id.eq(route_id)].sort_values("sequence")
        reached, length = via.reached_node_measures(parts, traces, .00001)
        if abs(length - route["length_m"]) > .001:
            raise ValueError("Candidate actual length differs from source intervals")
        old_rows = old_endpoints.loc[old_endpoints.route_id.eq(route_id)]
        if len(old_rows) != 4:
            raise ValueError("Candidate endpoint descriptors incomplete")
        flags, previous_flags, added = {}, {}, False
        for old in old_rows.itertuples():
            endpoints = endpoint_cache[year]
            official = endpoints.loc[endpoints.count_point_id.eq(cp) & endpoints.source_endpoint.eq(old.source_endpoint)].geometry.iloc[0]
            matching = old_overlaps.loc[old_overlaps.route_id.eq(route_id) & old_overlaps.source_endpoint.eq(old.source_endpoint)
                                        & old_overlaps.expected_label.eq(old.expected_label)]
            supported_ids, node_ids = [], set()
            for overlap in matching.itertuples():
                ring = rings[overlap.component_id]
                clue = clues[(year, cp, old.source_endpoint, old.expected_label, overlap.component_id)]
                contacts = {node for reference in clue["target_references"] for node in ring["road_contacts"].get(reference, [])}
                witnesses = contact_witnesses(contacts, xy, official, reached, length, old.source_endpoint)
                distance = official.distance(ring_layers.loc[overlap.component_id, "geometry"])
                supported = ring["closed_raw_cycle"] and distance <= 30. and bool(witnesses)
                if supported:
                    supported_ids.append(overlap.component_id)
                    node_ids.update(w["osm_node_id"] for w in witnesses)
                details.append({"year": year, "count_point_id": cp, "route_id": route_id, "source_endpoint": old.source_endpoint,
                    "expected_label": old.expected_label, "component_id": overlap.component_id, "official_to_ring_m": distance,
                    "actual_ring_traversal_overlap_m": overlap.actual_window_ring_source_overlap_m,
                    "positive_ring_traversal_supported": overlap.ring_structure_support,
                    "contact_node_evidence_supported": bool(supported), "contact_witnesses": witnesses,
                    "qualified_candidate": route["qualified_candidate"], "semantics_finalized": False})
            flag = bool(old.experimental_evidence or supported_ids)
            previous_flags[(old.source_endpoint, old.expected_label)] = bool(old.experimental_evidence)
            flags[(old.source_endpoint, old.expected_label)] = flag
            added |= bool(supported_ids and not old.experimental_evidence)
            endpoint_rows.append({"year": year, "count_point_id": cp, "route_id": route_id, "source_endpoint": old.source_endpoint,
                "expected_label": old.expected_label, "original_text": old.original_text, "descriptor_kind": old.descriptor_kind,
                "qualified_candidate": route["qualified_candidate"], "previous_structure_evidence": old.experimental_evidence,
                "contact_augmented_evidence": flag, "ring_contact_component_ids_json": json.dumps(supported_ids),
                "reached_contact_node_ids_json": json.dumps(sorted(node_ids)), "endpoint_semantics_finalized": False})
        if pair(previous_flags) != route["experimental_pair_evidence"]:
            raise ValueError("Previous same-candidate pair differs")
        route_rows.append({**route, "previous_structure_pair_evidence": route["experimental_pair_evidence"],
            "contact_augmented_pair_evidence": pair(flags), "contact_added_endpoint": added,
            "endpoint_semantics_finalized": False, "baseline_candidate_promoted": False})
    result = gpd.GeoDataFrame(route_rows, geometry="geometry", crs=27700)
    endpoints_result = pd.DataFrame(endpoint_rows)
    link_rows = []
    for (year, cp), group in result.groupby(["year", "count_point_id"]):
        link_rows.append({"year": int(year), "count_point_id": cp, "candidate_count": len(group),
            "qualified_candidates": int(group.qualified_candidate.sum()),
            "previous_qualified_pair_count": int((group.qualified_candidate & group.previous_structure_pair_evidence).sum()),
            "contact_augmented_qualified_pair_count": int((group.qualified_candidate & group.contact_augmented_pair_evidence).sum()),
            "diagnosis": classify_link(group), "baseline_candidate_promoted": False, "endpoint_semantics_finalized": False})
    links = pd.DataFrame(link_rows)
    OUT.mkdir(parents=True, exist_ok=True)
    result.to_parquet(OUT / "unchanged_route_comparison.parquet", index=False)
    endpoints_result.to_parquet(OUT / "actual_contact_endpoint_evidence.parquet", index=False)
    (OUT / "raw_contact_findings.json").write_text(json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8")
    links.to_csv(OUT / "team_link_review.csv", index=False, encoding="utf-8-sig")
    # Read back single-candidate flags without ever taking a union across different routes.
    saved = gpd.read_parquet(OUT / "unchanged_route_comparison.parquet").set_index("route_id")
    for route_id, group in pd.read_parquet(OUT / "actual_contact_endpoint_evidence.parquet").groupby("route_id"):
        if len(group) != 4 or pair({(r.source_endpoint, r.expected_label): r.contact_augmented_evidence for r in group.itertuples()}) != saved.loc[route_id, "contact_augmented_pair_evidence"]:
            raise ValueError("Saved contact evidence pair is incomplete or inconsistent")
    for path in [previous_path, previous_folder / "unchanged_route_comparison.parquet", previous_folder / "actual_endpoint_evidence.parquet",
        previous_folder / "actual_ring_source_overlap.parquet", triage_folder / "audit.json", triage_folder / "raw_local_sources.json",
        triage_folder / "nearby_explicit_rings.parquet", trace_path, baseline_path]:
        inputs[str(path.relative_to(ROOT))] = router.file_sha256(path)
    if router.file_sha256(baseline_path) != previous["baseline_audit_sha256"]:
        raise ValueError("Baseline unexpectedly changed")
    categories = {str(year): group.diagnosis.value_counts().to_dict() for year, group in links.groupby("year")}
    output_names = ["unchanged_route_comparison.parquet", "actual_contact_endpoint_evidence.parquet", "raw_contact_findings.json", "team_link_review.csv"]
    audit = {"config": config, "baseline_audit_sha256": previous["baseline_audit_sha256"], "input_sha256": inputs,
        "output_sha256": {name: router.file_sha256(OUT / name) for name in output_names}, "route_comparisons": len(result),
        "endpoint_checks": len(endpoints_result), "ring_contact_checks": len(details), "link_diagnoses_by_year": categories,
        "baseline_unchanged": True, "actual_candidates_modified": 0, "baseline_promotions": 0}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(links, categories)
    render_examples(result, endpoint_cache[2025], ring_layers, details, xy)
    print(json.dumps({"routes": len(result), "endpoints": len(endpoints_result), "ring_contact_checks": len(details), "categories": categories}, ensure_ascii=False), flush=True)


def write_report(links, categories):
    lines = ["# 环岛遍历与真实接入节点到达的独立比较", "",
        "原有正长度环岛源区间检查保留；另查同一静态合格候选首/尾30米是否到达目标编号道路接入对应显式闭环的真实节点。节点ID须一致、在实际截取区间内，且该节点距官方端点及沿路径距相应首尾均≤30米。没有经过环岛way不等于没有到达接入节点；接入证据也不等于遍历环岛。", "",
        "| 年份 | 计数点 | 原候选/静态合格 | 上轮结构双端候选 | 加接入节点后的双端候选 | 分类 |", "| --- | --- | --- | ---: | ---: | --- |"]
    for r in links.itertuples():
        lines.append(f"| {r.year} | {r.count_point_id} | {r.candidate_count}/{r.qualified_candidates} | {r.previous_qualified_pair_count} | {r.contact_augmented_qualified_pair_count} | {r.diagnosis} |")
    lines += ["", f"年度分类：`{json.dumps(categories, ensure_ascii=False)}`。计数为独立结构实验中的同路径端点证据，不是正式通过道路数或预测准确率。", "",
        "两年均新增5条同路径双端实验支持：CP46833、56256、56708、7064及2024 CP16746/2025 CP97314；对应合格候选数为1、3、1、2、4。加上上一轮已有的CP17024、6243、6783，这一固定13条样本中有8条具双端结构实验支持。两轮证据分别保留，不修改旧统计。",
        "CP36803只在source_first实际到达环岛节点13919147；同一侧可以对多个文字描述提供整体结构线索，但另一端没有相应证据，不能把同侧两个描述当作双端通过。CP17732、46211、58197及56694没有新增接入证据，原有单端/街名/边界缺口仍保留。", "",
        "此前6条候选端点窗口没有正长度环岛源区间，仍属有效的遍历检查结果；本轮检查其中是否实际到达同ID接入节点，避免将‘没有遍历’误写为‘没有到达’。附近同坐标不同ID节点不计，区间之外节点不计，跨候选/跨年拼接不计。", "",
        "新增接入证据只用于对应道路编号与显式环岛结构的独立实验。街名仍须精确原始标签，行政边界仍须实际跨界。是否允许将DfT编号描述解释为整个环岛仍未冻结；完整通行、车辆及历史口径未完成。旧实验、原接口和正式候选保持不变，采纳0条。", "",
        "复现：`scripts/50_experiment_actual_ring_contact_nodes.py`，再运行来源重放 `scripts/51_verify_actual_ring_contact_nodes.py`。产物 `data/processed/ring_contact_node_experiment_v1/`；图 `reports/ring_contact_node_evidence_2025.png`；验证 `reports/ring-contact-node-verification.json`。", ""]
    (ROOT / "docs/ring_contact_node_experiment.md").write_text("\n".join(lines), encoding="utf-8")


def render_examples(routes, endpoints, rings, details, xy):
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    cases = [("46833", "source_first"), ("56708", "source_last"), ("7064", "source_first"), ("36803", "source_first")]
    fig, axes = plt.subplots(2, 2, figsize=(14, 12))
    fig.subplots_adjust(left=.07, right=.97, bottom=.12, top=.88, hspace=.3, wspace=.25)
    semantic = load_script("35_audit_endpoint_descriptor_semantics")
    for ax, (cp, side) in zip(axes.flat, cases):
        group = routes.loc[routes.year.eq(2025) & routes.count_point_id.eq(cp)]
        route = group.sort_values(["qualified_candidate", "contact_augmented_pair_evidence", "contact_added_endpoint", "length_error_m", "route_id"], ascending=[False, False, False, True, True]).iloc[0]
        official = endpoints.loc[endpoints.count_point_id.eq(cp) & endpoints.source_endpoint.eq(side)].geometry.iloc[0]
        half = 110.
        extent = box(official.x - half, official.y - half, official.x + half, official.y + half)
        roads.iloc[roads.sindex.query(extent, predicate="intersects")].plot(ax=ax, color="#cbd5e1", linewidth=.8)
        local = rings.loc[rings.intersects(extent)]
        if not local.empty:
            local.plot(ax=ax, color="#f97316", linewidth=3, alpha=.7)
        gpd.GeoSeries([route.geometry], crs=27700).plot(ax=ax, color="#0284c7", linewidth=2)
        gpd.GeoSeries([semantic.path_endpoint_window(route.geometry, side, 30.)], crs=27700).plot(ax=ax, color="#111827", linestyle="--", linewidth=3)
        found = [w for d in details if d["route_id"] == route.route_id and d["source_endpoint"] == side and d["contact_node_evidence_supported"] for w in d["contact_witnesses"]]
        for node_id in {w["osm_node_id"] for w in found}:
            x, y = xy[node_id]
            ax.scatter(x, y, color="#16a34a", marker="*", s=120, zorder=10)
            ax.annotate(f"raw node {node_id}", (x, y), xytext=(8, 12), textcoords="offset points", fontsize=8,
                        bbox={"facecolor": "white", "edgecolor": "none", "alpha": .8})
        gpd.GeoSeries([official.buffer(30.)], crs=27700).boundary.plot(ax=ax, color="#eab308", linewidth=1)
        ax.scatter(official.x, official.y, color="#eab308", marker="s", s=50, zorder=9)
        ax.set_title(f"CP {cp}: actual ring contact nodes {len({w['osm_node_id'] for w in found})}\nSame qualified route pair after contact evidence: {bool(route.qualified_candidate and route.contact_augmented_pair_evidence)}", fontsize=10)
        ax.set_xlim(official.x - half, official.x + half)
        ax.set_ylim(official.y - half, official.y + half)
        ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=3)
    fig.suptitle("Actual entry-node arrival is distinct from positive ring traversal; no formal adoption", fontsize=13)
    fig.legend(handles=[Line2D([0], [0], color=c, linestyle=s, marker=m, label=label) for c, s, m, label in [
        ("#0284c7", "-", "", "Unchanged candidate"), ("#111827", "--", "", "Actual first/last 30m"),
        ("#f97316", "-", "", "Explicit circular component"), ("#16a34a", "", "*", "Exact raw contact node reached"),
        ("#eab308", "", "s", "Official endpoint / 30m circle")]], loc="lower center", bbox_to_anchor=(.5, .015), ncol=3, frameon=False)
    fig.savefig(ROOT / "reports/ring_contact_node_evidence_2025.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
