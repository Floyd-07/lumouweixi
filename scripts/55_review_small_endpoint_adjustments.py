"""来源读回重放两条独立端点调整，比较几何、禁转、端点和单元来源长度。"""

from __future__ import annotations

import importlib.util
import json
from itertools import pairwise
from pathlib import Path

import geopandas as gpd
import matplotlib
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import MultiLineString, Point, box
from shapely.ops import substring

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/endpoint_adjustment_experiment_v1"


def main():
    spec = importlib.util.spec_from_file_location("adjustments", ROOT / "scripts/54_experiment_small_endpoint_adjustments.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    router, builder = module.load_script("24_reconstruct_major_road_routes"), module.load_script("09_build_road_units")
    turns, via = module.load_script("31_audit_experimental_turn_restrictions"), module.load_script("33_audit_via_way_and_endpoint_witnesses")
    semantic, offsets = module.load_script("35_audit_endpoint_descriptor_semantics"), module.load_script("37_diagnose_endpoint_offsets")
    structure, contacts = module.load_script("42_experiment_junction_structure_evidence"), module.load_script("50_experiment_actual_ring_contact_nodes")
    pair = module.load_script("48_experiment_ring_path_endpoint_evidence").pair_flags
    audit = json.loads((OUT / "audit.json").read_text(encoding="utf-8"))
    config = json.loads((ROOT / "configs/risk/endpoint_adjustment_experiment.json").read_text(encoding="utf-8"))
    assert config == audit["config"]
    for path, digest in audit["input_sha256"].items():
        assert router.file_sha256(ROOT / path.replace("\\", "/")) == digest
    for name, digest in audit["output_sha256"].items():
        assert router.file_sha256(OUT / name) == digest
    routes = gpd.read_parquet(OUT / "adjusted_experimental_routes.parquet")
    intervals = pd.read_parquet(OUT / "adjusted_experimental_intervals.parquet")
    endpoints_result = pd.read_parquet(OUT / "adjusted_endpoint_evidence.parquet")
    allocations = pd.read_csv(OUT / "additional_unit_source_lengths.csv", dtype={"count_point_id": str})
    details = {r["experiment_route_id"]: r for r in json.loads((OUT / "full_route_static_findings.json").read_text(encoding="utf-8"))}
    traces = json.loads((OUT / "validated_physical_traces.json").read_text(encoding="utf-8"))
    original_routes = gpd.read_parquet(ROOT / "data/processed/ring_contact_node_experiment_v1/unchanged_route_comparison.parquet").set_index("route_id")
    raw = json.loads((ROOT / "data/processed/experimental_turn_audit_v1/original_experimental_way_restrictions.json").read_text(encoding="utf-8"))
    supplement = json.loads((ROOT / "data/processed/via_way_endpoint_audit_v1/via_way_member_evidence.json").read_text(encoding="utf-8"))
    ways = {w["way_id"]: w for w in raw["ways"] + supplement["additional_ways"]}
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    xy = {r["node_id"]: projection.transform(r["longitude"], r["latitude"]) for r in raw["node_locations_wgs84"]}
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    directed = builder.directed_road_sources(roads)
    physical = directed.drop_duplicates("physical_edge_id").set_index("physical_edge_id")
    direction_module = module.load_script("26_diagnose_major_road_routes")
    direction_flags = direction_module.direction_evidence(directed, physical.reset_index())
    for row in physical.loc[list(traces)].reset_index().itertuples(index=False):
        assert turns.physical_trace(row, [int(v) for v in builder.tag_values(row.osmid)], ways, xy, .1) == traces[row.physical_edge_id]
    raw_traces = {key: value["segments"] for key, value in traces.items()}
    boundary = shapely.union_all(gpd.read_parquet(ROOT / "data/processed/london_lad_dec2024_bfe.parquet").geometry.boundary.array)
    triage_folder = ROOT / "data/processed/missing_descriptor_triage_v1"
    triage = json.loads((triage_folder / "raw_local_sources.json").read_text(encoding="utf-8"))
    rings = {r["component_id"]: r for r in triage["rings"]}
    ring_layers = gpd.read_parquet(triage_folder / "nearby_explicit_rings.parquet").set_index("component_id")
    node_xy = {r["node_id"]: (r["x"], r["y"]) for r in triage["nodes"]}
    witnesses = {(r["year"], r["count_point_id"], r["source_endpoint"], r["expected_label"]): r["witnesses"] for r in triage["endpoint_witnesses"]}
    clues = {}
    for clue in triage["ring_reference_clues"]:
        clues.setdefault((clue["year"], clue["count_point_id"], clue["source_endpoint"], clue["expected_label"]), []).append(clue)
    endpoint_cache, interval_cache = {}, {}
    for year in config["years"]:
        endpoint_cache[year] = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
        interval_cache[year] = pd.read_parquet(ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet")
    assert routes.experiment_route_id.is_unique and routes.crs.to_epsg() == 27700
    assert len(routes) == 4 and len(endpoints_result) == 16
    assert not endpoints_result.duplicated(["experiment_route_id", "source_endpoint", "expected_label"]).any()
    for route in routes.itertuples():
        detail = details[route.experiment_route_id]
        old = original_routes.loc[route.original_route_id]
        parts = intervals.loc[intervals.experiment_route_id.eq(route.experiment_route_id)].sort_values("sequence")
        original_frame = interval_cache[route.year]
        original_parts = original_frame.loc[original_frame.route_id.eq(route.original_route_id)].sort_values("sequence")
        assert parts.physical_edge_id.tolist() == original_parts.physical_edge_id.tolist()
        old_measures = original_parts[["from_m", "to_m"]].reset_index(drop=True)
        new_measures = parts[["from_m", "to_m"]].reset_index(drop=True)
        differences = (old_measures - new_measures).abs().gt(.000001)
        assert differences.sum().sum() == 1
        side = detail["hypothesis"]["source_endpoint"]
        assert differences.loc[0 if side == "source_first" else len(parts) - 1, "from_m" if side == "source_first" else "to_m"]
        pieces = [substring(physical.loc[r.physical_edge_id, "geometry"], r.from_m, r.to_m) for r in parts.itertuples()]
        assert MultiLineString(pieces).equals_exact(route.geometry, .000001)
        assert all(Point(a.coords[-1]).distance(Point(b.coords[0])) < .1 for a, b in pairwise(pieces))
        assert abs(route.geometry.length - route.adjusted_length_m) < .001
        assert abs(route.adjusted_length_m - old.length_m - route.added_length_m) < .001
        assert 0 < route.added_length_m <= config["maximum_adjustment_m"]
        original_segments, old_reasons = turns.trace_intervals(original_parts, traces, .00001)
        segments, reasons = turns.trace_intervals(parts, traces, .00001)
        assert original_segments == detail["original_raw_segments"] and segments == detail["adjusted_raw_segments"]
        assert reasons == detail["adjusted_raw_trace_reasons"] == [] and old_reasons == []
        assert (segments == original_segments) == route.raw_turn_sequence_unchanged
        forward = via.check_order(segments, raw["restrictions"], ways, reasons, turns.evaluate_relation)
        reverse = via.check_order([{"a": s["b"], "b": s["a"], "way_id": s["way_id"]} for s in reversed(segments)], raw["restrictions"], ways, reasons, turns.evaluate_relation)
        assert forward == detail["forward"] and reverse == detail["reverse"]
        direction = direction_module.inspect_route_direction(parts, direction_flags)
        assert all(getattr(route, key) == value for key, value in direction.items())
        assert direction["all_edges_support_source_order"] and forward["status"] == "no_conflict_in_supported_static_checks"
        reached, length = via.reached_node_measures(parts, raw_traces, .00001)
        endpoint_frame = endpoint_cache[route.year]
        eps = endpoint_frame.loc[endpoint_frame.count_point_id.eq(route.count_point_id)].set_index("source_endpoint")
        assert abs(eps.loc["source_first"].geometry.distance(Point(pieces[0].coords[0])) - route.first_endpoint_distance_m) < .000001
        assert abs(eps.loc["source_last"].geometry.distance(Point(pieces[-1].coords[-1])) - route.last_endpoint_distance_m) < .000001
        points = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{route.year}.parquet").set_index("count_point_id")
        assert abs(route.geometry.distance(points.loc[route.count_point_id].geometry) - route.count_point_distance_m) < .000001
        assert max(route.first_endpoint_distance_m, route.last_endpoint_distance_m, route.count_point_distance_m) <= 30.
        assert abs(route.adjusted_length_m - route.reported_length_m) <= max(50., .2 * route.reported_length_m)
        flags, structural_flags = {}, {}
        for endpoint in endpoints_result.loc[endpoints_result.experiment_route_id.eq(route.experiment_route_id)].itertuples():
            key = route.year, route.count_point_id, endpoint.source_endpoint, endpoint.expected_label
            official = eps.loc[endpoint.source_endpoint].geometry
            window = semantic.path_endpoint_window(route.geometry, endpoint.source_endpoint, 30.)
            found = offsets.node_evidence_within(witnesses[key], reached, length, endpoint.source_endpoint, 30.)
            assert found == json.loads(endpoint.raw_node_witnesses_json)
            if endpoint.descriptor_kind == "local_authority_boundary":
                saved_check = json.loads(endpoint.boundary_check_json)
                assert abs(saved_check["window_to_boundary_m"] - window.distance(boundary)) < .000001
                assert saved_check["exact_intersects"] == window.intersects(boundary)
                exact = official.distance(boundary) <= 30. and (window.intersects(boundary) or window.distance(boundary) <= config["numerical_geometry_tolerance_m"])
                assert exact == saved_check["evidence"]
            else:
                exact = bool(found)
            ring_ids, contact_records = [], []
            for clue in clues.get(key, []):
                ring = rings[clue["component_id"]]
                distance = official.distance(ring_layers.loc[clue["component_id"], "geometry"])
                overlap = structure.source_window_overlap(parts, raw_traces, set(ring["way_ids"]), endpoint.source_endpoint, 30.)
                ids = {n for ref in clue["target_references"] for n in ring["road_contacts"].get(ref, [])}
                contact = contacts.contact_witnesses(ids, node_xy, official, reached, length, endpoint.source_endpoint)
                if ring["closed_raw_cycle"] and distance <= 30. and (overlap > .00001 or contact):
                    ring_ids.append(clue["component_id"])
                    contact_records.extend(contact)
            assert ring_ids == json.loads(endpoint.ring_component_ids_json)
            saved_contacts = json.loads(endpoint.raw_contact_witnesses_json)
            assert len(contact_records) == len(saved_contacts), (contact_records, saved_contacts)
            for actual_contact, saved_contact in zip(contact_records, saved_contacts):
                assert actual_contact["osm_node_id"] == saved_contact["osm_node_id"]
                assert abs(actual_contact["official_endpoint_to_node_m"] - saved_contact["official_endpoint_to_node_m"]) < .000001
                assert abs(actual_contact["along_path_from_endpoint_m"] - saved_contact["along_path_from_endpoint_m"]) < .000001
            flags[(endpoint.source_endpoint, endpoint.expected_label)] = bool(exact)
            structural_flags[(endpoint.source_endpoint, endpoint.expected_label)] = bool(exact or ring_ids)
            assert exact == endpoint.strict_evidence and bool(exact or ring_ids) == endpoint.structure_experiment_evidence
        assert pair(flags) == route.strict_pair_evidence and pair(structural_flags) == route.structure_experiment_pair_evidence
        assert route.qualified_structure_pair and not route.formal_candidate_modified and not route.baseline_candidate_promoted
        local_allocations = allocations.loc[allocations.experiment_route_id.eq(route.experiment_route_id)]
        changed_edge = detail["extension"]["physical_edge_id"]
        edge = physical.loc[changed_edge, "geometry"]
        terminal_old = original_parts.loc[original_parts.physical_edge_id.eq(changed_edge)].iloc[0]
        terminal_new = parts.loc[parts.physical_edge_id.eq(changed_edge)].iloc[0]
        units = gpd.read_parquet(ROOT / "data/processed/road_units_v1/road_units.parquet").set_index("unit_id")
        for allocation in local_allocations.itertuples():
            lo, hi = allocation.source_from_m, allocation.source_to_m
            unit = units.loc[allocation.unit_id]
            assert substring(edge, lo, hi).hausdorff_distance(unit.geometry) < .001
            assert abs(hi - lo - unit.length_m) < .001
            original_length = max(0., min(max(terminal_old.from_m, terminal_old.to_m), hi) - max(min(terminal_old.from_m, terminal_old.to_m), lo))
            adjusted_length = max(0., min(max(terminal_new.from_m, terminal_new.to_m), hi) - max(min(terminal_new.from_m, terminal_new.to_m), lo))
            assert abs(original_length - allocation.original_candidate_source_length_m) < .001
            assert abs(adjusted_length - allocation.adjusted_candidate_source_length_m) < .001
            assert abs(adjusted_length - original_length - allocation.additional_source_length_m) < .001
            assert not allocation.traffic_volume_assigned
        assert abs(local_allocations.additional_source_length_m.sum() - route.added_length_m) < .001
    render(routes, original_routes, intervals, physical, endpoint_cache, boundary)
    report(routes, allocations, endpoints_result)
    proof = {"adjusted_experimental_candidates_verified": len(routes), "source_interval_rows_verified": len(intervals),
             "raw_physical_traces_reconstructed": len(traces), "full_static_turn_orders_replayed": len(routes) * 2,
             "endpoint_evidence_checks_replayed": len(endpoints_result), "unit_source_allocation_rows_verified": len(allocations),
             "formal_candidates_modified": 0, "baseline_unchanged": True, "baseline_promotions": 0}
    (ROOT / "reports/endpoint-adjustment-verification.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(json.dumps(proof), flush=True)


def render(routes, original, intervals, physical, endpoints, boundary):
    fig, axes = plt.subplots(1, 2, figsize=(13, 6.5))
    fig.subplots_adjust(left=.07, right=.97, bottom=.22, top=.8, wspace=.25)
    for ax, cp in zip(axes, ["17732", "58197"]):
        route = routes.loc[routes.year.eq(2025) & routes.count_point_id.eq(cp)].iloc[0]
        old = original.loc[route.original_route_id]
        side = "source_last" if cp == "17732" else "source_first"
        parts = intervals.loc[intervals.experiment_route_id.eq(route.experiment_route_id)].sort_values("sequence")
        part = parts.iloc[-1 if side == "source_last" else 0]
        actual = Point(list(route.geometry.geoms)[-1].coords[-1]) if side == "source_last" else Point(next(iter(route.geometry.geoms)).coords[0])
        half = 15.
        extent = box(actual.x - half, actual.y - half, actual.x + half, actual.y + half)
        gpd.GeoSeries([physical.loc[part.physical_edge_id, "geometry"]], crs=27700).plot(ax=ax, color="#cbd5e1", linewidth=5)
        gpd.GeoSeries([route.geometry], crs=27700).plot(ax=ax, color="#f97316", linewidth=4)
        gpd.GeoSeries([old.geometry], crs=27700).plot(ax=ax, color="#0284c7", linewidth=2)
        clipped = boundary.intersection(extent)
        if not clipped.is_empty:
            gpd.GeoSeries([clipped], crs=27700).plot(ax=ax, color="#9333ea", linestyle="--", linewidth=2)
        eps = endpoints[2025]
        official = eps.loc[eps.count_point_id.eq(cp) & eps.source_endpoint.eq(side)].geometry.iloc[0]
        ax.scatter(official.x, official.y, color="#eab308", marker="s", s=65, zorder=8)
        ax.scatter(actual.x, actual.y, color="#111827", marker="*", s=100, zorder=9)
        ax.set_title(f"CP {cp}: separate experimental adjustment {route.added_length_m:.3f}m\nGeometry, direction, supported static checks: pass\nStructural pair evidence: {bool(route.qualified_structure_pair)}", fontsize=10)
        ax.set_xlim(actual.x - half, actual.x + half)
        ax.set_ylim(actual.y - half, actual.y + half)
        ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=3)
    fig.suptitle("Small endpoint adjustment experiment: original candidates retained; no baseline adoption", fontsize=13)
    fig.legend(handles=[Line2D([0], [0], color=c, linestyle=s, marker=m, label=label) for c, s, m, label in [
        ("#0284c7", "-", "", "Original candidate"), ("#f97316", "-", "", "Independent adjusted candidate"),
        ("#eab308", "", "s", "Official endpoint"), ("#111827", "", "*", "Experimental adjusted endpoint"),
        ("#9333ea", "--", "", "ONS district boundary")]], loc="lower center", bbox_to_anchor=(.5, .015), ncol=3, frameon=False)
    fig.savefig(ROOT / "reports/endpoint_adjustment_experiment_2025.png", dpi=160)
    plt.close(fig)


def report(routes, allocations, endpoints):
    columns = ["year", "count_point_id", "original_route_id", "experiment_route_id", "original_length_m", "adjusted_length_m", "added_length_m",
               "geometric_checks_pass", "supported_static_checks_no_conflict", "structure_experiment_pair_evidence", "qualified_structure_pair"]
    routes[columns].to_csv(OUT / "team_adjustment_review.csv", index=False, encoding="utf-8-sig")
    lines = ["# 两条小端点缺口的独立调整实验", "", "保留原正式候选与原独立实验，新增可追溯original_route_id的实验候选，只延长同一终端物理源边的一个来源区间。没有补路、改变道路编号或将实验候选合并正式结果。", "",
             "| 年份 | 计数点 | 原长度(m) | 实验长度(m) | 新增(m) | 几何/方向及支持静态检查 | 同路径双端结构证据 |", "| --- | --- | ---: | ---: | ---: | --- | --- |"]
    for r in routes.itertuples():
        lines.append(f"| {r.year} | {r.count_point_id} | {r.original_length_m:.6f} | {r.adjusted_length_m:.6f} | {r.added_length_m:.6f} | {r.qualified_candidate} | {r.qualified_structure_pair} |")
    lines += ["", "两条记录2024/2025各一条，共4条实验候选均通过原几何长度/计数点/端点30米条件、源边方向和支持范围内静态禁转检查；43条物理源边的原始节点链重新还原。正反遍历的通用无条件via-node及已支持via-way限制重新检查，原始转向节点段序列均未变化，不等于完整合法通行或原始限制绝对完整。", "",
        "CP17732延长2.119422米，到A232原始连接节点14849404；另一端继续依赖独立环岛结构语义。CP58197起点向路径外侧延长0.999135米，到行政区变更交点；另一端继续依赖环岛结构。两条都不是按原单节点口径直接形成双端证据，是否采纳环岛整体与端点移动仍待口径决定。", "",
        "新增来源长度只在现有单元内变化：", "", "| 年份 | 计数点 | 单元ID | 新增源长度(m) |", "| --- | --- | --- | ---: |"]
    for r in allocations.loc[allocations.additional_source_length_m.gt(.000001)].itertuples():
        lines.append(f"| {r.year} | {r.count_point_id} | {r.unit_id} | {r.additional_source_length_m:.6f} |")
    lines += ["", "单元来源区间仅对已验证的‘单物理源边路径、未吸收入路口的segment’恢复：按单元端点在源边上的里程定位，核对全长、几何一致及无间隙/重叠，再计算区间交叠。没有用整体分配比例或平面相交估算新增区间；没有新增单元或赋AADF。其他多边来源路径不在本局部算法支持范围内。", ""]
    numeric = [json.loads(row.boundary_check_json) for row in endpoints.itertuples() if row.descriptor_kind == "local_authority_boundary"]
    tiny = [r["window_to_boundary_m"] for r in numeric if r["numerical_contact_only"]]
    lines += [f"CP58197在理论边界交点重建几何后，严格intersects为false，最近距离约{min(tiny):.3g}米，属于浮点误差。实验配置明确采用1e-6米数值接触容差，并保存exact_intersects、numerical_contact_only及实际距离；它不会使厘米/米级未到达自动通过，旧正式边界条件未改。此实验是到达边界交点，并非路径已延伸至另一行政区内部。", "",
        "来源读回：4条候选、完整有序区间、16项端点、8次正反静态检查及6行单元来源分配记录重放验证。结果只覆盖指定实验候选，没有推断唯一性、全部可行路线、历史道路有效性或训练暴露量就绪。", "",
        "复现：`scripts/54_experiment_small_endpoint_adjustments.py`，再运行 `scripts/55_review_small_endpoint_adjustments.py`。产物 `data/processed/endpoint_adjustment_experiment_v1/`，团队清单 `team_adjustment_review.csv`；图 `reports/endpoint_adjustment_experiment_2025.png`；验证 `reports/endpoint-adjustment-verification.json`。正式候选修改0、采纳0，交通量未赋值。", ""]
    (ROOT / "docs/endpoint_adjustment_experiment.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
