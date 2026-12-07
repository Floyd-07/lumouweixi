"""导出短环岛连接实验的四类真实样例，比较位置/长度与方向检查结果。"""

from __future__ import annotations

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


def main():
    year = 2025
    experiment = ROOT / "data/processed/short_roundabout_experiment_v1"
    review = pd.read_parquet(experiment / f"experimental_link_review_{year}.parquet")
    routes = gpd.read_parquet(experiment / f"experimental_routes_{year}.parquet")
    intervals = pd.read_parquet(experiment / f"experimental_source_intervals_{year}.parquet")
    original = pd.read_parquet(ROOT / f"data/processed/route_source_evidence_v1/connector_original_tag_audit_{year}.parquet")
    review = review.merge(original[["count_point_id", "missing_reference_length_m"]], on="count_point_id", validate="one_to_one")
    points = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet")
    endpoints = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
    connectors = gpd.read_parquet(ROOT / f"data/processed/major_road_diagnostics_v1/missing_reference_connector_edges_{year}.parquet")
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    compatible = review.loc[review.geometric_and_edge_direction_compatible_count.gt(0)]
    cases = [(compatible.sort_values(["missing_reference_length_m", "count_point_id"]).iloc[0], "Short connector; geometry and edge directions pass"),
             (compatible.sort_values(["missing_reference_length_m", "count_point_id"], ascending=[False, True]).iloc[0], "Longer bounded connector; checks pass"),
             (review.loc[review.geometric_passing_candidate_count.gt(0) & review.geometric_and_edge_direction_compatible_count.eq(0)].sort_values("count_point_id").iloc[0], "Geometry passes; edge directions still conflict"),
             (review.loc[review.geometric_passing_candidate_count.eq(0)].sort_values("count_point_id").iloc[0], "Connected experimentally; geometry checks fail")]
    fig, axes = plt.subplots(2, 2, figsize=(14, 14), layout="constrained")
    samples = []
    for ax, (record, label) in zip(axes.flat, cases):
        cp = record.count_point_id
        point = points.loc[points.count_point_id.eq(cp)].iloc[0]
        candidate = routes.loc[routes.count_point_id.eq(cp)].copy()
        candidate["direction_ok"] = candidate.osm_edge_direction_status.isin(["both_orders", "source_first_to_last_only", "source_last_to_first_only"])
        route = candidate.sort_values(["candidate_passes_geometric_checks", "direction_ok", "length_error_m", "route_id"], ascending=[False, False, True, True]).iloc[0]
        pair = endpoints.loc[endpoints.count_point_id.eq(cp)]
        selected_ids = set(intervals.loc[intervals.route_id.eq(route.route_id) & intervals.experimental_connector, "physical_edge_id"])
        selected = connectors.loc[connectors.physical_edge_id.isin(selected_ids)]
        minx, miny, maxx, maxy = shapely.total_bounds([point.geometry, point.link_geometry, route.geometry, *pair.geometry.tolist()])
        half = max(80, .6 * max(maxx - minx, maxy - miny))
        cx, cy = (maxx + minx) / 2, (maxy + miny) / 2
        nearby = roads.iloc[roads.sindex.query(box(cx - half, cy - half, cx + half, cy + half), predicate="intersects")]
        nearby.plot(ax=ax, color="#cbd5e1", linewidth=.8)
        gpd.GeoSeries([point.link_geometry], crs=27700).plot(ax=ax, color="#94a3b8", linestyle="--", linewidth=1.5)
        gpd.GeoSeries([route.geometry], crs=27700).plot(ax=ax, color="#2563eb", linewidth=2.2)
        selected.plot(ax=ax, color="#f97316", linewidth=3)
        selected.geometry.interpolate(.5, normalized=True).plot(ax=ax, color="#f97316", marker="D", markersize=30, zorder=6)
        pair.plot(ax=ax, color="#eab308", marker="s", markersize=34, zorder=5)
        ax.scatter([point.geometry.x], [point.geometry.y], s=40, c="#111827", zorder=7)
        ax.set_title(label + f"\n{point.road_name} / CP {cp}; missing-ref interval {route.experimental_missing_reference_length_m:.1f}m"
                     + f"\nroute {route.length_m:.0f}m vs reported {route.reported_length_m:.0f}m; point gap {route.count_point_distance_m:.1f}m", fontsize=10)
        ax.set_xlim(cx - half, cx + half)
        ax.set_ylim(cy - half, cy + half)
        ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=4)
        samples.append({"count_point_id": cp, "sample_reason": label, "route_id": route.route_id,
                        "experimental_missing_reference_length_m": route.experimental_missing_reference_length_m,
                        "candidate_passes_geometric_checks": bool(route.candidate_passes_geometric_checks),
                        "osm_edge_direction_status": route.osm_edge_direction_status,
                        "turn_restrictions_validated": False, "baseline_candidate_promoted": False})
    fig.legend(handles=[Line2D([0], [0], color="#2563eb", label="Experimental route"),
                        Line2D([0], [0], color="#f97316", marker="D", label="Original unnumbered source edge"),
                        Line2D([0], [0], color="#94a3b8", linestyle="--", label="Official chord"),
                        Line2D([0], [0], color="#eab308", marker="s", linestyle="", label="Official endpoints")],
               loc="outside lower center", ncol=4, frameon=False)
    fig.suptitle("2025 short roundabout connector experiment — turn restrictions unresolved; baseline unchanged", fontsize=14)
    fig.savefig(ROOT / "reports/short_roundabout_experiment_2025.png", dpi=160)
    plt.close(fig)
    pd.DataFrame(samples).to_csv(ROOT / "reports/short_roundabout_experiment_2025.csv", index=False, encoding="utf-8-sig")
    (ROOT / "reports/short-roundabout-review.json").write_text(json.dumps({"year": year, "samples": samples,
        "sample_selection_is_accuracy_estimate": False}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SHORT ROUNDABOUT EXPERIMENT REVIEW COMPLETED: four cases")


if __name__ == "__main__":
    main()
