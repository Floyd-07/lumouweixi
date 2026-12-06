"""生成真实链路候选复核图与确定性样例表，帮助检查路径而非宣称预测效果。"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import matplotlib
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import box

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/major_road_routes_v1"


def main():
    year = 2025
    review = pd.read_parquet(OUT / f"link_route_review_{year}.parquet")
    routes = gpd.read_parquet(OUT / f"route_candidates_{year}.parquet")
    points = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet")
    endpoints = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    combined = points.merge(review[["count_point_id", "status", "passing_candidate_count"]], on="count_point_id", validate="one_to_one")
    chosen, seen = [], set()

    def take(frame, label, n=1):
        for row in frame.itertuples(index=False):
            if row.count_point_id in seen:
                continue
            chosen.append({"count_point_id": row.count_point_id, "sample_reason": label,
                           "status": row.status, "passing_candidate_count": int(row.passing_candidate_count)})
            seen.add(row.count_point_id)
            n -= 1
            if n == 0:
                break

    passing = combined.loc[combined.passing_candidate_count.gt(0)]
    take(passing.sort_values(["point_to_endpoint_chord_m", "count_point_id"], ascending=[False, True]), "Point far from official chord")
    take(passing.loc[passing.passing_candidate_count.eq(1)].sort_values("count_point_id"), "One candidate found (not uniqueness)")
    take(passing.loc[passing.passing_candidate_count.gt(1)].sort_values("count_point_id"), "Multiple candidates / endpoint variants", 2)
    for status, label in [("route_geometry_review", "Connected; point or length needs review"),
                          ("no_route_found_within_search", "No route found within constraints"),
                          ("endpoint_candidates_missing", "Endpoint candidate missing")]:
        take(combined.loc[combined.status.eq(status)].sort_values("count_point_id"), label)
    take(passing.sort_values("count_point_id"), "Additional passing candidate", 8 - len(chosen))
    samples = pd.DataFrame(chosen).merge(
        points.drop(columns=["geometry", "link_geometry"]), on="count_point_id", validate="one_to_one")
    sample_path = ROOT / "reports/major_road_route_review_2025.csv"
    samples.to_csv(sample_path, index=False, encoding="utf-8-sig")
    fig, axes = plt.subplots(2, 4, figsize=(20, 10), layout="constrained")
    for ax, sample in zip(axes.flat, chosen):
        cp = sample["count_point_id"]
        point = points.loc[points.count_point_id.eq(cp)].iloc[0]
        pair = endpoints.loc[endpoints.count_point_id.eq(cp)]
        candidates = routes.loc[routes.count_point_id.eq(cp)].sort_values("review_rank")
        passing_rows = candidates.loc[candidates.candidate_passes_geometric_checks]
        shown = passing_rows.head(2) if not passing_rows.empty else candidates.head(2)
        pieces = [point.geometry, point.link_geometry, *pair.geometry.tolist(), *shown.geometry.tolist()]
        bounds = shapely.total_bounds([piece for piece in pieces if piece is not None])
        minx, miny, maxx, maxy = bounds
        half_span = max(75, 0.6 * max(maxx - minx, maxy - miny))
        center_x, center_y = (minx + maxx) / 2, (miny + maxy) / 2
        extent = box(center_x - half_span, center_y - half_span, center_x + half_span, center_y + half_span)
        local = roads.iloc[roads.sindex.query(extent, predicate="intersects")]
        if not local.empty:
            local.plot(ax=ax, color="#cbd5e1", linewidth=0.8, zorder=1)
        gpd.GeoSeries([point.link_geometry], crs=27700).plot(ax=ax, color="#ef4444", linestyle="--", linewidth=1.8, zorder=2)
        for rank, route in enumerate(shown.itertuples(index=False)):
            gpd.GeoSeries([route.geometry], crs=27700).plot(ax=ax, color=["#2563eb", "#a855f7"][rank],
                                                          linewidth=2.5 if rank == 0 else 1.7, alpha=0.85, zorder=3 + rank)
        pair.plot(ax=ax, color="#f59e0b", edgecolor="#92400e", markersize=36, marker="s", zorder=5)
        ax.scatter([point.geometry.x], [point.geometry.y], s=40, c="#111827", marker="o", zorder=6)
        detail = f"{point.road_name} / CP {cp} / {point.reported_link_length_m:.0f}m reported"
        if not shown.empty:
            best = shown.iloc[0]
            detail += f"\nrank {int(best.review_rank)}: {best.length_m:.0f}m; point gap {best.count_point_distance_m:.1f}m"
        ax.set_title(sample["sample_reason"] + "\n" + detail, fontsize=9)
        ax.set_xlim(center_x - half_span, center_x + half_span)
        ax.set_ylim(center_y - half_span, center_y + half_span)
        ax.set_aspect("equal")
        ax.tick_params(labelsize=7)
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=4)
    for ax in np.ravel(axes)[len(chosen):]:
        ax.set_visible(False)
    fig.legend(handles=[Line2D([0], [0], color="#ef4444", linestyle="--", label="Official endpoint chord"),
                        Line2D([0], [0], color="#2563eb", label="Candidate for review"),
                        Line2D([0], [0], color="#a855f7", label="Second candidate (may overlap)"),
                        Line2D([0], [0], marker="s", linestyle="", color="#f59e0b", label="Official endpoints"),
                        Line2D([0], [0], marker="o", linestyle="", color="#111827", label="Annual count point")],
               loc="outside lower center", ncol=5, frameon=False)
    fig.suptitle("2025 DfT links and OSM route candidates — deterministic review examples, not validated exposure", fontsize=14)
    image_path = ROOT / "reports/major_road_route_review_2025.png"
    fig.savefig(image_path, dpi=160)
    plt.close(fig)
    (ROOT / "reports/major-road-route-review.json").write_text(json.dumps(
        {"year": year, "sample_count": len(chosen), "samples": chosen,
         "image": image_path.relative_to(ROOT).as_posix(), "selection_is_accuracy_estimate": False}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"ROUTE REVIEW EXAMPLES COMPLETED: {len(chosen)} examples", flush=True)


if __name__ == "__main__":
    main()
