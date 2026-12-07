"""在既有候选实际源区间中核对环岛结构，单候选配对，正式结果不变。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import matplotlib
import pandas as pd
import shapely
from shapely.geometry import box

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/ring_path_evidence_experiment_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pair_flags(flags):
    direct = flags[("source_first", "named_start")] and flags[("source_last", "named_end")]
    swapped = flags[("source_first", "named_end")] and flags[("source_last", "named_start")]
    return bool(direct or swapped)


def ring_support(official_to_ring_m, overlap_m, closed, reference_contacts, threshold=30., min_overlap=.00001):
    return bool(closed and reference_contacts and official_to_ring_m <= threshold and overlap_m > min_overlap)


def link_status(group):
    qualified = group.loc[group.qualified_candidate]
    if (qualified.strict_pair_evidence).any():
        return "strict_pair_already_supported"
    if qualified.experimental_pair_evidence.any():
        return "same_qualified_candidate_pair_supported_in_structure_experiment"
    if qualified.structure_added_endpoint.any():
        return "structure_added_endpoint_but_same_candidate_pair_incomplete"
    return "no_additional_endpoint_support_in_qualified_candidates"


def main():
    config = json.loads((ROOT / "configs/risk/ring_path_evidence_experiment.json").read_text(encoding="utf-8"))
    if (config["endpoint_distance_m"] != 30. or config["allow_nearby_off_path_ring"] or not config["require_same_candidate_for_both_endpoints"]
            or config["endpoint_semantics_finalized"] or config["baseline_promotions"] != 0):
        raise ValueError("Review experiment policy before changing these conditions")
    router = load_script("24_reconstruct_major_road_routes")
    semantic, offsets = load_script("35_audit_endpoint_descriptor_semantics"), load_script("37_diagnose_endpoint_offsets")
    via, structure = load_script("33_audit_via_way_and_endpoint_witnesses"), load_script("42_experiment_junction_structure_evidence")
    triage_folder = ROOT / "data/processed/missing_descriptor_triage_v1"
    triage_path = triage_folder / "audit.json"
    triage = json.loads(triage_path.read_text(encoding="utf-8"))
    for name, digest in triage["output_sha256"].items():
        if router.file_sha256(triage_folder / name) != digest:
            raise ValueError("Triage evidence changed")
    for path, digest in triage["input_sha256"].items():
        if router.file_sha256(ROOT / path.replace("\\", "/")) != digest:
            raise ValueError("Triage source changed")
    baseline_path = ROOT / "data/processed/major_road_routes_v1/audit.json"
    if router.file_sha256(baseline_path) != triage["baseline_audit_sha256"]:
        raise ValueError("Baseline changed")
    raw = json.loads((triage_folder / "raw_local_sources.json").read_text(encoding="utf-8"))
    rings = {r["component_id"]: r for r in raw["rings"]}
    ring_layers = gpd.read_parquet(triage_folder / "nearby_explicit_rings.parquet").set_index("component_id")
    witnesses = {(r["year"], r["count_point_id"], r["source_endpoint"], r["expected_label"]): r["witnesses"] for r in raw["endpoint_witnesses"]}
    clues = {}
    for clue in raw["ring_reference_clues"]:
        key = clue["year"], clue["count_point_id"], clue["source_endpoint"], clue["expected_label"]
        clues.setdefault(key, []).append(clue)
    descriptors = pd.read_parquet(triage_folder / "endpoint_descriptor_triage.parquet")
    descriptor_lookup = {(r.year, r.count_point_id, r.source_endpoint, r.expected_label): r for r in descriptors.itertuples()}
    boundary_path = ROOT / "data/processed/london_lad_dec2024_bfe.parquet"
    boundary = shapely.union_all(gpd.read_parquet(boundary_path).geometry.boundary.array)
    typed_path = ROOT / "data/processed/endpoint_descriptor_audit_v1/audit.json"
    typed = json.loads(typed_path.read_text(encoding="utf-8"))
    trace_path = ROOT / "data/processed/experimental_turn_audit_v1/physical_raw_trace_audit.parquet"
    if router.file_sha256(trace_path) != typed["physical_raw_trace_sha256"]:
        raise ValueError("Original route trace version changed")
    trace_frame = pd.read_parquet(trace_path)
    if not trace_frame.resolved.all() or not trace_frame.physical_edge_id.is_unique:
        raise ValueError("Original route traces unresolved")
    traces = {r.physical_edge_id: json.loads(r.segments_json) for r in trace_frame.itertuples()}
    route_rows, endpoint_rows, detail_rows, link_rows, inputs, plot_tables = [], [], [], [], {}, {}
    for year in config["years"]:
        ids = set(descriptors.loc[descriptors.year.eq(year)].count_point_id)
        paths = {"routes": ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_routes_{year}.parquet",
                 "intervals": ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet",
                 "typed": ROOT / f"data/processed/endpoint_descriptor_audit_v1/experimental_route_descriptor_evidence_{year}.parquet",
                 "endpoints": ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"}
        for label, expected in [("routes", "experimental_routes"), ("intervals", "experimental_intervals"), ("endpoints", "endpoints")]:
            if router.file_sha256(paths[label]) != typed["input_sha256"][str(year)][expected]:
                raise ValueError("Candidate input version changed")
        routes = gpd.read_parquet(paths["routes"])
        routes = routes.loc[routes.count_point_id.isin(ids)]
        intervals = pd.read_parquet(paths["intervals"])
        old = pd.read_parquet(paths["typed"]).set_index("route_id")
        endpoints = gpd.read_parquet(paths["endpoints"])
        plot_tables[year] = routes, endpoints
        print(f"[环岛实际到达] {year}: {len(ids)}条链路，{len(routes)}条原候选", flush=True)
        for route in routes.to_dict("records"):
            parts = intervals.loc[intervals.route_id.eq(route["route_id"])].sort_values("sequence")
            if not set(parts.physical_edge_id) <= set(traces):
                raise ValueError("Candidate physical trace missing")
            reached, length = via.reached_node_measures(parts, traces, .00001)
            if abs(length - route["length_m"]) > .001:
                raise ValueError("Source interval length disagrees with route")
            strict, alternative = {}, {}
            added = False
            for side in ["source_first", "source_last"]:
                official = endpoints.loc[endpoints.count_point_id.eq(route["count_point_id"]) & endpoints.source_endpoint.eq(side)].geometry.iloc[0]
                window = semantic.path_endpoint_window(route["geometry"], side, 30.)
                for label in ["named_start", "named_end"]:
                    key = year, route["count_point_id"], side, label
                    descriptor = descriptor_lookup[key]
                    exact_nodes = offsets.node_evidence_within(witnesses[key], reached, length, side, 30.)
                    current = (official.distance(boundary) <= 30. and window.intersects(boundary)) if descriptor.descriptor_kind == "local_authority_boundary" else bool(exact_nodes)
                    supported = []
                    for clue in clues.get(key, []):
                        ring = rings[clue["component_id"]]
                        distance = official.distance(ring_layers.loc[ring["component_id"], "geometry"])
                        overlap = structure.source_window_overlap(parts, traces, set(ring["way_ids"]), side, 30.)
                        contacts = all(bool(ring["road_contacts"].get(ref)) for ref in clue["target_references"] + clue["cross_references"])
                        found = ring_support(distance, overlap, ring["closed_raw_cycle"], contacts, 30., config["minimum_source_overlap_m"])
                        if found:
                            supported.append(ring["component_id"])
                        detail_rows.append({"year": year, "count_point_id": route["count_point_id"], "route_id": route["route_id"],
                            "source_endpoint": side, "expected_label": label, "component_id": ring["component_id"],
                            "official_to_ring_m": distance, "actual_window_ring_source_overlap_m": overlap, "ring_structure_support": found,
                            "semantics_finalized": False})
                    strict[(side, label)], alternative[(side, label)] = bool(current), bool(current or supported)
                    added |= bool(supported and not current)
                    endpoint_rows.append({"year": year, "count_point_id": route["count_point_id"], "route_id": route["route_id"],
                        "source_endpoint": side, "expected_label": label, "descriptor_kind": descriptor.descriptor_kind,
                        "original_text": descriptor.original_text, "qualified_candidate": bool(old.loc[route["route_id"], "geometry_and_static_checks_no_conflict"]),
                        "strict_evidence": bool(current), "experimental_evidence": bool(current or supported),
                        "ring_component_ids_json": json.dumps(supported), "actual_node_ids_json": json.dumps(sorted({w["osm_node_id"] for w in exact_nodes})),
                        "boundary_official_distance_m": official.distance(boundary) if descriptor.descriptor_kind == "local_authority_boundary" else None,
                        "boundary_actual_window_distance_m": window.distance(boundary) if descriptor.descriptor_kind == "local_authority_boundary" else None})
            previous = old.loc[route["route_id"]]
            if pair_flags(strict) != previous.both_descriptor_evidence_found:
                raise ValueError("Strict endpoint results differ from prior typed audit")
            route_rows.append({**route, "qualified_candidate": bool(previous.geometry_and_static_checks_no_conflict),
                "strict_pair_evidence": pair_flags(strict), "experimental_pair_evidence": pair_flags(alternative),
                "structure_added_endpoint": added, "endpoint_semantics_finalized": False, "baseline_candidate_promoted": False})
        frame = pd.DataFrame([r for r in route_rows if r["year"] == year]).drop(columns="geometry")
        for cp, group in frame.groupby("count_point_id"):
            link_rows.append({"year": year, "count_point_id": cp, "candidate_count": len(group), "qualified_candidates": int(group.qualified_candidate.sum()),
                "qualified_strict_pair_count": int((group.qualified_candidate & group.strict_pair_evidence).sum()),
                "qualified_experimental_pair_count": int((group.qualified_candidate & group.experimental_pair_evidence).sum()),
                "diagnosis": link_status(group), "endpoint_semantics_finalized": False, "baseline_candidate_promoted": False})
        for path in paths.values():
            inputs[str(path.relative_to(ROOT))] = router.file_sha256(path)
    OUT.mkdir(parents=True, exist_ok=True)
    routes_frame = gpd.GeoDataFrame(route_rows, geometry="geometry", crs=27700)
    endpoints_frame = pd.DataFrame(endpoint_rows)
    routes_frame.to_parquet(OUT / "unchanged_route_comparison.parquet", index=False)
    endpoints_frame.to_parquet(OUT / "actual_endpoint_evidence.parquet", index=False)
    pd.DataFrame(detail_rows).to_parquet(OUT / "actual_ring_source_overlap.parquet", index=False)
    links = pd.DataFrame(link_rows)
    links.to_csv(OUT / "team_link_review.csv", index=False, encoding="utf-8-sig")
    # Read back and independently pair only evidence belonging to the same original candidate.
    saved = gpd.read_parquet(OUT / "unchanged_route_comparison.parquet").set_index("route_id")
    saved_endpoints = pd.read_parquet(OUT / "actual_endpoint_evidence.parquet")
    for route_id, group in saved_endpoints.groupby("route_id"):
        if len(group) != 4:
            raise ValueError("Candidate endpoint pairing is incomplete")
        for field, result_column in [("strict_evidence", "strict_pair_evidence"), ("experimental_evidence", "experimental_pair_evidence")]:
            flags = {(r.source_endpoint, r.expected_label): getattr(r, field) for r in group.itertuples()}
            if pair_flags(flags) != saved.loc[route_id, result_column]:
                raise ValueError("Saved single-candidate endpoint pairing disagrees")
    for row in routes_frame.itertuples():
        if not row.geometry.equals_exact(saved.loc[row.route_id, "geometry"], .000001):
            raise ValueError("Saved original candidate geometry changed")
    for path in [triage_path, triage_folder / "raw_local_sources.json", triage_folder / "nearby_explicit_rings.parquet",
                 triage_folder / "endpoint_descriptor_triage.parquet", boundary_path, trace_path, typed_path, baseline_path]:
        inputs[str(path.relative_to(ROOT))] = router.file_sha256(path)
    if router.file_sha256(baseline_path) != triage["baseline_audit_sha256"]:
        raise ValueError("Baseline unexpectedly changed")
    summaries = {str(year): group.diagnosis.value_counts().to_dict() for year, group in links.groupby("year")}
    outputs = ["unchanged_route_comparison.parquet", "actual_endpoint_evidence.parquet", "actual_ring_source_overlap.parquet", "team_link_review.csv"]
    audit = {"config": config, "baseline_audit_sha256": triage["baseline_audit_sha256"], "pbf_sha256": triage["pbf_sha256"],
        "input_sha256": inputs, "output_sha256": {name: router.file_sha256(OUT / name) for name in outputs},
        "route_comparisons": len(routes_frame), "endpoint_checks": len(endpoints_frame), "ring_source_checks": len(detail_rows),
        "link_diagnoses_by_year": summaries, "baseline_unchanged": True, "actual_candidates_modified": 0, "baseline_promotions": 0}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    proof = {"saved_original_routes_checked": len(saved), "single_candidate_endpoint_pairs_replayed": len(saved),
             "endpoint_checks": len(saved_endpoints), "baseline_unchanged": True, "baseline_promotions": 0}
    (ROOT / "reports/ring-path-evidence-verification.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    write_report(links, summaries)
    render_examples(routes_frame, plot_tables[2025][1], ring_layers)
    print(json.dumps({"routes": len(saved), "endpoints": len(saved_endpoints), "ring_checks": len(detail_rows), "diagnoses": summaries}, ensure_ascii=False), flush=True)


def write_report(links, summaries):
    lines = ["# 同一候选路径的环岛实际到达实验", "",
        "对两年各13条缺口链路保持原候选、静态合格判断和30米条件，核查候选首尾30米的实际原始源way区间是否属于对应显式闭环。原始同节点/街名与行政边界实际跨界沿用原规则，只有道路编号增加独立结构证据；道路编号文字是否允许解释为环岛整体尚未确认。", "",
        "| 年份 | 计数点 | 原候选/静态合格 | 原双端候选 | 结构实验双端候选 | 诊断 |", "| --- | --- | --- | ---: | ---: | --- |"]
    for row in links.itertuples():
        lines.append(f"| {row.year} | {row.count_point_id} | {row.candidate_count}/{row.qualified_candidates} | {row.qualified_strict_pair_count} | {row.qualified_experimental_pair_count} | {row.diagnosis} |")
    lines += ["", f"年度分类：`{json.dumps(summaries, ensure_ascii=False)}`。结构实验双端候选数量不是新通过正式道路数，更不是准确率或暴露量覆盖率。", "",
        "两年结果一致：CP17024（A408）、6243（A20）、6783（A223）各有同一静态合格候选的双端结构实验支持，候选数分别2、2、1；CP17732、46211、58197只新增一端支持；其余7条没有新增端点支持。CP36803、46833、56256、56708、7064及2024 CP16746/2025 CP97314的附近环岛没有进入相应候选端点30米实际源区间。CP56694没有对应显式闭环线索。", "",
        "环岛证据必须同时满足：原始way为显式闭环，目标及描述交叉编号道路有真实接入节点，官方端点距该环岛≤30米，该候选首/尾30米有实际原始环岛源区间。附近环岛、路径中部经过或不同道路平面相交不计。两端必须在同一静态合格候选上成立，不能把不同路径或不同年份的端点证据拼接。", "",
        "MAYLANDS WAY仍只接受精确原始名称，环岛连接不能替代街名证据；行政边界仍要求实际相交，不因附近有环岛而放宽。CP56694没有对应闭环线索，保持单独缺口。2024 CP16746与2025 CP97314分别保留原ID，不建立跨年等价。", "",
        "复现：`.venv/Scripts/python.exe scripts/48_experiment_ring_path_endpoint_evidence.py`。产物 `data/processed/ring_path_evidence_experiment_v1/`；逐候选端点与实际环岛源重叠明细、`team_link_review.csv`。来源独立重放：`scripts/49_verify_ring_path_endpoint_evidence.py`；记录 `reports/ring-path-evidence-verification.json`；四例图 `reports/ring_path_endpoint_evidence_2025.png`。未改候选、正式规则或交通量，采纳0条。", ""]
    (ROOT / "docs/ring_path_endpoint_experiment.md").write_text("\n".join(lines), encoding="utf-8")


def render_examples(routes, endpoints, rings):
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    cases = [("17024", "source_last", "Both ends supported in structural experiment"),
             ("17732", "source_first", "Ring end supported; other end still missing"),
             ("36803", "source_first", "Nearby ring is outside actual path end"),
             ("46211", "source_first", "Ring support cannot replace missing exact street name")]
    fig, axes = plt.subplots(2, 2, figsize=(14, 12))
    fig.subplots_adjust(left=.07, right=.97, bottom=.12, top=.88, hspace=.3, wspace=.25)
    semantic = load_script("35_audit_endpoint_descriptor_semantics")
    samples = []
    for ax, (cp, side, title) in zip(axes.flat, cases):
        group = routes.loc[routes.year.eq(2025) & routes.count_point_id.eq(cp)]
        route = group.sort_values(["qualified_candidate", "experimental_pair_evidence", "structure_added_endpoint", "length_error_m", "route_id"], ascending=[False, False, False, True, True]).iloc[0]
        official = endpoints.loc[endpoints.count_point_id.eq(cp) & endpoints.source_endpoint.eq(side)].geometry.iloc[0]
        half = 140.
        extent = box(official.x - half, official.y - half, official.x + half, official.y + half)
        roads.iloc[roads.sindex.query(extent, predicate="intersects")].plot(ax=ax, color="#cbd5e1", linewidth=.9)
        local = rings.loc[rings.intersects(extent)]
        if not local.empty:
            local.plot(ax=ax, color="#f97316", linewidth=3, alpha=.7)
        gpd.GeoSeries([route.geometry], crs=27700).plot(ax=ax, color="#0284c7", linewidth=2)
        gpd.GeoSeries([semantic.path_endpoint_window(route.geometry, side, 30.)], crs=27700).plot(ax=ax, color="#111827", linewidth=3, linestyle="--")
        gpd.GeoSeries([official.buffer(30.)], crs=27700).boundary.plot(ax=ax, color="#eab308", linewidth=1.)
        ax.scatter(official.x, official.y, color="#eab308", marker="s", s=55, zorder=8)
        ax.set_title(f"CP {cp}: {title}\nSame qualified route pair: {bool(route.qualified_candidate and route.experimental_pair_evidence)}", fontsize=10)
        ax.set_xlim(official.x - half, official.x + half)
        ax.set_ylim(official.y - half, official.y + half)
        ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=3)
        samples.append({"year": 2025, "count_point_id": cp, "source_endpoint": side, "route_id": route.route_id, "reason": title})
    fig.suptitle("Actual source intervals at ring endpoints: unchanged paths; no formal adoption", fontsize=14)
    fig.legend(handles=[Line2D([0], [0], color=c, linestyle=s, label=label, linewidth=2.5) for c, s, label in [
        ("#0284c7", "-", "Original candidate path"), ("#111827", "--", "Actual first/last 30m"),
        ("#f97316", "-", "Explicit ring source ways"), ("#eab308", "-", "Official endpoint / 30m circle")]],
        loc="lower center", bbox_to_anchor=(.5, .02), ncol=2, frameon=False)
    fig.savefig(ROOT / "reports/ring_path_endpoint_evidence_2025.png", dpi=150)
    plt.close(fig)
    pd.DataFrame(samples).to_csv(ROOT / "reports/ring_path_endpoint_evidence_2025.csv", index=False, encoding="utf-8-sig")


if __name__ == "__main__":
    main()
