"""Explain the three unresolved geometry/direction cases without changing route rules."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from pyproj import Transformer
from shapely.geometry import Point

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/processed"
OUT = DATA / "geometry_direction_failure_diagnosis_v1"
TARGETS = {"37103", "38364", "92072"}


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def classify_candidate_group(candidate_count: int, geometric_count: int, direction_counts: dict[str, int]) -> str:
    if candidate_count == 0:
        return "no_candidate_enumerated"
    if geometric_count == 0:
        return "all_enumerated_candidates_fail_geometry"
    compatible = direction_counts.get("source_first_to_last_only", 0) + direction_counts.get("source_last_to_first_only", 0) + direction_counts.get("both_orders", 0)
    if compatible == 0:
        return "geometric_candidates_but_none_direction_compatible"
    return "mixed_candidate_failures_need_candidate_level_review"


def coordinate_terminal_distances(route, endpoint_text: str, semantic, projection) -> dict[str, float | None]:
    descriptor = semantic.descriptor(endpoint_text, route.reference)
    if descriptor.get("kind") != "explicit_coordinates":
        return {"start_coordinate_terminal_distance_m": None, "end_coordinate_terminal_distance_m": None}
    point = Point(*projection.transform(descriptor["longitude"], descriptor["latitude"]))
    parts = list(route.geometry.geoms)
    start, end = Point(parts[0].coords[0]), Point(parts[-1].coords[-1])
    return {"start_coordinate_terminal_distance_m": start.distance(point),
            "end_coordinate_terminal_distance_m": end.distance(point)}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    semantic = load_script("35_audit_endpoint_descriptor_semantics")
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    source_files = [
        DATA / "short_roundabout_experiment_v1/audit.json",
        DATA / "experimental_turn_audit_v1/audit.json",
        DATA / "via_way_endpoint_audit_v1/audit.json",
        DATA / "endpoint_offset_diagnostics_v1/audit.json",
    ]
    inputs = {str(path.relative_to(ROOT)): file_sha256(path) for path in source_files}
    summaries, candidate_rows = [], []

    for year in [2024, 2025]:
        routes = gpd.read_parquet(DATA / f"short_roundabout_experiment_v1/experimental_routes_{year}.parquet")
        turns = pd.read_parquet(DATA / f"experimental_turn_audit_v1/experimental_turn_findings_{year}.parquet")
        refined = pd.read_parquet(DATA / f"via_way_endpoint_audit_v1/route_refined_findings_{year}.parquet")
        links = pd.read_parquet(DATA / f"via_way_endpoint_audit_v1/link_refined_review_{year}.parquet")
        point_path = DATA / f"major_roads_v1/annual_point_link_audit_{year}.parquet"
        points = gpd.read_parquet(point_path).set_index("count_point_id")

        for cp in sorted(TARGETS):
            group = routes.loc[routes.count_point_id.astype(str).eq(cp)].copy()
            if len(group) != 12:
                raise ValueError(f"Expected the fixed 12-candidate search for {year}/{cp}; found {len(group)}")
            turn_group = turns.loc[turns.route_id.isin(group.route_id)]
            refined_group = refined.loc[refined.route_id.isin(group.route_id)]
            if set(turn_group.route_id) != set(group.route_id) or set(refined_group.route_id) != set(group.route_id):
                raise ValueError(f"Candidate evidence does not align for {year}/{cp}")
            if not (turn_group.raw_trace_resolved.all() and not turn_group.turn_restrictions_fully_validated.any()):
                raise ValueError(f"Raw trace replay status changed for {year}/{cp}")

            direction_counts = group.osm_edge_direction_status.value_counts().to_dict()
            geometric_count = int(group.candidate_passes_geometric_checks.sum())
            diagnosis = classify_candidate_group(len(group), geometric_count, direction_counts)
            link = links.loc[links.count_point_id.astype(str).eq(cp)]
            if len(link) != 1:
                raise ValueError(f"Expected one link-level evidence row for {year}/{cp}")
            row = points.loc[cp]
            base = {
                "year": year,
                "count_point_id": cp,
                "road_name": row.road_name,
                "reported_length_m": float(row.reported_link_length_m),
                "candidate_count_at_cap_12": len(group),
                "geometric_candidate_count": geometric_count,
                "direction_status_counts_json": json.dumps(direction_counts, sort_keys=True),
                "source_order_actual_endpoint_witness_candidates": int(refined_group.source_order_has_actual_path_witnesses.sum()),
                "swapped_order_actual_endpoint_witness_candidates": int(refined_group.swapped_order_has_actual_path_witnesses.sum()),
                "both_actual_endpoint_witness_candidates": int(refined_group.endpoint_pair_has_actual_path_witnesses.sum()),
                "static_turn_compatible_candidate_count": int(turn_group.combined_edge_and_static_turn_status.eq("no_conflict_in_supported_static_checks").sum()),
                "search_exhausted": False,
                "classification": diagnosis,
                "baseline_candidate_promoted": False,
                "full_turn_legality_verified": False,
            }
            if cp == "37103":
                base["primary_reason"] = "All geometry-passing candidates have mixed one-way edge orientation; neither whole-path order is supported. Nearby A315/A219 witnesses do not both occur on a candidate within its endpoint windows."
                base["missing_reference_length_m"] = float(group.experimental_missing_reference_length_m.iloc[0])
            elif cp == "38364":
                base["primary_reason"] = "All geometry-passing candidates have mixed one-way edge orientation; neither whole-path order is supported. A308 is witnessed near the last endpoint, but A3(T) has no corresponding nearby raw-node witness."
                base["missing_reference_length_m"] = float(group.experimental_missing_reference_length_m.iloc[0])
            else:
                best = group.sort_values(["length_error_m", "route_id"]).iloc[0]
                endpoint_text = str(row.end_junction_road_name)
                offsets = coordinate_terminal_distances(best, endpoint_text, semantic, projection)
                base.update({
                    "primary_reason": "All 12 candidates fail the geometric length tolerance: they are about 372 m (20.67%) shorter than the reported link. Direction is also incompatible, but it is not the first blocking check.",
                    "minimum_absolute_length_error_m": float(group.length_error_m.min()),
                    "minimum_relative_length_error": float(group.length_relative_error.min()),
                    "start_coordinate_terminal_distance_m": offsets["start_coordinate_terminal_distance_m"],
                    "end_coordinate_terminal_distance_m": offsets["end_coordinate_terminal_distance_m"],
                    "official_start_snap_m": float(best.first_endpoint_snap_m),
                    "official_end_snap_m": float(best.last_endpoint_snap_m),
                })
            summaries.append(base)

            for route in group.itertuples(index=False):
                turn = turn_group.loc[turn_group.route_id.eq(route.route_id)].iloc[0]
                check = refined_group.loc[refined_group.route_id.eq(route.route_id)].iloc[0]
                candidate_rows.append({
                    "year": year, "count_point_id": cp, "route_id": route.route_id,
                    "length_m": float(route.length_m), "reported_length_m": float(route.reported_length_m),
                    "length_error_m": float(route.length_error_m),
                    "length_relative_error": float(route.length_relative_error),
                    "count_point_distance_m": float(route.count_point_distance_m),
                    "first_endpoint_snap_m": float(route.first_endpoint_snap_m),
                    "last_endpoint_snap_m": float(route.last_endpoint_snap_m),
                    "geometric_pass": bool(route.candidate_passes_geometric_checks),
                    "direction_status": route.osm_edge_direction_status,
                    "raw_trace_resolved": bool(turn.raw_trace_resolved),
                    "supported_static_turn_status": turn.combined_edge_and_static_turn_status,
                    "both_actual_endpoint_witnesses": bool(check.endpoint_pair_has_actual_path_witnesses),
                    "full_turn_legality_verified": False,
                    "baseline_candidate_promoted": False,
                })

    summary_frame = pd.DataFrame(summaries)
    candidate_frame = pd.DataFrame(candidate_rows)
    expected_geometry_counts = {"37103": 12, "38364": 12, "92072": 0}
    for year in [2024, 2025]:
        subset = summary_frame.loc[summary_frame.year.eq(year)].set_index("count_point_id")
        if subset.geometric_candidate_count.to_dict() != expected_geometry_counts:
            raise ValueError(f"Unexpected geometry classification in {year}")
        for cp in ["37103", "38364"]:
            if subset.loc[cp, "direction_status_counts_json"] != '{"neither_order": 12}':
                raise ValueError(f"Unexpected direction classification for {year}/{cp}")
        cp92072 = candidate_frame.loc[candidate_frame.year.eq(year) & candidate_frame.count_point_id.eq("92072")]
        if not cp92072.length_relative_error.gt(0.2).all():
            raise ValueError(f"Expected all A117 candidates to exceed the configured relative length tolerance in {year}")
        if subset.loc["92072", "both_actual_endpoint_witness_candidates"] != 0:
            raise ValueError(f"Unexpected A117 terminal evidence in {year}")
    summary_frame.to_csv(OUT / "link_diagnosis.csv", index=False, encoding="utf-8-sig")
    candidate_frame.to_parquet(OUT / "candidate_diagnosis.parquet", index=False)
    summary_frame.to_parquet(OUT / "link_diagnosis.parquet", index=False)
    readback = pd.read_parquet(OUT / "candidate_diagnosis.parquet")
    if len(readback) != 72 or readback.route_id.nunique() != 72:
        raise ValueError("Candidate diagnosis readback failed identity checks")
    audit = {
        "years": [2024, 2025], "count_point_ids": sorted(TARGETS),
        "input_sha256": inputs,
        "candidate_rows": len(candidate_frame), "link_rows": len(summary_frame),
        "geometry_pass_counts_by_case": {
            f"{year}/{cp}": int(row.geometric_candidate_count)
            for row in summary_frame.itertuples() for year, cp in [(row.year, row.count_point_id)]
        },
        "baseline_candidate_promotions": 0,
        "official_endpoint_or_path_rule_changes": 0,
        "full_turn_legality_verified": False,
        "output_sha256": {
            "link_diagnosis.csv": file_sha256(OUT / "link_diagnosis.csv"),
            "link_diagnosis.parquet": file_sha256(OUT / "link_diagnosis.parquet"),
            "candidate_diagnosis.parquet": file_sha256(OUT / "candidate_diagnosis.parquet"),
        },
    }
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(summary_frame[["year", "count_point_id", "geometric_candidate_count", "direction_status_counts_json", "classification"]].to_string(index=False))
    print(f"GEOMETRY/DIRECTION FAILURE DIAGNOSIS COMPLETED: {OUT}")


if __name__ == "__main__":
    main()
