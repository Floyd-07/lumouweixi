"""Render and compare the seven unadopted reverse-direction CP92072 candidates."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from itertools import combinations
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
DATA = ROOT / "data/processed"
REPORTS = ROOT / "reports"
SEARCH = DATA / "cp92072_expanded_search_v1"
OUT = DATA / "cp92072_candidate_review_v1"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    routes = gpd.read_parquet(SEARCH / "expanded_candidates.parquet")
    intervals = pd.read_parquet(SEARCH / "source_intervals.parquet")
    selected = routes.loc[routes.year.eq(2025) & routes.path_limit.eq(500)
                          & routes.geometric_and_direction_and_static_no_conflict].copy()
    selected = selected.sort_values(["length_error_m", "route_id"]).reset_index(drop=True)
    if len(selected) != 7 or selected.route_id.duplicated().any():
        raise ValueError("Expected seven unique unadopted review candidates")
    if selected.baseline_candidate_promoted.any() or selected.full_turn_legality_verified.any():
        raise ValueError("Review candidates must remain unadopted and not fully turn-verified")
    if not selected.all_edges_support_reverse_order.all() or selected.all_edges_support_source_order.any():
        raise ValueError("Expected candidates to be reverse-direction only")

    edge_sets = {}
    edge_frequency: Counter[str] = Counter()
    detail_rows = []
    for route in selected.itertuples(index=False):
        parts = intervals.loc[intervals.route_id.eq(route.route_id)].sort_values("sequence")
        if parts.sequence.tolist() != list(range(len(parts))):
            raise ValueError(f"Non-contiguous interval sequence for {route.route_id}")
        if abs(parts.assign(length=lambda x: (x.to_m - x.from_m).abs()).length.sum() - route.length_m) > .001:
            raise ValueError(f"Interval/route length mismatch for {route.route_id}")
        ids = set(parts.physical_edge_id)
        edge_sets[route.route_id] = ids
        edge_frequency.update(ids)
        detail_rows.append({
            "route_id": route.route_id, "length_m": route.length_m,
            "length_error_m": route.length_error_m,
            "length_relative_error": route.length_relative_error,
            "first_endpoint_snap_m": route.first_endpoint_snap_m,
            "last_endpoint_snap_m": route.last_endpoint_snap_m,
            "start_coordinate_terminal_distance_m": route.start_coordinate_terminal_distance_m,
            "end_coordinate_terminal_distance_m": route.end_coordinate_terminal_distance_m,
            "missing_reference_length_m": route.missing_reference_length_m,
            "source_interval_count": len(parts), "distinct_physical_edges": len(ids),
            "full_path_direction": route.osm_edge_direction_status,
            "supported_static_turn_status": route.direction_compatible_static_status,
            "baseline_candidate_promoted": False, "full_turn_legality_verified": False,
        })

    common_edges = set.intersection(*edge_sets.values())
    union_edges = set.union(*edge_sets.values())
    pair_rows = []
    for first, second in combinations(edge_sets, 2):
        common = edge_sets[first] & edge_sets[second]
        union = edge_sets[first] | edge_sets[second]
        pair_rows.append({"route_id_a": first, "route_id_b": second,
                          "common_physical_edges": len(common), "union_physical_edges": len(union),
                          "edge_jaccard": len(common) / len(union)})
    edge_rows = [{"physical_edge_id": edge_id, "candidate_count": count,
                  "in_all_seven_candidates": count == len(selected)}
                 for edge_id, count in sorted(edge_frequency.items())]

    REPORTS.mkdir(exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    candidate_table = pd.DataFrame(detail_rows)
    candidate_table.to_csv(OUT / "candidate_review.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(pair_rows).to_csv(OUT / "pairwise_route_overlap.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(edge_rows).to_csv(OUT / "physical_edge_support.csv", index=False, encoding="utf-8-sig")

    roads = gpd.read_parquet(DATA / "osm_20250101/road_edges.parquet")
    endpoint_points = gpd.read_parquet(DATA / "major_roads_v1/official_link_endpoints_2025.parquet")
    endpoint_points = endpoint_points.loc[endpoint_points.count_point_id.astype(str).eq("92072")]
    count_points = gpd.read_parquet(DATA / "major_roads_v1/annual_point_link_audit_2025.parquet")
    count_point = count_points.loc[count_points.count_point_id.astype(str).eq("92072")]
    transformer = Transformer.from_crs(4326, 27700, always_xy=True)
    coordinate_points = [
        Point(*transformer.transform(.0686, 51.5111)),
        Point(*transformer.transform(.0588, 51.5204)),
    ]
    minx, miny, maxx, maxy = selected.total_bounds
    margin = max(75, .08 * max(maxx - minx, maxy - miny))
    extent = box(minx - margin, miny - margin, maxx + margin, maxy + margin)
    nearby = roads.iloc[roads.sindex.query(extent, predicate="intersects")]

    fig, ax = plt.subplots(figsize=(12, 9), layout="constrained")
    nearby.plot(ax=ax, color="#d1d5db", linewidth=.75, zorder=1)
    cmap = plt.get_cmap("tab10")
    for index, route in enumerate(selected.itertuples(index=False)):
        gpd.GeoSeries([route.geometry], crs=27700).plot(
            ax=ax, color=cmap(index), linewidth=2.2, alpha=.76, zorder=3 + index
        )
    endpoint_points.plot(ax=ax, color="#ec4899", marker="s", markersize=58, zorder=15)
    count_point.plot(ax=ax, color="#111827", marker="o", markersize=32, zorder=16)
    ax.scatter([point.x for point in coordinate_points], [point.y for point in coordinate_points],
               color="#16a34a", marker="*", s=115, zorder=17)
    ax.set_xlim(minx - margin, maxx + margin)
    ax.set_ylim(miny - margin, maxy + margin)
    ax.set_aspect("equal")
    ax.ticklabel_format(useOffset=False, style="plain")
    ax.set_title("CP92072 / A117: seven unadopted reverse-direction candidates\n"
                 "500-path cap; geometry and supported static checks pass; full legality unverified")
    handles = [Line2D([0], [0], color=cmap(index), linewidth=2.2,
                      label=f"Candidate {index + 1}: {row.length_m:.1f} m / reverse one-way")
               for index, row in enumerate(selected.itertuples(index=False))]
    handles += [Line2D([0], [0], color="#ec4899", marker="s", linestyle="", label="Official endpoints"),
                Line2D([0], [0], color="#16a34a", marker="*", linestyle="", label="DfT text coordinates"),
                Line2D([0], [0], color="#111827", marker="o", linestyle="", label="AADF count point")]
    ax.legend(handles=handles, loc="upper right", fontsize=8, framealpha=.94)
    fig.savefig(REPORTS / "cp92072_reverse_candidates_2025.png", dpi=170)
    plt.close(fig)

    audit = {
        "selected_year": 2025, "count_point_id": "92072", "path_limit": 500,
        "review_candidates": len(selected), "common_physical_edges": len(common_edges),
        "union_physical_edges": len(union_edges),
        "minimum_pairwise_edge_jaccard": min(row["edge_jaccard"] for row in pair_rows),
        "mean_pairwise_edge_jaccard": sum(row["edge_jaccard"] for row in pair_rows) / len(pair_rows),
        "baseline_candidate_promotions": 0, "full_turn_legality_verified": False,
        "input_sha256": {str(path.relative_to(ROOT)): sha256(path) for path in [
            SEARCH / "audit.json", SEARCH / "expanded_candidates.parquet", SEARCH / "source_intervals.parquet",
            DATA / "osm_20250101/road_edges.parquet",
            DATA / "major_roads_v1/official_link_endpoints_2025.parquet"]},
        "outputs_sha256": {name: sha256(OUT / name) for name in [
            "candidate_review.csv", "pairwise_route_overlap.csv", "physical_edge_support.csv"]},
        "map_sha256": sha256(REPORTS / "cp92072_reverse_candidates_2025.png"),
    }
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    if len(common_edges) != 28 or len(union_edges) != 37:
        raise ValueError("Candidate corridor overlap changed from the reviewed set")
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    print(f"CP92072 CANDIDATE REVIEW COMPLETED: {REPORTS / 'cp92072_reverse_candidates_2025.png'}")


if __name__ == "__main__":
    main()
