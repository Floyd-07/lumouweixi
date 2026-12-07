"""汇总逐链路转弯核查并绘制可复核的支持、未知和禁转样例。"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import matplotlib
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import Point, box

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/experimental_turn_audit_v1"


def summarize_links(findings):
    rows = []
    for point_id, group in findings.groupby("count_point_id", sort=True):
        geometric = group.loc[group.candidate_passes_geometric_checks]
        accepted_status = "no_conflict_in_supported_static_checks"
        clean = geometric.combined_edge_and_static_turn_status.eq(accepted_status)
        unknown = geometric.combined_edge_and_static_turn_status.eq("unresolved")
        rows.append({"count_point_id": point_id, "year": int(group.year.iloc[0]),
                     "experimental_candidate_count": len(group), "geometric_passing_count": len(geometric),
                     "supported_static_no_conflict_candidate_count": int(clean.sum()),
                     "unresolved_candidate_count": int(unknown.sum()),
                     "status": "supported_static_checks_no_conflict_found" if clean.any() else
                     "unresolved_turn_relations" if unknown.any() else "no_geometric_passing_candidate" if geometric.empty else
                     "no_direction_and_supported_turn_compatible_candidate",
                     "full_turn_legality_verified": False, "baseline_candidate_promoted": False})
    return pd.DataFrame(rows)


def main():
    summaries = []
    for year in [2024, 2025]:
        findings = pd.read_parquet(OUT / f"experimental_turn_findings_{year}.parquet")
        links = summarize_links(findings)
        links.to_parquet(OUT / f"link_turn_review_{year}.parquet", index=False)
        links.to_csv(OUT / f"link_turn_review_{year}.csv", index=False, encoding="utf-8-sig")
        summaries.append({"year": year, "status_counts": links.status.value_counts().to_dict()})
    year = 2025
    findings = pd.read_parquet(OUT / f"experimental_turn_findings_{year}.parquet")
    routes = gpd.read_parquet(ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_routes_{year}.parquet")
    table = findings.merge(routes[["route_id", "geometry", "length_m", "reported_length_m", "count_point_distance_m"]], on="route_id", validate="one_to_one")
    details = {row["route_id"]: row for row in json.loads((OUT / f"turn_relation_details_{year}.json").read_text(encoding="utf-8"))}
    raw = json.loads((OUT / "original_experimental_way_restrictions.json").read_text(encoding="utf-8"))
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    xy = {row["node_id"]: Point(*projection.transform(row["longitude"], row["latitude"])) for row in raw["node_locations_wgs84"]}
    restrictions = {row["relation_id"]: row for row in raw["restrictions"]}
    conditions = [(table.combined_edge_and_static_turn_status.eq("no_conflict_in_supported_static_checks") & table.candidate_passes_geometric_checks,
                   "No conflict in supported static checks"),
                  (table.combined_edge_and_static_turn_status.eq("unresolved") & table.candidate_passes_geometric_checks,
                   "Via-way or complex restriction unresolved"),
                  (table.combined_edge_and_static_turn_status.eq("supported_static_restriction_conflict"),
                   "Explicit forbidden turn (also geometry failed)"),
                  (table.combined_edge_and_static_turn_status.eq("edge_direction_incompatible_or_unknown") & table.candidate_passes_geometric_checks,
                   "Edge directions incompatible before turn checks")]
    chosen, used = [], set()
    for mask, label in conditions:
        subset = table.loc[mask & ~table.count_point_id.isin(used)].sort_values(["count_point_id", "route_id"])
        if subset.empty:
            continue
        row = subset.iloc[0]
        used.add(row.count_point_id)
        chosen.append((row, label))
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    points = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet").set_index("count_point_id")
    endpoints = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
    fig, axes = plt.subplots(2, 2, figsize=(14, 14), layout="constrained")
    samples = []
    for ax, (row, label) in zip(axes.flat, chosen):
        point = points.loc[row.count_point_id]
        pair = endpoints.loc[endpoints.count_point_id.eq(row.count_point_id)]
        detail = details[row.route_id]
        issues = [finding for order in ["forward", "reverse"] for finding in detail[order]["findings"]
                  if finding["status"] in {"unresolved", "violates_supported_static_restriction"}]
        marker_ids = set()
        for finding in issues:
            marker_ids.update(turn["via_node_id"] for turn in finding.get("turns", []))
            if finding["status"] == "unresolved":
                marker_ids.update(member["ref"] for member in restrictions[finding["relation_id"]]["members"]
                                  if member["type"] == "n" and member["role"] == "via")
        markers = [xy[key] for key in sorted(marker_ids) if key in xy]
        minx, miny, maxx, maxy = shapely.total_bounds([row.geometry, point.geometry, *pair.geometry.tolist(), *markers])
        half = max(80, .6 * max(maxx - minx, maxy - miny))
        cx, cy = (maxx + minx) / 2, (maxy + miny) / 2
        nearby = roads.iloc[roads.sindex.query(box(cx - half, cy - half, cx + half, cy + half), predicate="intersects")]
        nearby.plot(ax=ax, color="#cbd5e1", linewidth=.8)
        color = "#dc2626" if row.combined_edge_and_static_turn_status == "supported_static_restriction_conflict" else "#2563eb"
        gpd.GeoSeries([row.geometry], crs=27700).plot(ax=ax, color=color, linewidth=2.2)
        pair.plot(ax=ax, color="#eab308", marker="s", markersize=36, zorder=5)
        ax.scatter([point.geometry.x], [point.geometry.y], c="#111827", s=36, zorder=6)
        if markers:
            gpd.GeoSeries(markers, crs=27700).plot(ax=ax, color="#dc2626", marker="X", markersize=100, zorder=7)
        rel_ids = sorted({finding["relation_id"] for finding in issues})
        subtitle = f"{point.road_name} / CP {row.count_point_id}; {row.length_m:.0f}m vs {row.reported_length_m:.0f}m reported"
        subtitle += f"\nraw node chain resolved; relation IDs: {', '.join(map(str, rel_ids)) if rel_ids else 'none triggered in supported checks'}"
        ax.set_title(label + "\n" + subtitle, fontsize=10)
        ax.set_xlim(cx - half, cx + half)
        ax.set_ylim(cy - half, cy + half)
        ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=4)
        samples.append({"count_point_id": row.count_point_id, "route_id": row.route_id, "reason": label,
                        "relation_ids_json": json.dumps(rel_ids), "geometry_passes": bool(row.candidate_passes_geometric_checks),
                        "static_turn_status": row.combined_edge_and_static_turn_status,
                        "full_turn_legality_verified": False})
    for ax in list(axes.flat)[len(chosen):]:
        ax.set_visible(False)
    fig.legend(handles=[Line2D([0], [0], color="#2563eb", label="Experimental route"),
                        Line2D([0], [0], color="#dc2626", marker="X", label="Explicit conflict / via node"),
                        Line2D([0], [0], color="#eab308", marker="s", linestyle="", label="Official endpoints")],
               loc="outside lower center", ncol=3, frameon=False)
    fig.suptitle("2025 experimental turn audit — limited static evidence; full turn legality remains unverified", fontsize=14)
    image_path = ROOT / "reports/experimental_turn_review_2025.png"
    fig.savefig(image_path, dpi=160)
    plt.close(fig)
    pd.DataFrame(samples).to_csv(ROOT / "reports/experimental_turn_review_2025.csv", index=False, encoding="utf-8-sig")
    (ROOT / "reports/experimental-turn-review.json").write_text(json.dumps(
        {"year": year, "samples": samples, "sample_selection_is_accuracy_estimate": False,
         "link_summary": summaries}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summaries, ensure_ascii=False), flush=True)
    print(f"EXPERIMENTAL TURN REVIEW COMPLETED: {len(samples)} cases")


if __name__ == "__main__":
    main()
