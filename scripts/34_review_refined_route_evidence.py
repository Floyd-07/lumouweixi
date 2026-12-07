"""汇总实验链路剩余缺口，导出逐链路复核清单及多段限制/实际端点证据图。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import geopandas as gpd
import matplotlib
import pandas as pd
from pyproj import Transformer
from shapely.geometry import Point, box

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/via_way_endpoint_audit_v1"


def review_priority(link, named_status):
    if link["refined_static_no_conflict_candidates"] == 0:
        return "geometry_direction_or_turn_evidence_incomplete"
    if link["refined_candidates_with_both_actual_junction_witnesses"] > 0:
        return "both_path_junction_witnesses_found_still_manual_review"
    if named_status == "named_refs_not_discriminating":
        return "street_name_or_numeric_junction_evidence_needed"
    if named_status == "no_complete_reference_pair":
        return "official_endpoint_reference_pair_not_confirmed"
    return "nearby_junction_witnesses_not_on_same_qualified_path"


def file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    audit = json.loads((OUT / "audit.json").read_text(encoding="utf-8"))
    source_folder = ROOT / "data/processed/route_source_evidence_v1"
    turn_folder = ROOT / "data/processed/experimental_turn_audit_v1"
    if file_sha(source_folder / "audit.json") != audit["source_junction_audit_sha256"]:
        raise ValueError("Source junction evidence changed")
    if file_sha(turn_folder / "audit.json") != audit["previous_turn_audit_sha256"]:
        raise ValueError("Previous turn evidence changed")
    summaries, input_hashes = [], {}
    for year in audit["config"]["years"]:
        named_path = source_folder / f"link_junction_reference_audit_{year}.parquet"
        links_path = OUT / f"link_refined_review_{year}.parquet"
        points_path = ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet"
        named = pd.read_parquet(named_path)
        points = gpd.read_parquet(points_path)
        links = pd.read_parquet(links_path).merge(named[["count_point_id", "year", "junction_reference_status"]],
                                                on=["count_point_id", "year"], validate="one_to_one")
        links = links.merge(points[["count_point_id", "road_name", "start_junction_road_name", "end_junction_road_name",
                                     "reported_link_length_m", "estimation_method"]], on="count_point_id", validate="one_to_one")
        links["next_review_reason"] = links.apply(lambda row: review_priority(row, row.junction_reference_status), axis=1)
        links["historical_aadf_availability_verified"] = False
        links["manual_review_completed"] = False
        links.to_parquet(OUT / f"team_link_review_{year}.parquet", index=False)
        links.to_csv(OUT / f"team_link_review_{year}.csv", index=False, encoding="utf-8-sig")
        input_hashes[str(year)] = {"named_junctions": file_sha(named_path), "refined_link_review": file_sha(links_path),
                                   "annual_points": file_sha(points_path)}
        summaries.append({"year": year, "review_links": len(links), "next_review_counts": links.next_review_reason.value_counts().to_dict()})
    year = 2025
    refined = pd.read_parquet(OUT / f"route_refined_findings_{year}.parquet")
    routes = gpd.read_parquet(ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_routes_{year}.parquet")
    points = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet").set_index("count_point_id")
    endpoints = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
    witnesses = pd.read_parquet(OUT / f"actual_path_junction_witnesses_{year}.parquet")
    raw = json.loads((turn_folder / "original_experimental_way_restrictions.json").read_text(encoding="utf-8"))
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    xy = {row["node_id"]: Point(*projection.transform(row["longitude"], row["latitude"])) for row in raw["node_locations_wgs84"]}
    details = {row["route_id"]: row for row in json.loads((OUT / f"via_way_findings_details_{year}.json").read_text(encoding="utf-8"))}
    physical = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    cases = [("36120", "Restricted U-turn sequence not entered", True), ("36803", "Second restricted sequence not entered", True),
             ("27674", "Both named junction witnesses on actual path", False), ("38815", "Both endpoint witnesses inside clipped intervals", False)]
    fig, axes = plt.subplots(2, 2, figsize=(14, 14), layout="constrained")
    samples = []
    for ax, (point_id, title, formerly_unresolved) in zip(axes.flat, cases):
        selected = refined.loc[refined.count_point_id.eq(point_id) & refined.candidate_passes_geometric_checks &
                               refined.combined_edge_and_static_turn_status.eq("no_conflict_in_supported_static_checks")]
        selected = selected.loc[selected.previous_combined_status.eq("unresolved")] if formerly_unresolved else selected.loc[selected.endpoint_pair_has_actual_path_witnesses]
        result = selected.sort_values("route_id").iloc[0]
        route = routes.loc[routes.route_id.eq(result.route_id)].iloc[0]
        point, pair = points.loc[point_id], endpoints.loc[endpoints.count_point_id.eq(point_id)]
        near = witnesses.loc[witnesses.route_id.eq(result.route_id)]
        rels = []
        for order in ["forward", "reverse"]:
            rels.extend(f for f in details[result.route_id][order]["findings"] if f.get("reason") == "restricted_via_way_sequence_not_entered")
        rel_ids = sorted({r["relation_id"] for r in rels})
        shared_nodes = {key for relation in rels for key in relation.get("member_shared_node_ids", [])}
        markers = [xy[key] for key in sorted(shared_nodes) if key in xy]
        minx, miny, maxx, maxy = route.geometry.bounds
        half = max(80, .6 * max(maxx - minx, maxy - miny))
        cx, cy = (maxx + minx) / 2, (maxy + miny) / 2
        local = physical.iloc[physical.sindex.query(box(cx - half, cy - half, cx + half, cy + half), predicate="intersects")]
        local.plot(ax=ax, color="#cbd5e1", linewidth=.8)
        gpd.GeoSeries([route.geometry], crs=27700).plot(ax=ax, color="#2563eb", linewidth=2.2)
        pair.plot(ax=ax, color="#eab308", marker="s", markersize=36, zorder=5)
        ax.scatter([point.geometry.x], [point.geometry.y], c="#111827", s=35, zorder=6)
        if markers:
            gpd.GeoSeries(markers, crs=27700).plot(ax=ax, color="#f97316", marker="X", markersize=80, zorder=7)
        if not near.empty:
            marker_points = [xy[int(key)] for key in near.osm_node_id if int(key) in xy]
            if marker_points:
                gpd.GeoSeries(marker_points, crs=27700).plot(ax=ax, color="#16a34a", marker="*", markersize=110, zorder=8)
        subtitle = f"{point.road_name} / CP {point_id}; {route.length_m:.0f}m vs {route.reported_length_m:.0f}m"
        subtitle += f"\nrelation IDs {','.join(map(str, rel_ids))}" if rel_ids else f"\nactual witness rows {len(near)}; endpoint order remains unfinalized"
        ax.set_title(title + "\n" + subtitle, fontsize=10)
        ax.set_xlim(cx - half, cx + half)
        ax.set_ylim(cy - half, cy + half)
        ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=4)
        samples.append({"count_point_id": point_id, "route_id": result.route_id, "reason": title,
                        "related_relation_ids_json": json.dumps(rel_ids), "actual_path_witness_rows": len(near),
                        "full_turn_legality_verified": False, "baseline_candidate_promoted": False})
    fig.legend(handles=[Line2D([0], [0], color="#2563eb", label="Experimental route"),
                        Line2D([0], [0], color="#f97316", marker="X", linestyle="", label="Restricted-sequence boundary node"),
                        Line2D([0], [0], color="#16a34a", marker="*", linestyle="", label="Actual path junction witness"),
                        Line2D([0], [0], color="#eab308", marker="s", linestyle="", label="Official endpoint")],
               loc="outside lower center", ncol=4, frameon=False)
    fig.suptitle("2025 refined route evidence — via-way sequence and actual endpoint nodes; baseline unchanged", fontsize=14)
    fig.savefig(ROOT / "reports/refined_route_evidence_2025.png", dpi=160)
    plt.close(fig)
    pd.DataFrame(samples).to_csv(ROOT / "reports/refined_route_evidence_2025.csv", index=False, encoding="utf-8-sig")
    review_manifest = {"refined_audit_sha256": file_sha(OUT / "audit.json"), "input_sha256": input_hashes,
                       "years": summaries, "samples": samples, "baseline_promotions": 0}
    (OUT / "review_manifest.json").write_text(json.dumps(review_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 实验链路剩余复核清单", "", "25条实验链路逐条导出道路编号、官方起终路口文字、长度、候选检查数量与下一步证据缺口；不是人工复核已完成或最终赋值名单。", ""]
    for summary in summaries:
        lines.append(f"- {summary['year']}：`{json.dumps(summary['next_review_counts'], ensure_ascii=False)}`")
    lines += ["", "20→22条在支持静态检查范围内未发现冲突，来自原先两条via-way关系经原始成员和实际顺序确认未被驶入；不是移除规则或宣称实际无管制。",
              "当前只有CP27674和38815有同一合格候选实际到达两个命名路口编号见证节点，且沿路径各距端点≤30米。该项仍不解决候选唯一性、历史有效性、交通量口径和全车辆转弯规则。",
              "其余记录按缺口保留：普通街名/数字路口需名称证据、缺完整编号对需位置及来源核查、有附近节点但不在同一合格路径需路径端点核查、几何/方向失败需继续排查。没有以模糊匹配或单纯放宽距离填补。",
              "", "清单：`data/processed/via_way_endpoint_audit_v1/team_link_review_{year}.csv`；四例图：`reports/refined_route_evidence_2025.png`。",
              "复现：`.venv/Scripts/python.exe scripts/34_review_refined_route_evidence.py`（先完成33）。所有实验保持未采纳、完整合法性与人工复核未完成。", ""]
    (ROOT / "docs/refined_route_review.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(summaries, ensure_ascii=False), flush=True)
    print("REFINED ROUTE REVIEW COMPLETED (manual review remains open)")


if __name__ == "__main__":
    main()
