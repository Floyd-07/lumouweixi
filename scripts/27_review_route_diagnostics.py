"""绘制方向冲突和缺编号连接线索的复核样例，保留原始判定。"""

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
OUT = ROOT / "data/processed/major_road_diagnostics_v1"


def main():
    year = 2025
    directions = pd.read_parquet(OUT / f"route_direction_evidence_{year}.parquet")
    failures = pd.read_parquet(OUT / f"failed_link_diagnosis_{year}.parquet")
    ambiguity = pd.read_parquet(OUT / f"link_ambiguity_review_{year}.parquet")
    connectors = gpd.read_parquet(OUT / f"missing_reference_connector_edges_{year}.parquet")
    routes = gpd.read_parquet(ROOT / f"data/processed/major_road_routes_v1/route_candidates_{year}.parquet")
    points = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet")
    endpoints = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    chosen, used = [], set()

    def pick(frame, label, route=False):
        for row in frame.itertuples(index=False):
            if row.count_point_id not in used:
                chosen.append({"count_point_id": row.count_point_id, "reason": label,
                               "route_id": row.route_id if route else None})
                used.add(row.count_point_id)
                break

    passing = directions.loc[directions.candidate_passes_geometric_checks]
    pick(passing.loc[passing.osm_edge_direction_status.eq("neither_order")].sort_values(
        ["count_point_id", "review_rank"]), "Geometry passes; edge directions conflict", True)
    missing = failures.loc[failures.connector_status.eq("path_using_missing_reference_edges")]
    pick(missing.sort_values(["missing_reference_length_m", "count_point_id"]), "Missing road reference: short connector clue")
    pick(missing.sort_values(["missing_reference_length_m", "count_point_id"], ascending=[False, True]), "Missing road reference: long connector clue")
    pick(failures.loc[failures.both_ends_have_same_ref_within_50m.eq(True)].sort_values("count_point_id"), "Endpoint 30-50m sensitivity only")
    pick(ambiguity.loc[ambiguity.passing_candidate_count.gt(1)].sort_values(
        ["core_to_union_fraction", "count_point_id"], ascending=[False, True]), "High overlap among enumerated candidates")
    pick(ambiguity.sort_values(["core_to_union_fraction", "count_point_id"]), "Low overlap among enumerated candidates")
    if len(chosen) != 6:
        raise ValueError("Not enough distinct examples for the planned six-case review")
    fig, axes = plt.subplots(2, 3, figsize=(18, 12), layout="constrained")
    metadata = []
    for ax, sample in zip(axes.flat, chosen):
        cp = sample["count_point_id"]
        point = points.loc[points.count_point_id.eq(cp)].iloc[0]
        pair = endpoints.loc[endpoints.count_point_id.eq(cp)]
        selected = routes.loc[routes.route_id.eq(sample["route_id"])] if sample["route_id"] else routes.loc[
            routes.count_point_id.eq(cp) & routes.candidate_passes_geometric_checks].sort_values("review_rank").head(2)
        failed = failures.loc[failures.count_point_id.eq(cp)]
        missing_ids = []
        if not failed.empty and pd.notna(failed.iloc[0].get("missing_reference_edge_ids_json")):
            missing_ids = json.loads(failed.iloc[0].missing_reference_edge_ids_json)
        clues = connectors.loc[connectors.physical_edge_id.isin(missing_ids)]
        pieces = [point.geometry, point.link_geometry, *pair.geometry.tolist(), *selected.geometry.tolist(), *clues.geometry.tolist()]
        minx, miny, maxx, maxy = shapely.total_bounds(pieces)
        half = max(80, .6 * max(maxx - minx, maxy - miny))
        cx, cy = (maxx + minx) / 2, (maxy + miny) / 2
        extent = box(cx - half, cy - half, cx + half, cy + half)
        nearby = roads.iloc[roads.sindex.query(extent, predicate="intersects")]
        nearby.plot(ax=ax, color="#cbd5e1", linewidth=.8)
        gpd.GeoSeries([point.link_geometry], crs=27700).plot(ax=ax, color="#94a3b8", linestyle="--", linewidth=1.5)
        if not selected.empty:
            for index, (_, route) in enumerate(selected.iterrows()):
                gpd.GeoSeries([route.geometry], crs=27700).plot(
                    ax=ax, color="#dc2626" if sample["route_id"] else ["#2563eb", "#a855f7"][index], linewidth=2.2)
        if not clues.empty:
            clues.plot(ax=ax, color="#f97316", linewidth=3)
            short = clues.loc[clues.length.lt(10)]
            if not short.empty:
                short.geometry.interpolate(.5, normalized=True).plot(ax=ax, color="#f97316", marker="D", markersize=45, zorder=7)
        pair.plot(ax=ax, color="#eab308", markersize=36, marker="s", zorder=5)
        ax.scatter([point.geometry.x], [point.geometry.y], s=40, c="#111827", zorder=6)
        detail = f"{point.road_name} / CP {cp} / {point.reported_link_length_m:.0f}m reported"
        match = ambiguity.loc[ambiguity.count_point_id.eq(cp)]
        if not match.empty:
            detail += f"\ncore/union {match.iloc[0].core_to_union_fraction:.1%}; {int(match.iloc[0].passing_candidate_count)} enumerated passing candidates"
        if missing_ids:
            detail += f"\nmissing-ref source length {failed.iloc[0].missing_reference_length_m:.1f}m (not promoted)"
        ax.set_title(sample["reason"] + "\n" + detail, fontsize=10)
        ax.set_xlim(cx - half, cx + half)
        ax.set_ylim(cy - half, cy + half)
        ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=4)
        ax.tick_params(labelsize=8)
        metadata.append({**sample, "year": year, "road_name": point.road_name,
                         "missing_reference_edge_ids_json": json.dumps(missing_ids),
                         "exposure_assignment_finalized": False})
    fig.legend(handles=[Line2D([0], [0], color="#2563eb", label="Candidate for review"),
                        Line2D([0], [0], color="#dc2626", label="Direction-conflicting candidate"),
                        Line2D([0], [0], color="#f97316", label="Missing-reference edge clue"),
                        Line2D([0], [0], color="#94a3b8", linestyle="--", label="Official chord"),
                        Line2D([0], [0], marker="s", linestyle="", color="#eab308", label="Official endpoints")],
               loc="outside lower center", ncol=5, frameon=False)
    fig.suptitle("2025 route diagnostics: direction evidence, missing references and endpoint sensitivity — no automatic acceptance", fontsize=14)
    image_path = ROOT / "reports/route_diagnostic_review_2025.png"
    fig.savefig(image_path, dpi=160)
    plt.close(fig)
    pd.DataFrame(metadata).to_csv(ROOT / "reports/route_diagnostic_review_2025.csv", index=False, encoding="utf-8-sig")
    (ROOT / "reports/route-diagnostic-review.json").write_text(json.dumps({
        "year": year, "samples": metadata, "sample_selection_is_accuracy_estimate": False,
        "image": image_path.relative_to(ROOT).as_posix()}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("ROUTE DIAGNOSTIC REVIEW COMPLETED: six cases; no threshold changed")


if __name__ == "__main__":
    main()
