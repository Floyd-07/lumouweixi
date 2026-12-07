"""区分官方/实际端点、实际跨界与同源边延续假设；不改候选或正式阈值。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import matplotlib
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import Point, box
from shapely.ops import substring

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/boundary_endpoint_gap_audit_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def point_intersections(geometry):
    if geometry.is_empty:
        return []
    if geometry.geom_type == "Point":
        return [geometry]
    if geometry.geom_type in {"MultiPoint", "GeometryCollection"}:
        return [point for part in geometry.geoms for point in point_intersections(part)]
    return []  # A coincident line is not a unique point crossing.


def boundary_has_overlap(geometry):
    if geometry.is_empty:
        return False
    if geometry.geom_type in {"LineString", "MultiLineString"}:
        return True
    return geometry.geom_type == "GeometryCollection" and any(boundary_has_overlap(part) for part in geometry.geoms)


def same_edge_continuation(geometry, from_m, to_m, side, boundary, district_signature, probe=.1):
    """Find real region transitions beyond the actual endpoint on the same oriented edge."""
    intersections = geometry.intersection(boundary)
    if boundary_has_overlap(intersections) or intersections.geom_type not in {"Point", "MultiPoint", "GeometryCollection"}:
        return {"status": "no_unique_point_crossing_or_boundary_overlap", "crossings": []}
    sign = 1 if to_m > from_m else -1
    origin = to_m if side == "source_last" else from_m
    direction = sign if side == "source_last" else -sign
    records = []
    for point in point_intersections(intersections):
        measure = geometry.project(point)
        gap = (measure - origin) * direction
        if gap <= .000001 or measure < probe or geometry.length - measure < probe:
            continue
        before, after = geometry.interpolate(measure - direction * probe), geometry.interpolate(measure + direction * probe)
        before_ids, after_ids = tuple(district_signature(before)), tuple(district_signature(after))
        if before_ids == after_ids or not (before_ids or after_ids):
            continue  # Touching without changing district membership is not crossing.
        records.append({"measure_m": measure, "along_edge_gap_m": gap, "x": point.x, "y": point.y,
                        "before_district_ids": list(before_ids), "after_district_ids": list(after_ids)})
    records.sort(key=lambda row: row["along_edge_gap_m"])
    return {"status": "forward_same_edge_crossing_found" if records else "no_forward_same_edge_region_transition", "crossings": records}


def nearby_boundary(official_distance, actual_distance, threshold, official_limit=30.):
    return bool(official_distance <= official_limit and actual_distance <= threshold)


def main():
    config = json.loads((ROOT / "configs/risk/boundary_endpoint_gap_audit.json").read_text(encoding="utf-8"))
    if config["official_endpoint_distance_m"] != 30. or config["candidate_endpoint_window_m"] != 30. or config["baseline_promotions"] != 0:
        raise ValueError("Review the experiment policy before changing official conditions")
    router, builder = load_script("24_reconstruct_major_road_routes"), load_script("09_build_road_units")
    semantic = load_script("35_audit_endpoint_descriptor_semantics")
    boundary_path = ROOT / "data/processed/london_lad_dec2024_bfe.parquet"
    districts = gpd.read_parquet(boundary_path)
    boundary = shapely.union_all(districts.geometry.boundary.array)
    code = next(column for column in districts.columns if column.lower().endswith("cd") and column.lower().startswith("lad"))

    def signature(point):
        return sorted(districts.loc[districts.geometry.contains(point), code].astype(str))

    baseline_path = ROOT / "data/processed/major_road_routes_v1/audit.json"
    baseline_sha = router.file_sha256(baseline_path)
    typed_folder = ROOT / "data/processed/endpoint_descriptor_audit_v1"
    typed_audit = json.loads((typed_folder / "audit.json").read_text(encoding="utf-8"))
    if router.file_sha256(boundary_path) != typed_audit["boundary_parquet_sha256"]:
        raise ValueError("Official district source changed")
    structure_folder = ROOT / "data/processed/junction_structure_experiment_v1"
    structure_audit = json.loads((structure_folder / "audit.json").read_text(encoding="utf-8"))
    if baseline_sha != structure_audit["baseline_audit_sha256"]:
        raise ValueError("Baseline changed")
    for name, digest in structure_audit["output_sha256"].items():
        if router.file_sha256(structure_folder / name) != digest:
            raise ValueError("Structure evidence changed")
    structure_routes = gpd.read_parquet(structure_folder / "unchanged_route_comparison.parquet")
    structure_details = json.loads((structure_folder / "route_structure_details.json").read_text(encoding="utf-8"))
    edge_path = ROOT / "data/processed/osm_20250101/road_edges.parquet"
    source = json.loads((ROOT / "data/processed/route_source_evidence_v1/audit.json").read_text(encoding="utf-8"))
    if router.file_sha256(edge_path) != source["osm_edges_sha256"]:
        raise ValueError("Physical roads changed")
    directed = builder.directed_road_sources(gpd.read_parquet(edge_path))
    physical = directed.drop_duplicates("physical_edge_id").set_index("physical_edge_id")
    direction_module = load_script("26_diagnose_major_road_routes")
    directions = direction_module.direction_evidence(directed, physical.reset_index())
    raw_source_path = ROOT / "data/processed/targeted_route_search_v1/raw_expanded_route_evidence.json"
    raw_source = json.loads(raw_source_path.read_text(encoding="utf-8"))
    source_ways = {row["way_id"]: row for row in raw_source["ways"]}
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    source_xy = {row["node_id"]: projection.transform(row["longitude"], row["latitude"]) for row in raw_source["node_locations_wgs84"]}
    turns = load_script("31_audit_experimental_turn_restrictions")
    rows, sensitivity, hypotheses, inputs, focus_geometries = [], [], [], {}, []
    for year in config["years"]:
        routes_path = ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_routes_{year}.parquet"
        parts_path = ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet"
        evidence_path = typed_folder / f"experimental_route_descriptor_evidence_{year}.parquet"
        endpoints_path = ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"
        descriptors_path = typed_folder / f"focused_endpoint_descriptor_evidence_{year}.parquet"
        witness_path = typed_folder / f"original_tag_witness_nodes_{year}.parquet"
        for path, key in [(routes_path, "experimental_routes"), (parts_path, "experimental_intervals"), (endpoints_path, "endpoints")]:
            if router.file_sha256(path) != typed_audit["input_sha256"][str(year)][key]:
                raise ValueError("Typed audit source version changed")
        routes = gpd.read_parquet(routes_path)
        parts = pd.read_parquet(parts_path)
        if set(parts.route_id) != set(routes.route_id):
            raise ValueError("Experimental route/interval identities differ")
        evidence = pd.read_parquet(evidence_path).set_index("route_id")
        descriptors = pd.read_parquet(descriptors_path)
        endpoints = gpd.read_parquet(endpoints_path)
        old_boundary_checks = descriptors.loc[descriptors.descriptor_kind.eq("local_authority_boundary")]
        if not evidence.index.is_unique or set(evidence.index) != set(routes.route_id):
            raise ValueError("Typed evidence inputs incomplete")
        print(f"[边界缺口] {year}: 固定{len(routes)}条实验路径，比较实际跨界与端点距离", flush=True)
        for descriptor in old_boundary_checks.itertuples():
            official = endpoints.loc[endpoints.count_point_id.eq(descriptor.count_point_id) & endpoints.source_endpoint.eq(descriptor.source_endpoint)].geometry.iloc[0]
            group = routes.loc[routes.count_point_id.eq(descriptor.count_point_id)]
            for route in group.itertuples():
                geometry_parts = list(route.geometry.geoms)
                actual = Point(geometry_parts[0].coords[0]) if descriptor.source_endpoint == "source_first" else Point(geometry_parts[-1].coords[-1])
                window = semantic.path_endpoint_window(route.geometry, descriptor.source_endpoint, 30.)
                actual_cross = official.distance(boundary) <= 30. and window.intersects(boundary)
                endpoint_distance = actual.distance(boundary)
                rows.append({"year": year, "count_point_id": route.count_point_id, "route_id": route.route_id,
                    "source_endpoint": descriptor.source_endpoint, "expected_label": descriptor.expected_label,
                    "official_to_boundary_m": official.distance(boundary), "actual_endpoint_to_boundary_m": endpoint_distance,
                    "actual_window_to_boundary_m": window.distance(boundary), "strict_actual_crossing_evidence": actual_cross,
                    "qualified_candidate": bool(evidence.loc[route.route_id, "geometry_and_static_checks_no_conflict"]),
                    **{f"endpoint_proximity_at_{int(t)}m": nearby_boundary(official.distance(boundary), endpoint_distance, t) for t in config["proximity_comparison_m"]},
                    "baseline_candidate_promoted": False})
        # Publish only endpoint-level proximity counts; do not combine flags from different paths.
        frame = pd.DataFrame([r for r in rows if r["year"] == year])
        for threshold in config["proximity_comparison_m"]:
            qualified = frame.loc[frame.qualified_candidate]
            passing = qualified.loc[qualified[f"endpoint_proximity_at_{int(threshold)}m"]]
            sensitivity.append({"year": year, "threshold_m": threshold, "boundary_descriptor_checks": len(frame),
                "qualified_endpoint_checks": len(qualified), "qualified_proximity_checks": len(passing),
                "qualified_strict_crossing_checks": int(qualified.strict_actual_crossing_evidence.sum()),
                "interpretation": "endpoint checks only, not whole-link validation"})
        focus = structure_routes.loc[structure_routes.year.eq(year) & structure_routes.count_point_id.eq(config["focus_count_point_id"])]
        original_parts = pd.read_parquet(ROOT / "data/processed/targeted_route_search_v1/source_intervals.parquet")
        for route in focus.itertuples():
            sequence = original_parts.loc[original_parts.route_id.eq(route.route_id)].sort_values("sequence")
            last = sequence.iloc[-1]
            edge = physical.loc[last.physical_edge_id]
            # Physical representative geometry is oriented u→v, as in the routing record.
            geometry = edge.geometry
            terminal = Point(list(route.geometry.geoms)[-1].coords[-1])
            if terminal.distance(geometry.interpolate(last.to_m)) > .001:
                raise ValueError("Physical edge orientation or candidate measure differs")
            continuation = same_edge_continuation(geometry, last.from_m, last.to_m, "source_last", boundary, signature, config["district_crossing_probe_m"])
            if not continuation["crossings"]:
                raise ValueError("No same-edge crossing available for focus diagnosis")
            crossing = continuation["crossings"][0]
            edge_direction = directions[last.physical_edge_id]
            source_order_supported = edge_direction["forward" if last.to_m > last.from_m else "reverse"]
            official = endpoints.loc[endpoints.count_point_id.eq(route.count_point_id) & endpoints.source_endpoint.eq("source_last")].geometry.iloc[0]
            extension = substring(geometry, last.to_m, crossing["measure_m"])
            if extension.geom_type != "LineString" or abs(extension.length - crossing["along_edge_gap_m"]) > .001:
                raise ValueError("Continuation length differs from source measure")
            edge_row = next(physical.loc[[last.physical_edge_id]].reset_index().itertuples(index=False))
            trace = turns.physical_trace(edge_row, [int(key) for key in builder.tag_values(edge_row.osmid)], source_ways, source_xy, .1)
            if not trace["resolved"]:
                raise ValueError("Same-edge original node trace unresolved")
            lo, hi = sorted([last.to_m, crossing["measure_m"]])
            extension_segments = [s for s in trace["segments"] if min(hi, s["hi"]) - max(lo, s["lo"]) > .00001]
            ring_details = [r for r in structure_details if r["route_id"] == route.route_id and r["source_endpoint"] == "source_first" and r["kind"] == "closed_roundabout_source_overlap"]
            hypotheses.append({"year": year, "count_point_id": route.count_point_id, "route_id": route.route_id,
                "physical_edge_id": last.physical_edge_id, "original_from_m": float(last.from_m), "original_to_m": float(last.to_m),
                "source_edge_length_m": float(geometry.length), **crossing,
                "euclidean_gap_m": terminal.distance(boundary), "official_endpoint_to_crossing_m": official.distance(Point(crossing["x"], crossing["y"])),
                "same_source_edge": True, "new_road_edges_needed": 0, "source_order_direction_supported": bool(source_order_supported),
                "extension_raw_segments": extension_segments, "extension_crosses_raw_node": len(extension_segments) > 1,
                "original_length_m": route.length_m, "hypothetical_length_to_boundary_m": route.length_m + extension.length,
                "hypothetical_length_constraint_passes": abs(route.length_m + extension.length - route.reported_length_m) <= max(50., .2 * route.reported_length_m),
                "ring_source_evidence_already_found": any(r["structural_evidence_found"] for r in ring_details),
                "hypothetical_pair_is_not_validated": True, "actual_candidate_modified": False, "full_turn_legality_verified": False,
                "baseline_candidate_promoted": False})
            if year == 2025:
                focus_geometries.extend([{"kind": "unchanged_candidate", "geometry": route.geometry},
                    {"kind": "same_edge_continuation_hypothesis", "geometry": extension},
                    {"kind": "complete_terminal_source_edge", "geometry": geometry},
                    {"kind": "official_endpoint", "geometry": official}, {"kind": "actual_endpoint", "geometry": terminal},
                    {"kind": "source_edge_boundary_crossing", "geometry": Point(crossing["x"], crossing["y"])}])
        # These files are registered even when no non-boundary decision is recomputed.
        for path in [routes_path, parts_path, evidence_path, endpoints_path, descriptors_path, witness_path]:
            inputs[str(path.relative_to(ROOT))] = router.file_sha256(path)
    OUT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(OUT / "boundary_endpoint_checks.parquet", index=False)
    pd.DataFrame(sensitivity).to_csv(OUT / "endpoint_proximity_comparison.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(hypotheses).drop(columns="extension_raw_segments").to_csv(OUT / "same_source_edge_continuation.csv", index=False, encoding="utf-8-sig")
    (OUT / "same_source_edge_continuation.json").write_text(json.dumps(hypotheses, ensure_ascii=False, indent=2), encoding="utf-8")
    layers = gpd.GeoDataFrame(focus_geometries, geometry="geometry", crs=27700)
    layers.to_parquet(OUT / "focus_geometry_comparison_2025.parquet", index=False)
    for path in [boundary_path, baseline_path, typed_folder / "audit.json", structure_folder / "audit.json", edge_path,
        structure_folder / "unchanged_route_comparison.parquet", structure_folder / "route_structure_details.json",
        ROOT / "data/processed/targeted_route_search_v1/source_intervals.parquet", raw_source_path]:
        inputs[str(path.relative_to(ROOT))] = router.file_sha256(path)
    if router.file_sha256(baseline_path) != baseline_sha:
        raise ValueError("Baseline unexpectedly changed")
    output_names = ["boundary_endpoint_checks.parquet", "endpoint_proximity_comparison.csv", "same_source_edge_continuation.csv",
                    "same_source_edge_continuation.json", "focus_geometry_comparison_2025.parquet"]
    audit = {"config": config, "baseline_audit_sha256": baseline_sha, "input_sha256": inputs,
             "output_sha256": {name: router.file_sha256(OUT / name) for name in output_names},
             "endpoint_checks": len(rows), "continuation_hypotheses": hypotheses, "sensitivity": sensitivity,
             "baseline_unchanged": True, "actual_candidates_modified": 0, "baseline_promotions": 0}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    render_and_report(layers, districts, hypotheses, sensitivity, physical, config)
    print(json.dumps({"endpoint_checks": len(rows), "continuation_hypotheses": hypotheses, "sensitivity": sensitivity}, ensure_ascii=False), flush=True)


def render_and_report(layers, districts, hypotheses, sensitivity, physical, config):
    focus = next(row for row in hypotheses if row["year"] == 2025)
    crossing = Point(focus["x"], focus["y"])
    fig, ax = plt.subplots(figsize=(8, 7), layout="constrained")
    extent = box(crossing.x - 35, crossing.y - 30, crossing.x + 35, crossing.y + 30)
    local = districts.loc[districts.intersects(extent)]
    local.geometry.boundary.intersection(extent).plot(ax=ax, color="#9333ea", linewidth=2, linestyle="--")
    gpd.GeoSeries([physical.loc[focus["physical_edge_id"], "geometry"]], crs=27700).plot(ax=ax, color="#cbd5e1", linewidth=5)
    for kind, color, width in [("unchanged_candidate", "#0284c7", 3), ("same_edge_continuation_hypothesis", "#f97316", 4)]:
        layers.loc[layers.kind.eq(kind)].plot(ax=ax, color=color, linewidth=width)
    markers = [("official_endpoint", "#eab308", "s", (-90, 30), "Official endpoint"),
               ("actual_endpoint", "#0284c7", "o", (-120, -40), "Actual unchanged endpoint"),
               ("source_edge_boundary_crossing", "#111827", "*", (12, 12), "Same-edge boundary crossing")]
    for kind, color, marker, offset, label in markers:
        point = layers.loc[layers.kind.eq(kind)].geometry.iloc[0]
        ax.scatter(point.x, point.y, color=color, marker=marker, s=90, zorder=10)
        ax.annotate(label, (point.x, point.y), xytext=offset, textcoords="offset points", fontsize=9,
                    arrowprops={"arrowstyle": "-", "color": "#6b7280"}, bbox={"facecolor": "white", "edgecolor": "none", "alpha": .8})
    ax.set_xlim(crossing.x - 35, crossing.x + 35)
    ax.set_ylim(crossing.y - 30, crossing.y + 30)
    ax.set_aspect("equal")
    ax.ticklabel_format(useOffset=False, style="plain")
    ax.set_title(f"CP46121: {focus['euclidean_gap_m']:.2f}m nearest distance; {focus['along_edge_gap_m']:.2f}m along road\n"
                 "Orange segment is a continuation hypothesis; candidate remains unchanged", fontsize=11)
    fig.legend(handles=[Line2D([0], [0], color=c, linewidth=3, linestyle=s, label=label) for c, s, label in [
        ("#0284c7", "-", "Unchanged candidate"), ("#f97316", "-", "Same-edge continuation hypothesis"),
        ("#9333ea", "--", "ONS district boundary")]], loc="outside lower center", ncol=1, frameon=False)
    fig.savefig(ROOT / "reports/boundary_endpoint_gap_2025.png", dpi=160)
    plt.close(fig)
    lines = ["# 行政边界端点缺口：沿原道路的独立诊断", "",
        f"CP46121的实际候选尾端距ONS行政边界最近{focus['euclidean_gap_m']:.2f}米；沿同一物理源边继续{focus['along_edge_gap_m']:.2f}米才到真实边界交点，两个距离不是同一含义。交点源边里程{focus['measure_m']:.6f}米，原候选停止于{focus['original_to_m']:.6f}米，源边全长{focus['source_edge_length_m']:.2f}米。", "",
        f"交点前后各{config['district_crossing_probe_m']}米的行政区成员由{focus['before_district_ids']}变为{focus['after_district_ids']}，不是只接触边界。无需新增道路边，原有源边方向支持；延续段跨越原始节点：{focus['extension_crosses_raw_node']}。原路径{focus['original_length_m']:.2f}米，假设延续至边界为{focus['hypothetical_length_to_boundary_m']:.2f}米，仍在原几何长度容差内。官方端点距此交点{focus['official_endpoint_to_crossing_m']:.2f}米。该延续是独立假设，未改动实际候选，未据此声明完整禁转或双端最终通过。", "",
        "| 年份 | 端点接近阈值(m) | 静态合格端点检查 | 实际跨界检查通过 | 端点接近检查通过 |", "| --- | ---: | ---: | ---: | ---: |"]
    for row in sensitivity:
        lines.append(f"| {row['year']} | {row['threshold_m']} | {row['qualified_endpoint_checks']} | {row['qualified_strict_crossing_checks']} | {row['qualified_proximity_checks']} |")
    lines += ["", "表内只比较既有25条短环岛实验链路中的行政边界端点检查，不是链路数量或全伦敦准确率。实际跨界与端点距离分开报告：路径首尾30米可能穿过边界后又远离，不能假设两个指标必然包含。官方端点仍须距边界≤30米。", "",
        "可供后续讨论的规则：", "",
        "1. 保留当前实际跨界条件，增加端点距离和缺口原因字段（建议当前继续使用）。候选及计数不变，直接暴露边界附近未跨越的情况。",
        "2. 对行政边界另设位置容差。会改变证据含义，必须与交通工程口径及边界年份共同确认，不能为了单例选10米。",
        "3. 将候选端点移动到同源边边界交点。会改变路径区间、长度、端点吸附、来源分配及下游审计，须单独重验并评估年度一致性，不自动采用。", "",
        "当前证据支持把这一例归为端点截取与边界位置差异，而非缺路或断网；不能据此将所有边界缺口自动通过。环岛整体定义仍属于另一项独立实验。完整正式规则变更尚未提出实施。", "",
        "复现：`.venv/Scripts/python.exe scripts/44_audit_boundary_endpoint_gaps.py`；读回重放：`scripts/45_verify_boundary_endpoint_gaps.py`。产物 `data/processed/boundary_endpoint_gap_audit_v1/`；图 `reports/boundary_endpoint_gap_2025.png`；验证 `reports/boundary-endpoint-gap-verification.json`。正式基线未变、实际候选修改0条、采纳0条。", ""]
    (ROOT / "docs/boundary_endpoint_gap_audit.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
