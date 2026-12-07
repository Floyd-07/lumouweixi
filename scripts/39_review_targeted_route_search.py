"""读回定向搜索证据，重放原始节点/静态限制/端点检查并绘制四例对照。"""

from __future__ import annotations

import json
from itertools import pairwise
from pathlib import Path

import geopandas as gpd
import matplotlib
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import box

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/targeted_route_search_v1"
REPORTS = ROOT / "reports"


def load_script(name):
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verify(routes, intervals, roads, boundaries):
    """Recompute evidence from persisted sources instead of trusting route booleans."""
    audit = json.loads((OUT / "audit.json").read_text(encoding="utf-8"))
    router, builder = load_script("24_reconstruct_major_road_routes"), load_script("09_build_road_units")
    turns, via = load_script("31_audit_experimental_turn_restrictions"), load_script("33_audit_via_way_and_endpoint_witnesses")
    search = load_script("38_audit_targeted_route_search")
    semantic, offsets = load_script("35_audit_endpoint_descriptor_semantics"), load_script("37_diagnose_endpoint_offsets")
    direction = load_script("26_diagnose_major_road_routes")
    assert router.file_sha256(ROOT / "data/processed/major_road_routes_v1/audit.json") == audit["baseline_audit_sha256"]
    assert audit["config"] == json.loads((ROOT / "configs/risk/targeted_route_search.json").read_text(encoding="utf-8"))
    assert routes.crs.to_epsg() == 27700 and routes.route_id.is_unique
    assert set(intervals.route_id) == set(routes.route_id)
    directed = builder.directed_road_sources(roads)
    physical = directed.drop_duplicates("physical_edge_id")
    flags = direction.direction_evidence(directed, physical)
    selected = physical.loc[physical.physical_edge_id.isin(intervals.physical_edge_id)]
    assert set(selected.physical_edge_id) == set(intervals.physical_edge_id)
    raw = json.loads((OUT / "raw_expanded_route_evidence.json").read_text(encoding="utf-8"))
    assert raw["pbf_sha256"] == audit["pbf_sha256"]
    ways = {row["way_id"]: row for row in raw["ways"]}
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    xy = {r["node_id"]: projection.transform(r["longitude"], r["latitude"]) for r in raw["node_locations_wgs84"]}
    traces = {r.physical_edge_id: turns.physical_trace(r, [int(v) for v in builder.tag_values(r.osmid)], ways, xy, .1)
              for r in selected.itertuples()}
    assert all(row["resolved"] for row in traces.values())
    raw_traces = {key: row["segments"] for key, row in traces.items()}
    details = {row["route_id"]: row for row in json.loads((OUT / "static_turn_details.json").read_text(encoding="utf-8"))}
    boundary = shapely.union_all(boundaries.geometry.boundary.array)
    cache = {}
    for year in audit["config"]["years"]:
        folder = ROOT / "data/processed/endpoint_offset_diagnostics_v1"
        raw_witnesses = json.loads((folder / f"raw_node_descriptor_witnesses_{year}.json").read_text(encoding="utf-8"))
        witnesses = {(r["count_point_id"], r["source_endpoint"], r["expected_label"]): r["witnesses"] for r in raw_witnesses}
        descriptors = {(r.count_point_id, r.source_endpoint, r.expected_label): r for r in pd.read_parquet(folder / f"endpoint_offset_evidence_{year}.parquet").itertuples()}
        cache[year] = witnesses, descriptors
        previous = pd.read_parquet(ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_routes_{year}.parquet")
        for point_id in audit["config"]["target_count_point_ids"]:
            group = routes.loc[routes.year.eq(year) & routes.count_point_id.eq(point_id)]
            small, large = [group.loc[group.path_limit.eq(limit)] for limit in [12, 120]]
            assert set(small.source_intervals_signature) == set(previous.loc[previous.count_point_id.eq(point_id)].source_intervals_signature)
            assert set(small.source_intervals_signature) <= set(large.source_intervals_signature)
    for route in routes.to_dict("records"):
        parts = intervals.loc[intervals.route_id.eq(route["route_id"])].sort_values("sequence")
        assert parts.sequence.tolist() == list(range(len(parts)))
        length = (parts.to_m - parts.from_m).abs().sum()
        assert abs(length - route["length_m"]) < .001 and abs(length - route["geometry"].length) < .001
        geoms = list(route["geometry"].geoms)
        assert all(shapely.Point(a.coords[-1]).distance(shapely.Point(b.coords[0])) < .001 for a, b in pairwise(geoms))
        segments, reasons = turns.trace_intervals(parts, traces, .00001)
        detail = details[route["route_id"]]
        assert segments == detail["raw_segments"] and reasons == detail["trace_reasons"] == []
        forward = via.check_order(segments, raw["restriction_relations"], ways, reasons, turns.evaluate_relation)
        reverse = via.check_order([{"a": s["b"], "b": s["a"], "way_id": s["way_id"]} for s in reversed(segments)], raw["restriction_relations"], ways, reasons, turns.evaluate_relation)
        assert forward == detail["forward"] and reverse == detail["reverse"]
        evidence = direction.inspect_route_direction(parts, flags)
        assert all(route[key] == value for key, value in evidence.items())
        compatible = []
        if evidence["all_edges_support_source_order"] and not evidence["self_loop_direction_unknown"]:
            compatible.append(forward["status"])
        if evidence["all_edges_support_reverse_order"] and not evidence["self_loop_direction_unknown"]:
            compatible.append(reverse["status"])
        no_conflict = "no_conflict_in_supported_static_checks" in compatible
        assert route["supported_static_checks_no_conflict"] == no_conflict
        assert route["qualified_candidate"] == (route["candidate_passes_geometric_checks"] and no_conflict)
        reached, reached_length = via.reached_node_measures(parts, raw_traces, .00001)
        assert abs(reached_length - length) < .001
        witnesses, descriptors = cache[route["year"]]
        keys = [(side, label) for side in ["source_first", "source_last"] for label in ["named_start", "named_end"]]
        cp = route["count_point_id"]
        for threshold in [30., 250.]:
            found, _ = search.compare_endpoint_evidence(route, reached, length,
                {key: witnesses.get((cp, *key), []) for key in keys}, {key: descriptors[(cp, *key)] for key in keys},
                boundary, projection, threshold, semantic, offsets)
            assert found == route[f"pair_evidence_at_{int(threshold)}m"]
        assert 0 < route["missing_reference_length_m"] <= 50.000001
        assert max(route["first_endpoint_snap_m"], route["last_endpoint_snap_m"]) <= 30.000001
        assert not route["baseline_candidate_promoted"] and not route["full_turn_legality_verified"]
    result = {"routes_verified": len(routes), "source_intervals_verified": len(intervals), "physical_traces_verified": len(traces),
              "related_restrictions_replayed": len(raw["restriction_relations"]), "baseline_unchanged": True,
              "twelve_path_signatures_reproduced": True, "expanded_candidates_preserve_previous": True,
              "direction_static_turn_and_endpoint_checks_replayed": True, "baseline_promotions": 0}
    (REPORTS / "targeted-route-search-verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result), flush=True)


def main():
    REPORTS.mkdir(exist_ok=True)
    routes = gpd.read_parquet(OUT / "targeted_route_findings.parquet")
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    boundaries = gpd.read_parquet(ROOT / "data/processed/london_lad_dec2024_bfe.parquet")
    verify(routes, pd.read_parquet(OUT / "source_intervals.parquet"), roads, boundaries)
    year = 2025
    points = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet").set_index("count_point_id")
    endpoints = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
    nodes = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_nodes.parquet")
    witnesses = json.loads((ROOT / f"data/processed/endpoint_offset_diagnostics_v1/raw_node_descriptor_witnesses_{year}.json").read_text(encoding="utf-8"))
    searches = pd.read_parquet(OUT / "search_termination.parquet")
    fig, axes = plt.subplots(2, 2, figsize=(15, 13), layout="constrained")
    samples = []
    for ax, point_id in zip(axes.flat, ["17676", "36120", "46121", "46817"]):
        group = routes.loc[routes.year.eq(year) & routes.count_point_id.eq(point_id)]
        chosen = []
        for limit in [12, 120]:
            subset = group.loc[group.path_limit.eq(limit)]
            chosen.append(subset.sort_values(["qualified_candidate", "pair_evidence_at_30m", "length_error_m", "route_id"], ascending=[False, False, True, True]).iloc[0])
        pair, point = endpoints.loc[endpoints.count_point_id.eq(point_id)], points.loc[point_id]
        minx, miny, maxx, maxy = shapely.total_bounds([r.geometry for r in chosen] + pair.geometry.tolist())
        half = max(100, .62 * max(maxx - minx, maxy - miny))
        cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
        extent = box(cx - half, cy - half, cx + half, cy + half)
        roads.iloc[roads.sindex.query(extent, predicate="intersects")].plot(ax=ax, color="#d1d5db", linewidth=.7)
        local = boundaries.iloc[boundaries.sindex.query(extent, predicate="intersects")]
        clipped = local.geometry.boundary.intersection(extent)
        if not clipped.empty and not clipped.is_empty.all():
            gpd.GeoSeries(clipped.loc[~clipped.is_empty], crs=27700).plot(ax=ax, color="#f97316", linestyle=":", linewidth=1.5)
        gpd.GeoSeries([chosen[1].geometry], crs=27700).plot(ax=ax, color="#9333ea", linewidth=4, alpha=.7)
        gpd.GeoSeries([chosen[0].geometry], crs=27700).plot(ax=ax, color="#0284c7", linewidth=1.8, linestyle="--")
        pair.plot(ax=ax, color="#eab308", marker="s", markersize=60, zorder=6)
        ax.scatter(point.geometry.x, point.geometry.y, color="#111827", s=35, zorder=7)
        ids = {w["osm_node_id"] for row in witnesses if row["count_point_id"] == point_id for w in row["witnesses"]}
        selected = nodes.loc[nodes.index.isin(ids)]
        if not selected.empty:
            selected.plot(ax=ax, color="#16a34a", marker="*", markersize=70, zorder=8)
        ending = searches.loc[searches.year.eq(year) & searches.count_point_id.eq(point_id) & searches.path_limit.eq(120)].iloc[0]
        flags = [bool(r.qualified_candidate and r.pair_evidence_at_30m) for r in chosen]
        ax.set_title(f"{point.road_name} / CP {point_id}: same-route 30m pair {flags[0]} -> {flags[1]}\n"
                     f"{point.start_junction_road_name} -> {point.end_junction_road_name}\n120-cap termination: {ending.reason}", fontsize=10)
        ax.set_xlim(cx - half, cx + half)
        ax.set_ylim(cy - half, cy + half)
        ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=4)
        samples.append({"year": year, "count_point_id": point_id, "route_at_12": chosen[0].route_id, "route_at_120": chosen[1].route_id,
                        "qualified_pair_30m_at_12": flags[0], "qualified_pair_30m_at_120": flags[1], "termination": ending.reason})
    fig.suptitle("Targeted path search: same roads and 30m endpoint snaps; no baseline promotion", fontsize=14)
    fig.legend(handles=[Line2D([0], [0], color="#0284c7", linestyle="--", label="Selected at cap 12"),
                        Line2D([0], [0], color="#9333ea", linewidth=4, label="Selected at cap 120"),
                        Line2D([0], [0], color="#eab308", marker="s", linestyle="", label="Official endpoint"),
                        Line2D([0], [0], color="#16a34a", marker="*", linestyle="", label="Nearby raw descriptor witness (not necessarily reached)"),
                        Line2D([0], [0], color="#f97316", linestyle=":", label="ONS Dec 2024 district boundary"),
                        Line2D([0], [0], color="#111827", marker="o", linestyle="", label="AADF count point")],
               loc="outside lower center", ncol=2, frameon=False)
    fig.savefig(REPORTS / "targeted_route_search_2025.png", dpi=150)
    plt.close(fig)
    pd.DataFrame(samples).to_csv(REPORTS / "targeted_route_search_2025.csv", index=False, encoding="utf-8-sig")
    print("TARGETED SEARCH REVIEW COMPLETED: four diagnostic cases, not an accuracy sample", flush=True)


if __name__ == "__main__":
    main()
