"""路口覆盖优先的道路单元候选匹配，保留全部事故、多候选、歧义及未匹配行。"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/road_units_v1"


def match_units(points, units, config):
    if points.crs.to_epsg() != 27700 or units.crs.to_epsg() != 27700:
        raise ValueError("Matching requires EPSG:27700 metre geometries")
    if not units.unit_id.is_unique or not points.collision_index.is_unique:
        raise ValueError("Unit and collision identifiers must be unique")
    points = points.reset_index(drop=True)
    units = units.sort_values("unit_id").reset_index(drop=True)
    result = pd.DataFrame({"collision_index": points.collision_index.astype("string")})
    result["unit_id"] = pd.Series(pd.NA, index=result.index, dtype="string")
    result["unit_type"] = pd.Series(pd.NA, index=result.index, dtype="string")
    result["match_status"] = "unmatched_no_candidate_within_radius"
    for field in ["nearest_distance_m", "second_distance_m", "distance_ratio_d1_d2",
                  "selected_reference_distance_m", "second_reference_distance_m"]:
        result[field] = np.nan
    for field in ["covering_intersection_count", "segment_candidates_within_search_radius"]:
        result[field] = 0
    result["ambiguous"] = False
    result["intersection_priority"] = False
    result["geometry_available"] = points.geometry.notna() & ~points.geometry.is_empty
    result.loc[~result.geometry_available, "match_status"] = "unmatched_missing_geometry"
    pi, ui = units.sindex.query(points.geometry, predicate="dwithin",
                                distance=config["candidate_search_distance_m"])
    candidates = pd.DataFrame({"row": pi, "unit_row": ui})
    if len(candidates):
        candidates["unit_id"] = units.unit_id.iloc[ui].to_numpy()
        candidates["unit_type"] = units.unit_type.iloc[ui].to_numpy()
        candidates["distance_m"] = shapely.distance(points.geometry.array.take(pi),
                                                    units.geometry.array.take(ui))
        references = shapely.points(units.reference_x.to_numpy(), units.reference_y.to_numpy())
        candidates["reference_distance_m"] = shapely.distance(points.geometry.array.take(pi),
                                                              references.take(ui))
        covering = candidates.unit_type.eq("intersection") & candidates.distance_m.le(1e-8)
        junctions = candidates.loc[covering].copy()
        segments = candidates.loc[candidates.unit_type.eq("segment")].copy()
        for table, field in [(junctions, "covering_intersection_count"),
                             (segments, "segment_candidates_within_search_radius")]:
            counts = table.groupby("row").size()
            result.loc[counts.index, field] = counts.to_numpy()
        priority_rows = set(junctions.row)
        pool = pd.concat([junctions, segments.loc[~segments.row.isin(priority_rows)]], ignore_index=True)
        pool["ranking_distance_m"] = np.where(pool.unit_type.eq("intersection"),
                                                pool.reference_distance_m, pool.distance_m)
        pool = pool.sort_values(["row", "ranking_distance_m", "unit_id"], kind="stable")
        pool["candidate_rank"] = pool.groupby("row").cumcount() + 1
        first = pool.loc[pool.candidate_rank.eq(1)].set_index("row")
        second = pool.loc[pool.candidate_rank.eq(2)].set_index("row")
        for target, field in [("nearest_distance_m", "distance_m"),
                               ("selected_reference_distance_m", "reference_distance_m")]:
            result.loc[first.index, target] = first[field]
        result.loc[second.index, "second_distance_m"] = second.distance_m
        result.loc[second.index, "second_reference_distance_m"] = second.reference_distance_m
        ratio = result.nearest_distance_m.div(result.second_distance_m.where(result.second_distance_m.gt(0)))
        ratio.loc[result.second_distance_m.eq(0) & result.nearest_distance_m.eq(0)] = 1.0
        result["distance_ratio_d1_d2"] = ratio
        distance_ties = (result.second_distance_m - result.nearest_distance_m).abs().le(config["tie_tolerance_m"])
        multiple_junctions = result.covering_intersection_count.gt(1)
        result["ambiguous"] = multiple_junctions | distance_ties | ratio.ge(config["ambiguity_ratio_threshold"])
        accepted = first.unit_type.eq("intersection") | first.distance_m.le(config["match_distance_m"])
        chosen = first.loc[accepted]
        result.loc[first.index, "match_status"] = "unmatched_candidate_beyond_match_distance"
        result.loc[chosen.index, "unit_id"] = chosen.unit_id
        result.loc[chosen.index, "unit_type"] = chosen.unit_type
        result.loc[chosen.index, "match_status"] = "matched_provisional"
        result.loc[result.unit_type.eq("intersection"), "intersection_priority"] = True
        result.loc[result.unit_id.isna(), "ambiguous"] = False
        candidates = candidates.merge(pool[["row", "unit_id", "candidate_rank"]],
                                        on=["row", "unit_id"], how="left", validate="one_to_one")
        candidates["collision_index"] = points.collision_index.iloc[candidates.row].to_numpy()
        candidates["selected"] = candidates.unit_id.eq(result.unit_id.iloc[candidates.row].to_numpy()).fillna(False)
    else:
        candidates = pd.DataFrame(columns=["collision_index", "unit_id", "unit_type", "distance_m",
                                           "reference_distance_m", "candidate_rank", "selected"])
    result["junction_detail_type_agreement"] = "unknown"
    if "junction_detail" in points:
        code = pd.to_numeric(points.junction_detail, errors="coerce").astype("Float64")
        # Only the documented 2024-format categories are interpreted, unknown codes remain unknown.
        observed_junction = code.isin([13, 16, 17, 18, 19])
        observed_nonjunction = code.eq(0).fillna(False).astype(bool)
        observed_junction = observed_junction.fillna(False).astype(bool)
        comparable = result.unit_id.notna() & (observed_junction | observed_nonjunction)
        same = result.unit_type.eq("intersection").fillna(False).astype(bool).eq(observed_junction)
        result.loc[comparable & same, "junction_detail_type_agreement"] = "agree"
        result.loc[comparable & ~same, "junction_detail_type_agreement"] = "disagree_review"
    result["matching_finalized"] = False
    return result, candidates


def main():
    config = json.loads((ROOT / "configs/risk/road_units.json").read_text(encoding="utf-8"))
    unit_audit = json.loads((OUT / "audit.json").read_text(encoding="utf-8"))
    if unit_audit["config"] != config:
        raise RuntimeError("Road unit configuration changed; rebuild units before matching")
    units = gpd.read_parquet(OUT / "road_units.parquet")
    points = gpd.read_parquet(ROOT / "data/processed/london_collision_points_2025.parquet")
    print("[事故匹配] 路口覆盖优先，搜索并记录候选单元", flush=True)
    matches, candidates = match_units(points, units, config)
    matches.to_parquet(OUT / "accident_unit_matches.parquet", index=False)
    candidates.to_parquet(OUT / "accident_unit_candidates.parquet", index=False)
    reviewed = matches.unit_id.isna() | matches.ambiguous | matches.junction_detail_type_agreement.eq("disagree_review")
    matches.loc[reviewed].to_csv(OUT / "matching_review.csv", index=False, encoding="utf-8-sig")
    summary = {
        "unit_version": unit_audit["version"],
        "records": len(matches), "matched": int(matches.unit_id.notna().sum()),
        "unmatched": int(matches.unit_id.isna().sum()),
        "intersection_matches": int(matches.unit_type.eq("intersection").sum()),
        "segment_matches": int(matches.unit_type.eq("segment").sum()),
        "matched_fraction": float(matches.unit_id.notna().mean()),
        "ambiguous_matches": int(matches.ambiguous.sum()),
        "multiple_covering_intersections": int(matches.covering_intersection_count.gt(1).sum()),
        "junction_detail_agreement": matches.junction_detail_type_agreement.value_counts().to_dict(),
        "candidate_rows": len(candidates), "review_rows": int(reviewed.sum()),
        "distance_quantiles_m": {str(q): float(matches.loc[matches.unit_id.notna(), "nearest_distance_m"].quantile(q))
                                   for q in [0.5, 0.9, 0.95, 0.99, 1]},
        "status": config["status"], "parameters": config,
        "second_distance_is_censored_at_search_radius": True,
        "direction_checked": False, "height_layer_checked": False,
        "boundary_clip_completed": False, "labels_ready_for_training": False,
        "notes": ["All matches are provisional; ambiguous records retained.",
                  "For covering intersections ranking uses distance to reference centre; geometry distances may both be zero.",
                  "Second distance is among candidates of the same priority tier only.",
                  "Junction detail is audit-only, not a model input."],
    }
    (OUT / "matching_audit.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    print("PROVISIONAL UNIT MATCHING COMPLETED")


if __name__ == "__main__":
    main()
