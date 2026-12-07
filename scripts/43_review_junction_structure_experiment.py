"""重放路口结构原始ID证据，绘制未通过的具体端点并写出规则比较报告。"""

from __future__ import annotations

import json
from itertools import pairwise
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
OUT = ROOT / "data/processed/junction_structure_experiment_v1"


def main():
    import importlib.util

    spec = importlib.util.spec_from_file_location("structure", ROOT / "scripts/42_experiment_junction_structure_evidence.py")
    source = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(source)
    router, builder = source.load_script("24_reconstruct_major_road_routes"), source.load_script("09_build_road_units")
    turns, via = source.load_script("31_audit_experimental_turn_restrictions"), source.load_script("33_audit_via_way_and_endpoint_witnesses")
    semantic = source.load_script("35_audit_endpoint_descriptor_semantics")
    audit = json.loads((OUT / "audit.json").read_text(encoding="utf-8"))
    assert audit["config"] == json.loads((ROOT / "configs/risk/junction_structure_experiment.json").read_text(encoding="utf-8"))
    assert router.file_sha256(ROOT / "data/processed/major_road_routes_v1/audit.json") == audit["baseline_audit_sha256"]
    for path, digest in audit["input_sha256"].items():
        assert router.file_sha256(ROOT / path) == digest
    for name, digest in audit["output_sha256"].items():
        assert router.file_sha256(OUT / name) == digest
    raw = json.loads((OUT / "junction_raw_source.json").read_text(encoding="utf-8"))
    ways = {r["way_id"]: r for r in raw["ways"]}
    xy = {r["node_id"]: (r["x"], r["y"]) for r in raw["nodes"]}
    components = gpd.read_parquet(OUT / "explicit_junction_components.parquet").set_index("component_id")
    for ring in raw["ring_components"]:
        assert source.closed_cycle([ways[key] for key in ring["way_ids"]])
        for reference, contacts in ring["road_contacts"].items():
            for node_id in contacts:
                assert node_id in ring["node_ids"]
                assert any(node_id in w["node_refs"] and reference in source.load_script("18_audit_aadf_road_corridors").road_refs(w["tags"].get("ref")) for w in ways.values())
    for path in raw["motorway_directed_paths"]:
        length = 0.
        for (a, b), way_id in zip(pairwise(path["node_ids"]), path["way_ids"]):
            way = ways[way_id]
            ids = way["node_refs"] if way["tags"]["oneway"] != "-1" else list(reversed(way["node_refs"]))
            assert (a, b) in set(pairwise(ids))
            length += Point(*xy[a]).distance(Point(*xy[b]))
        assert abs(length - path["length_m"]) < .000001
        assert path["contact_node_id"] in raw["motorway_A4_contact_nodes"]
    routes = gpd.read_parquet(OUT / "unchanged_route_comparison.parquet")
    old = gpd.read_parquet(ROOT / "data/processed/targeted_route_search_v1/targeted_route_findings.parquet").set_index("route_id")
    assert routes.route_id.is_unique and routes.crs.to_epsg() == 27700
    for route in routes.itertuples():
        previous = old.loc[route.route_id]
        assert route.geometry.equals_exact(previous.geometry, .000001)
        assert route.source_intervals_signature == previous.source_intervals_signature
        assert route.qualified_candidate == previous.qualified_candidate
        assert route.strict_pair_evidence == previous.pair_evidence_at_30m
        assert not route.endpoint_definition_finalized and not route.baseline_candidate_promoted
    intervals = pd.read_parquet(ROOT / "data/processed/targeted_route_search_v1/source_intervals.parquet")
    original = json.loads((ROOT / "data/processed/targeted_route_search_v1/raw_expanded_route_evidence.json").read_text(encoding="utf-8"))
    original_ways = {w["way_id"]: w for w in original["ways"]}
    from pyproj import Transformer

    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    original_xy = {r["node_id"]: projection.transform(r["longitude"], r["latitude"]) for r in original["node_locations_wgs84"]}
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    physical = builder.physical_roads(roads)
    selected = set(intervals.loc[intervals.route_id.isin(routes.route_id)].physical_edge_id)
    traces = {r.physical_edge_id: turns.physical_trace(r, [int(key) for key in builder.tag_values(r.osmid)], original_ways, original_xy, .1)
              for r in physical.loc[physical.physical_edge_id.isin(selected)].itertuples()}
    assert all(t["resolved"] for t in traces.values())
    raw_traces = {key: t["segments"] for key, t in traces.items()}
    boundary = shapely.union_all(gpd.read_parquet(ROOT / "data/processed/london_lad_dec2024_bfe.parquet").geometry.boundary.array)
    endpoints = {year: gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet") for year in audit["config"]["years"]}
    details = json.loads((OUT / "route_structure_details.json").read_text(encoding="utf-8"))
    route_index = routes.set_index("route_id")
    for detail in details:
        route = route_index.loc[detail["route_id"]]
        parts = intervals.loc[intervals.route_id.eq(detail["route_id"])].sort_values("sequence")
        reached, length = via.reached_node_measures(parts, raw_traces, .00001)
        eps, side = endpoints[route.year], detail["source_endpoint"]
        endpoint = eps.loc[eps.count_point_id.eq(route.count_point_id) & eps.source_endpoint.eq(side)].geometry.iloc[0]
        window = semantic.path_endpoint_window(route.geometry, side, 30.)
        if detail["kind"] == "closed_roundabout_source_overlap":
            ring = next(r for r in raw["ring_components"] if r["component_id"] == detail["component_id"])
            overlap = source.source_window_overlap(parts, raw_traces, set(ring["way_ids"]), side, 30.)
            assert abs(overlap - detail["actual_endpoint_window_source_overlap_m"]) < .000001
            supported = (bool(ring["road_contacts"]["A4"]) and bool(ring["road_contacts"]["A316"]) and overlap > .00001
                         and endpoint.distance(components.loc[ring["component_id"], "geometry"]) <= 30.)
        elif detail["kind"] == "unchanged_actual_boundary_crossing":
            assert abs(window.distance(boundary) - detail["actual_window_to_boundary_m"]) < .000001
            supported = endpoint.distance(boundary) <= 30. and window.intersects(boundary)
        else:
            contacts = {p["contact_node_id"] for p in raw["motorway_directed_paths"]}
            found = source.actual_contact_nodes(contacts, xy, endpoint, reached, length, side, 30.)
            assert found == detail["contact_witnesses"]
            supported = bool(found)
        assert supported == detail["structural_evidence_found"]
    pair_condition = source.load_script("40_audit_unresolved_endpoint_feasibility").pair_necessary_condition
    for route in routes.itertuples():
        strict_flags = json.loads(route.strict_endpoint_flags_json)
        experimental_flags = json.loads(route.experimental_endpoint_flags_json)
        replayed = strict_flags.copy()
        for detail in details:
            if detail["route_id"] == route.route_id:
                key = f"{detail['source_endpoint']}/{detail['expected_label']}"
                replayed[key] |= detail["structural_evidence_found"]
        assert replayed == experimental_flags
        assert pair_condition({tuple(key.split("/")): value for key, value in replayed.items()}) == route.experimental_structure_pair_evidence
        assert route.qualified_with_structure_pair == (route.qualified_candidate and route.experimental_structure_pair_evidence)
    fig, axes = plt.subplots(1, 3, figsize=(17, 6.8))
    fig.subplots_adjust(left=.05, right=.99, bottom=.22, top=.82, wspace=.25)
    cases = [("46121", "source_first", "Ring: actual first 30m uses original circular ways", 120.),
             ("46121", "source_last", "Boundary: actual path ends 8.16m before crossing", 60.),
             ("36120", "source_last", "M4 J2: actual A4 merge node is 163.93m away", 260.)]
    for ax, (cp, side, title, half) in zip(axes, cases):
        eps = endpoints[2025]
        official = eps.loc[eps.count_point_id.eq(cp) & eps.source_endpoint.eq(side)].geometry.iloc[0]
        group = routes.loc[routes.year.eq(2025) & routes.count_point_id.eq(cp) & routes.qualified_candidate]
        route = group.sort_values(["length_error_m", "route_id"]).iloc[0]
        extent = box(official.x - half, official.y - half, official.x + half, official.y + half)
        roads.iloc[roads.sindex.query(extent, predicate="intersects")].plot(ax=ax, color="#cbd5e1", linewidth=1.)
        for row in components.itertuples():
            if row.geometry.intersects(extent):
                gpd.GeoSeries([row.geometry], crs=27700).plot(ax=ax, color="#f97316" if row.kind == "explicit_closed_roundabout" else "#db2777", linewidth=4, alpha=.7)
        clipped_boundary = boundary.intersection(extent)
        if not clipped_boundary.is_empty:
            gpd.GeoSeries([clipped_boundary], crs=27700).plot(ax=ax, color="#9333ea", linewidth=2, linestyle="--")
        gpd.GeoSeries([route.geometry], crs=27700).plot(ax=ax, color="#0284c7", linewidth=2)
        gpd.GeoSeries([official.buffer(30.)], crs=27700).boundary.plot(ax=ax, color="#eab308", linewidth=1.)
        ax.scatter(official.x, official.y, color="#eab308", marker="s", s=50, zorder=8)
        actual = Point(next(iter(route.geometry.geoms)).coords[0]) if side == "source_first" else Point(list(route.geometry.geoms)[-1].coords[-1])
        ax.scatter(actual.x, actual.y, color="#0284c7", marker="o", s=25, zorder=9)
        if cp == "36120":
            for node_id in raw["motorway_A4_contact_nodes"]:
                ax.scatter(*xy[node_id], color="#111827", marker="*", s=100, zorder=10)
        ax.set_title(f"CP {cp}\n{title}", fontsize=9)
        ax.set_xlim(official.x - half, official.x + half)
        ax.set_ylim(official.y - half, official.y + half)
        ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=3)
    fig.suptitle("Same candidate routes, separate endpoint evidence: neither link has a qualified pair", fontsize=13)
    fig.legend(handles=[Line2D([0], [0], color=c, label=t, linestyle=s) for c, t, s in [
        ("#0284c7", "Unchanged candidate / actual end", "-"), ("#f97316", "Closed circular component", "-"),
        ("#db2777", "Labelled exit branch only", "-"), ("#9333ea", "ONS district boundary", "--")]] + [
        Line2D([0], [0], color="#eab308", marker="s", label="Official endpoint / 30m circle"),
        Line2D([0], [0], color="#111827", marker="*", linestyle="", label="Raw A4 merge node")], loc="lower center", bbox_to_anchor=(.5, .015), ncol=3, frameon=False)
    report_dir = ROOT / "reports"
    fig.savefig(report_dir / "junction_structure_experiment_2025.png", dpi=160)
    plt.close(fig)
    proof = {"unchanged_routes_verified": len(routes), "structure_checks_replayed": len(details), "raw_physical_traces_verified": len(traces),
             "baseline_unchanged": True, "baseline_promotions": 0, "endpoint_definition_finalized": False}
    (report_dir / "junction-structure-verification.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    comparison = pd.read_csv(OUT / "link_comparison.csv", dtype={"count_point_id": str})
    lines = ["# 大型路口结构的独立端点实验", "", "候选路径、30米距离及原始几何/方向/静态检查均保持不变。本实验只增加有明确原始结构的证据比较，不采用缓冲区相交、凸包或平面交点来创造连接。", "",
             "| 年份 | 计数点 | 原候选/合格数 | 原单节点双端证据 | 结构实验双端证据 |", "| --- | --- | --- | --- | --- |"]
    for row in comparison.itertuples():
        lines.append(f"| {row.year} | {row.count_point_id} | {row.unchanged_candidates}/{row.qualified_candidates} | {row.strict_qualified_pair} | {row.experimental_qualified_pair} |")
    ring = raw["ring_components"][0]
    lines += ["", f"CP46121首端：{len(ring['way_ids'])}个原始circular way、{len(ring['node_ids'])}个真实节点组成闭环，A4/A316均有真实接入节点。官方端点距环岛23.30米，候选首30米有30米实际原始环岛来源区间；这一端在独立结构实验中有证据。",
              "CP46121尾端：官方端点距行政边界9.86米，实际候选首尾截取后的尾端及尾30米窗口距边界最近8.16米，未实际相交。环岛一端有证据不能与另一条路径的边界证据拼接；按现有实际跨界条件，整条链路仍不通过。",
              f"M4 J2：原始标记节点12194074沿{len(raw['motorway_branch_way_ids'])}个M4 motorway_link way，经连续单向节点链到A4实际汇入节点12191187，长{raw['motorway_directed_paths'][0]['length_m']:.2f}米。该汇入节点距官方尾端163.93米，未满足端点附近实际接入条件。提取的是一个标记出口支路，未宣称整个互通立交边界已确定，未验证支路全部禁转或车辆口径。", "",
              "当前方案：保留单节点/实际跨界正式条件，将显式环岛结构列为独立辅助证据。全局放宽距离、自动延长候选或把高速主线投影当接入均未实施；两条链路均未增加最终合格结果，当前没有证据支持直接改正式规则。后续先诊断8.16米跨界缺口在同一原始源边上的位置，再整理需要团队决定的可选规则。", "",
              "复现：运行 `scripts/42_experiment_junction_structure_evidence.py`，再运行 `scripts/43_review_junction_structure_experiment.py`。", "",
              "产物 `data/processed/junction_structure_experiment_v1/`；图 `reports/junction_structure_experiment_2025.png`；验证 `reports/junction-structure-verification.json`。正式基线哈希不变、采纳0条，未赋交通量。", ""]
    (ROOT / "docs/junction_structure_experiment.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(proof), flush=True)


if __name__ == "__main__":
    main()
