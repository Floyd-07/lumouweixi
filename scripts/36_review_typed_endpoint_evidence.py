"""绘制边界、原始街名、明确坐标及高速路口描述的实际证据差异。"""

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

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/endpoint_descriptor_audit_v1"


def main():
    spec = importlib.util.spec_from_file_location("descriptor_audit", ROOT / "scripts/35_audit_endpoint_descriptor_semantics.py")
    source = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(source)
    year = 2025
    routes = gpd.read_parquet(ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_routes_{year}.parquet")
    evidence = pd.read_parquet(OUT / f"experimental_route_descriptor_evidence_{year}.parquet")
    rows = pd.read_parquet(OUT / f"focused_endpoint_descriptor_evidence_{year}.parquet")
    raw_witnesses = pd.read_parquet(OUT / f"original_tag_witness_nodes_{year}.parquet")
    nodes = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_nodes.parquet")
    boundaries = gpd.read_parquet(ROOT / "data/processed/london_lad_dec2024_bfe.parquet")
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    endpoints = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet")
    points = gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet").set_index("count_point_id")
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    cases = [("47505", "Local authority boundary is a valid endpoint type"),
             ("97314", "Street name checked against original way tags"),
             ("92072", "Explicit coordinates: position evidence only"),
             ("36120", "Motorway junction context needs its own evidence")]
    fig, axes = plt.subplots(2, 2, figsize=(14, 14), layout="constrained")
    samples = []
    for ax, (point_id, title) in zip(axes.flat, cases):
        point = points.loc[point_id]
        pair = endpoints.loc[endpoints.count_point_id.eq(point_id)]
        match = routes.loc[routes.count_point_id.eq(point_id)].merge(evidence[["route_id", "geometry_and_static_checks_no_conflict", "both_descriptor_evidence_found"]], on="route_id", validate="one_to_one")
        route = match.sort_values(["geometry_and_static_checks_no_conflict", "both_descriptor_evidence_found", "length_error_m", "route_id"], ascending=[False, False, True, True]).iloc[0]
        minx, miny, maxx, maxy = shapely.total_bounds([route.geometry, *pair.geometry.tolist()])
        half = max(80, .6 * max(maxx - minx, maxy - miny))
        cx, cy = (maxx + minx) / 2, (maxy + miny) / 2
        extent = box(cx - half, cy - half, cx + half, cy + half)
        local = roads.iloc[roads.sindex.query(extent, predicate="intersects")]
        local.plot(ax=ax, color="#cbd5e1", linewidth=.8)
        local_districts = boundaries.iloc[boundaries.sindex.query(extent, predicate="intersects")]
        if not local_districts.empty:
            clipped = gpd.GeoSeries(local_districts.geometry.boundary.intersection(extent), crs=27700)
            if not clipped.is_empty.all():
                clipped.loc[~clipped.is_empty].plot(ax=ax, color="#d946ef", linewidth=1.6, linestyle="--")
        gpd.GeoSeries([route.geometry], crs=27700).plot(ax=ax, color="#2563eb", linewidth=2.2)
        pair.plot(ax=ax, color="#eab308", marker="s", markersize=36, zorder=5)
        ax.scatter([point.geometry.x], [point.geometry.y], c="#111827", s=40, zorder=6)
        witnesses = raw_witnesses.loc[raw_witnesses.count_point_id.eq(point_id)]
        named = witnesses.loc[witnesses.descriptor_kind.eq("street_name")]
        if not named.empty:
            nodes.loc[named.osm_node_id.unique()].plot(ax=ax, color="#16a34a", marker="*", markersize=110, zorder=7)
        for text in [point.start_junction_road_name, point.end_junction_road_name]:
            parsed = source.descriptor(text, point.road_name)
            if parsed["kind"] == "explicit_coordinates":
                stated = Point(*projection.transform(parsed["longitude"], parsed["latitude"]))
                gpd.GeoSeries([stated], crs=27700).plot(ax=ax, color="#f97316", marker="X", markersize=90, zorder=8)
        a = source.descriptor(point.start_junction_road_name, point.road_name)["kind"]
        b = source.descriptor(point.end_junction_road_name, point.road_name)["kind"]
        ax.set_title(title + f"\n{point.road_name} / CP {point_id}; {point.start_junction_road_name} -> {point.end_junction_road_name}"
                     + f"\nqualified route: {bool(route.geometry_and_static_checks_no_conflict)}; both typed evidence: {bool(route.both_descriptor_evidence_found)}", fontsize=9)
        ax.set_xlim(cx - half, cx + half)
        ax.set_ylim(cy - half, cy + half)
        ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.locator_params(axis="both", nbins=4)
        link_evidence = rows.loc[rows.count_point_id.eq(point_id)]
        samples.append({"count_point_id": point_id, "route_id": route.route_id, "source_descriptor_kinds_json": json.dumps([a, b]),
                        "qualified_candidate": bool(route.geometry_and_static_checks_no_conflict),
                        "both_typed_evidence_found": bool(route.both_descriptor_evidence_found),
                        "endpoint_evidence_rows_found": int(link_evidence.evidence_found.sum()),
                        "baseline_candidate_promoted": False, "reason": title})
    fig.legend(handles=[Line2D([0], [0], color="#2563eb", label="Experimental route"),
                        Line2D([0], [0], color="#d946ef", linestyle="--", label="ONS Dec 2024 district boundary"),
                        Line2D([0], [0], color="#16a34a", marker="*", linestyle="", label="Exact raw street-name node"),
                        Line2D([0], [0], color="#f97316", marker="X", linestyle="", label="Coordinate from original text"),
                        Line2D([0], [0], color="#eab308", marker="s", linestyle="", label="Official endpoint")],
               loc="outside lower center", ncol=3, frameon=False)
    fig.suptitle("2025 typed endpoint evidence — original descriptions preserved; no baseline promotion", fontsize=14)
    fig.savefig(ROOT / "reports/typed_endpoint_review_2025.png", dpi=160)
    plt.close(fig)
    pd.DataFrame(samples).to_csv(ROOT / "reports/typed_endpoint_review_2025.csv", index=False, encoding="utf-8-sig")
    (ROOT / "reports/typed-endpoint-review.json").write_text(json.dumps({"year": year, "samples": samples,
        "sample_selection_is_accuracy_estimate": False}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("TYPED ENDPOINT REVIEW COMPLETED: four descriptor types")


if __name__ == "__main__":
    main()
