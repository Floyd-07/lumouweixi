"""重放剩余五条的精确来源、位置距离及同源边延续假设，生成可复核报告。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import matplotlib
import pandas as pd
import shapely
from shapely.geometry import LineString, Point, box
from shapely.ops import substring

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/remaining_endpoint_gap_audit_v1"


def main():
    spec = importlib.util.spec_from_file_location("gaps", ROOT / "scripts/52_audit_remaining_endpoint_gaps.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    router = module.load_script("24_reconstruct_major_road_routes")
    builder = module.load_script("09_build_road_units")
    semantic = module.load_script("35_audit_endpoint_descriptor_semantics")
    refs = module.load_script("18_audit_aadf_road_corridors").road_refs
    boundary_module = module.load_script("44_audit_boundary_endpoint_gaps")
    audit = json.loads((OUT / "audit.json").read_text(encoding="utf-8"))
    assert audit["config"] == json.loads((ROOT / "configs/risk/remaining_endpoint_gap_audit.json").read_text(encoding="utf-8"))
    for path, digest in audit["input_sha256"].items():
        assert router.file_sha256(ROOT / path.replace("\\", "/")) == digest
    for name, digest in audit["output_sha256"].items():
        assert router.file_sha256(OUT / name) == digest
    assert router.file_sha256(ROOT / "data/processed/major_road_routes_v1/audit.json") == audit["baseline_audit_sha256"]
    raw = json.loads((OUT / "global_exact_original_sources.json").read_text(encoding="utf-8"))
    nodes = {n["node_id"]: n for n in raw["nodes"]}
    geometries = gpd.read_parquet(OUT / "global_exact_way_geometries.parquet").set_index("way_id")
    distances = pd.read_csv(OUT / "global_exact_source_distances.csv", dtype={"count_point_id": str})
    contexts = pd.read_csv(OUT / "local_endpoint_context.csv", dtype={"count_point_id": str})
    hypotheses = json.loads((OUT / "same_edge_continuation_hypotheses.json").read_text(encoding="utf-8"))
    assert hypotheses == audit["hypotheses"]
    manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    assert raw["ways_scanned"] == manifest["pbf_contents"]["ways"] and raw["pbf_sha256"] == audit["pbf_sha256"]
    for way in raw["selected_ways"]:
        ref_match, name_match = module.matches_exact_way(way["tags"], audit["config"]["exact_global_road_reference"],
            audit["config"]["exact_global_street_name"], audit["config"]["name_fields"], refs, semantic.normalize_name)
        assert ref_match == way["exact_reference_match"] and name_match == way["exact_name_match"]
        geometry = LineString([(nodes[key]["x"], nodes[key]["y"]) for key in way["node_refs"]])
        assert geometry.equals_exact(geometries.loc[way["way_id"], "geometry"], .000001)
    contact_results = {}
    for kind, field, target in [("Maylands_Way_A12", "exact_name_match", "A12"), ("B353_A316", "exact_reference_match", "A316")]:
        exact_ids = {node for way in raw["selected_ways"] if way[field] for node in way["node_refs"]}
        target_ids = {node for way in raw["all_incident_highway_ways"] if target in refs(way["tags"].get("ref")) for node in way["node_refs"]}
        contact_results[kind] = sorted(exact_ids & target_ids)
    assert contact_results == raw["same_node_target_contacts"] == audit["same_node_target_contacts"]
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    directed = builder.directed_road_sources(roads)
    physical = directed.drop_duplicates("physical_edge_id").set_index("physical_edge_id")
    directions = module.load_script("26_diagnose_major_road_routes").direction_evidence(directed, physical.reset_index())
    districts = gpd.read_parquet(ROOT / "data/processed/london_lad_dec2024_bfe.parquet")
    code = next(c for c in districts.columns if c.lower().startswith("lad") and c.lower().endswith("cd"))
    boundary = shapely.union_all(districts.geometry.boundary.array)

    def signature(point):
        return sorted(districts.loc[districts.geometry.contains(point), code].astype(str))

    trace_frame = pd.read_parquet(ROOT / "data/processed/experimental_turn_audit_v1/physical_raw_trace_audit.parquet")
    traces = {r.physical_edge_id: json.loads(r.segments_json) for r in trace_frame.itertuples()}
    routes = gpd.read_parquet(ROOT / "data/processed/ring_contact_node_experiment_v1/unchanged_route_comparison.parquet").set_index("route_id")
    endpoint_cache = {year: gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet") for year in audit["config"]["years"]}
    interval_cache = {year: pd.read_parquet(ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet") for year in audit["config"]["years"]}
    for row in distances.itertuples():
        endpoints = endpoint_cache[row.year]
        official = endpoints.loc[endpoints.count_point_id.eq(row.count_point_id) & endpoints.source_endpoint.eq(row.source_endpoint)].geometry.iloc[0]
        assert abs(official.distance(geometries.loc[row.way_id, "geometry"]) - row.official_to_original_way_m) < .000001
    for row in contexts.itertuples():
        route = routes.loc[row.route_id]
        endpoints = endpoint_cache[row.year]
        official = endpoints.loc[endpoints.count_point_id.eq(row.count_point_id) & endpoints.source_endpoint.eq(row.source_endpoint)].geometry.iloc[0]
        actual = Point(next(iter(route.geometry.geoms)).coords[0]) if row.source_endpoint == "source_first" else Point(list(route.geometry.geoms)[-1].coords[-1])
        if row.kind == "administrative_boundary":
            feature = boundary
            window = semantic.path_endpoint_window(route.geometry, row.source_endpoint, 30.)
            assert window.intersects(boundary) == row.actual_crossing
            assert abs(window.distance(boundary) - row.actual_window_to_feature_m) < .000001
        else:
            feature = physical.loc[row.physical_edge_id, "geometry"]
            all_a205 = physical.loc[physical.ref.map(lambda v: "A205" in refs(v))]
            assert abs(all_a205.geometry.distance(official).min() - row.official_to_feature_m) < .000001
        assert abs(official.distance(feature) - row.official_to_feature_m) < .000001
        assert abs(actual.distance(feature) - row.actual_to_feature_m) < .000001
    triage_raw = json.loads((ROOT / "data/processed/missing_descriptor_triage_v1/raw_local_sources.json").read_text(encoding="utf-8"))
    original_witnesses = {(r["year"], r["count_point_id"], r["source_endpoint"], r["expected_label"]): r["witnesses"] for r in triage_raw["endpoint_witnesses"]}
    for hypothesis in hypotheses:
        route = routes.loc[hypothesis["route_id"]]
        assert route.qualified_candidate
        parts = interval_cache[hypothesis["year"]]
        parts = parts.loc[parts.route_id.eq(hypothesis["route_id"])].sort_values("sequence")
        side = hypothesis["source_endpoint"]
        part = parts.iloc[0 if side == "source_first" else -1]
        edge = physical.loc[part.physical_edge_id, "geometry"]
        assert part.physical_edge_id == hypothesis["physical_edge_id"]
        origin = part.from_m if side == "source_first" else part.to_m
        assert abs(origin - hypothesis["original_terminal_measure_m"]) < .000001
        target_measure = hypothesis["hypothetical_terminal_measure_m"]
        assert 0 <= target_measure <= edge.length + .000001
        extension = substring(edge, origin, target_measure)
        assert abs(extension.length - hypothesis["along_source_gap_m"]) < .000001
        assert abs(route.length_m + extension.length - hypothesis["hypothetical_length_m"]) < .000001
        endpoints = endpoint_cache[hypothesis["year"]]
        official = endpoints.loc[endpoints.count_point_id.eq(hypothesis["count_point_id"]) & endpoints.source_endpoint.eq(side)].geometry.iloc[0]
        assert abs(official.distance(edge.interpolate(target_measure)) - hypothesis["official_endpoint_to_target_m"]) < .000001
        assert directions[part.physical_edge_id]["forward" if part.to_m > part.from_m else "reverse"] == hypothesis["source_order_direction_supported"]
        if hypothesis["kind"] == "same_source_edge_to_exact_cross_reference_node":
            witnesses = original_witnesses[(hypothesis["year"], hypothesis["count_point_id"], side, "named_end")]
            ids = {w["osm_node_id"] for w in witnesses if w["official_endpoint_distance_m"] <= 30.}
            candidates = module.outside_node_measures(traces[part.physical_edge_id], ids, part.from_m, part.to_m, side)
            assert candidates[0]["node_id"] == hypothesis["node_id"]
            assert abs(candidates[0]["measure_m"] - target_measure) < .000001
        else:
            found = boundary_module.same_edge_continuation(edge, part.from_m, part.to_m, side, boundary, signature)["crossings"][0]
            assert abs(found["measure_m"] - target_measure) < .000001
            assert found["before_district_ids"] == hypothesis["before_district_ids"] and found["after_district_ids"] == hypothesis["after_district_ids"]
        assert not hypothesis["actual_candidate_modified"] and not hypothesis["hypothetical_pair_validated"] and not hypothesis["baseline_candidate_promoted"]
    plot(layers=gpd.read_parquet(OUT / "continuation_geometry_comparison_2025.parquet"), boundary=boundary,
         geometries=geometries, endpoint_cache=endpoint_cache, hypotheses=hypotheses)
    summaries = write_report(distances, contexts, hypotheses, audit, contact_results)
    proof = {"exact_original_way_geometries_verified": len(geometries), "global_way_distance_records_verified": len(distances),
             "local_context_records_verified": len(contexts), "same_source_hypotheses_verified": len(hypotheses),
             "source_ways_scanned": raw["ways_scanned"], "baseline_unchanged": True, "actual_candidates_modified": 0,
             "baseline_promotions": 0, "summary": summaries}
    (ROOT / "reports/remaining-endpoint-gap-verification.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(proof, ensure_ascii=False), flush=True)


def plot(layers, boundary, geometries, endpoint_cache, hypotheses):
    fig, axes = plt.subplots(2, 2, figsize=(14, 12))
    fig.subplots_adjust(left=.07, right=.97, bottom=.12, top=.88, hspace=.33, wspace=.23)
    for ax, cp in zip(axes.flat[:2], ["17732", "58197"]):
        group = layers.loc[layers.count_point_id.eq(cp)]
        actual = group.loc[group.kind.eq("actual_endpoint")].geometry.iloc[0]
        official = group.loc[group.kind.eq("official_endpoint")].geometry.iloc[0]
        half = 18. if cp == "17732" else 12.
        extent = box(actual.x - half, actual.y - half, actual.x + half, actual.y + half)
        clipped = boundary.intersection(extent)
        if not clipped.is_empty:
            gpd.GeoSeries([clipped], crs=27700).plot(ax=ax, color="#9333ea", linestyle="--", linewidth=2)
        for kind, color, width in [("complete_terminal_source_edge", "#cbd5e1", 5), ("unchanged_candidate", "#0284c7", 2.5), ("same_edge_continuation_hypothesis", "#f97316", 4)]:
            group.loc[group.kind.eq(kind)].plot(ax=ax, color=color, linewidth=width)
        ax.scatter(actual.x, actual.y, color="#0284c7", s=60, zorder=9)
        ax.scatter(official.x, official.y, color="#eab308", marker="s", s=60, zorder=8)
        row = next(r for r in hypotheses if r["year"] == 2025 and r["count_point_id"] == cp)
        edge = group.loc[group.kind.eq("complete_terminal_source_edge")].geometry.iloc[0]
        target = edge.interpolate(row["hypothetical_terminal_measure_m"])
        ax.scatter(target.x, target.y, color="#111827", marker="*", s=110, zorder=10)
        ax.set_title(f"CP {cp}: {row['along_source_gap_m']:.3f}m same-edge continuation hypothesis\nOriginal candidate remains unchanged", fontsize=10)
        ax.set_xlim(actual.x - half, actual.x + half)
        ax.set_ylim(actual.y - half, actual.y + half)
    for ax, cp, field, title in zip(axes.flat[2:], ["46211", "56694"], ["exact_name_match", "exact_reference_match"], ["Exact Maylands Way exists away from the stated endpoint", "Exact B353 geometry is far from the stated endpoint"]):
        endpoints = endpoint_cache[2025]
        side = "source_last" if cp == "46211" else "source_first"
        official = endpoints.loc[endpoints.count_point_id.eq(cp) & endpoints.source_endpoint.eq(side)].geometry.iloc[0]
        selected = geometries.loc[geometries[field]]
        nearest = selected.geometry.distance(official).idxmin()
        shape = selected.loc[nearest, "geometry"]
        near_point = shapely.ops.nearest_points(official, shape)[1]
        connector = LineString([official, near_point])
        bounds = connector.bounds
        half = max(100., .65 * max(bounds[2] - bounds[0], bounds[3] - bounds[1]))
        cx, cy = (bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2
        selected.plot(ax=ax, color="#16a34a", linewidth=3)
        gpd.GeoSeries([connector], crs=27700).plot(ax=ax, color="#6b7280", linestyle=":", linewidth=1.5)
        ax.scatter(official.x, official.y, color="#eab308", marker="s", s=60, zorder=8)
        midpoint = connector.interpolate(.5, normalized=True)
        ax.annotate(f"{official.distance(shape):.1f}m straight-line geometry distance", (midpoint.x, midpoint.y), xytext=(0, 12), textcoords="offset points", fontsize=8, ha="center",
                    bbox={"facecolor": "white", "edgecolor": "none", "alpha": .8})
        ax.set_title(f"CP {cp}: {title}\nLine is a distance comparison, not a road connection", fontsize=10)
        ax.set_xlim(cx - half, cx + half)
        ax.set_ylim(cy - half, cy + half)
    for ax in axes.flat:
        ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=3)
    fig.suptitle("Remaining endpoint gaps: small clipping hypotheses and distant exact-source evidence", fontsize=13)
    fig.legend(handles=[Line2D([0], [0], color=c, linestyle=s, marker=m, label=label) for c, s, m, label in [
        ("#0284c7", "-", "", "Unchanged candidate"), ("#f97316", "-", "", "Same-source continuation hypothesis"),
        ("#eab308", "", "s", "Official endpoint"), ("#111827", "", "*", "Exact source node / boundary target"),
        ("#16a34a", "-", "", "Exact original-name/reference ways"), ("#9333ea", "--", "", "ONS district boundary")]],
        loc="lower center", bbox_to_anchor=(.5, .015), ncol=3, frameon=False)
    fig.savefig(ROOT / "reports/remaining_endpoint_gaps_2025.png", dpi=150)
    plt.close(fig)


def write_report(distances, contexts, hypotheses, audit, contacts):
    nearest = distances.groupby(["year", "count_point_id", "feature"]).official_to_original_way_m.min()
    rows = [{"count_point_id": "17732", "finding": "同源边到A232真实节点", "distance_m": next(r["along_source_gap_m"] for r in hypotheses if r["count_point_id"] == "17732"), "meaning": "沿路延续假设，未改候选"},
            {"count_point_id": "58197", "finding": "同源边到行政区变更交点", "distance_m": next(r["along_source_gap_m"] for r in hypotheses if r["count_point_id"] == "58197"), "meaning": "向起点外侧延续假设，未改候选"},
            {"count_point_id": "46211", "finding": "官方尾端到最近精确Maylands Way原始几何", "distance_m": float(nearest.loc[(2025, "46211", "Maylands Way")]), "meaning": "全原件名称存在，但远处不能充当当前端点证据"},
            {"count_point_id": "56694", "finding": "官方首端到最近精确B353原始几何", "distance_m": float(nearest.loc[(2025, "56694", "B353")]), "meaning": "当前ref位置不支持局部端点，不推断历史重编号"},
            {"count_point_id": "36803", "finding": "官方尾端到最近同ref=A205物理几何", "distance_m": float(contexts.loc[contexts.count_point_id.eq("36803"), "official_to_feature_m"].min()), "meaning": "仅几何位置比较，未证明路口连接或描述错误"}]
    pd.DataFrame(rows).to_csv(OUT / "team_five_link_review.csv", index=False, encoding="utf-8-sig")
    lines = ["# 剩余五条端点缺口的来源与位置复核", "",
        f"完整扫描固定2025-01-01 PBF中{audit['global_ways_scanned']:,}个原始way，保留精确B353编号的{audit['global_exact_reference_way_count']}个highway way、精确Maylands Way名称的{audit['global_exact_name_way_count']}个highway way，以及全部原始节点坐标和这些节点关联highway ways。名称只按既有规范化精确相等，不扩写、不猜测改名。", "",
        "| 2025计数点 | 来源结论 | 距离(m) | 含义 |", "| --- | --- | ---: | --- |"]
    for row in rows:
        lines.append(f"| {row['count_point_id']} | {row['finding']} | {row['distance_m']:.3f} | {row['meaning']} |")
    lines += ["", "CP17732原候选结束于源边里程140.974106米，A232共用节点14849404位于143.093528米，差2.119422米；节点距官方尾端7.20米。CP58197原候选起于源边78.788281米，边界交点77.789146米，向路径起点外侧延续0.999135米；交点前后行政区成员变化，距官方首端6.07米。两年结论一致，假设延续后长度仍在原容差且源边方向支持。未新增道路边，也未完成移动端点后的整条合法性重验，实际候选保持原样。", "",
        f"Maylands Way与A12真实共用节点为{contacts['Maylands_Way_A12']}。这纠正的是范围解读：此前只是在端点250米内没有精确同节点街名，并非整张地图没有这条街。本次精确名称道路最近仍约914米，不能据此将官方尾端移至远处街道。B353在固定原件内没有与A316共用节点，结论限当前精确ref标记和节点ID，不能据此否定真实路口或历史道路编号。", "",
        "CP36803首端的环岛能提供多个编号的整体结构线索，但尾端最近A205编号几何仍约561米；仅报告该几何距离，不把它当路口证据。没有使用其他道路编号替换A205，也没有通过放宽阈值自动认定通过。", "",
        "下一步可选工作：把两条小截取缺口纳入独立端点移动实验，重新核对全路径证据及来源分配；其余三条保留来源/描述位置差异，形成交通工程复核问题。改变正式端点口径或跨年解释前需明确影响，本轮正式规则及旧接口未变。", "",
        "复现：运行 `scripts/52_audit_remaining_endpoint_gaps.py`，再运行 `scripts/53_review_remaining_endpoint_gaps.py`。产物 `data/processed/remaining_endpoint_gap_audit_v1/`；团队表 `team_five_link_review.csv`；图 `reports/remaining_endpoint_gaps_2025.png`；验证 `reports/remaining-endpoint-gap-verification.json`。基线未变、候选修改0、采纳0。", ""]
    (ROOT / "docs/remaining_endpoint_gap_audit.md").write_text("\n".join(lines), encoding="utf-8")
    return rows


if __name__ == "__main__":
    main()
