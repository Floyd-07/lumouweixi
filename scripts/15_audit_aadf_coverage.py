"""交通量年度、方向与空间覆盖审计。只保存候选关联，不把全年后验交通量作预测输入。"""

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/aadf_audit_v1"


def reconcile_directions(annual, directional):
    keys = ["count_point_id", "year"]
    if annual.duplicated(keys).any():
        raise ValueError("Annual AADF has duplicate count_point_id/year keys")
    frame = directional.copy()
    frame["flow_numeric"] = pd.to_numeric(frame.all_motor_vehicles, errors="coerce")
    frame["duplicate_direction_key"] = frame.duplicated(keys + ["direction_of_travel"], keep=False)
    grouped = frame.groupby(keys, dropna=False)
    totals = grouped.agg(direction_rows=("flow_numeric", "size"),
                         missing_direction_flow=("flow_numeric", lambda s: int(s.isna().sum())),
                         duplicate_direction_key=("duplicate_direction_key", "any"))
    totals["direction_sum"] = grouped.flow_numeric.sum(min_count=1)
    result = annual[keys + ["all_motor_vehicles"]].copy()
    result["annual_flow"] = pd.to_numeric(result.pop("all_motor_vehicles"), errors="coerce")
    result = result.merge(totals.reset_index(), on=keys, how="outer", validate="one_to_one", indicator=True)
    result["absolute_difference"] = (result.annual_flow - result.direction_sum).abs()
    result["comparison_eligible"] = (result._merge.eq("both")
                                      & result.missing_direction_flow.eq(0)
                                      & ~result.duplicate_direction_key.fillna(False).astype(bool)
                                      & result.annual_flow.notna())
    result["within_two_vehicles_rounding"] = (result.comparison_eligible & result.absolute_difference.le(2))
    return result.drop(columns="_merge")


def main():
    raw = ROOT / "data/raw/aadf"
    annual = pd.read_csv(raw / "dft_aadf_region_id_6.csv", dtype="string", keep_default_na=False)
    directional = pd.read_csv(raw / "dft_aadfbydirection_region_id_6.csv", dtype="string", keep_default_na=False)
    metadata = pd.read_csv(raw / "dft_countpoints_region_id_6.csv", dtype="string", keep_default_na=False)
    if metadata.count_point_id.duplicated().any():
        raise ValueError("Duplicate count point metadata IDs")
    OUT.mkdir(parents=True, exist_ok=True)
    comparison = reconcile_directions(annual, directional)
    comparison.to_parquet(OUT / "direction_flow_reconciliation.parquet", index=False)
    comparison.loc[comparison.comparison_eligible & comparison.absolute_difference.gt(2)].to_csv(
        OUT / "direction_total_difference_review.csv", index=False, encoding="utf-8-sig"
    )
    duplicated = directional.duplicated(["count_point_id", "year", "direction_of_travel"], keep=False)
    directional.loc[duplicated].to_csv(OUT / "duplicate_direction_review.csv", index=False, encoding="utf-8-sig")
    spec = importlib.util.spec_from_file_location("unit_matching", ROOT / "scripts/10_match_accidents_to_units.py")
    matcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(matcher)
    config = json.loads((ROOT / "configs/risk/road_units.json").read_text(encoding="utf-8"))
    units = gpd.read_parquet(ROOT / "data/processed/road_units_v1/road_units.parquet")
    assignment = pd.read_parquet(ROOT / "data/processed/boundary_audit_v1/unit_district_assignment.parquet")
    inside_ids = set(assignment.loc[~assignment.outside_london & ~assignment.missing_geometry, "unit_id"])
    metadata_coords = metadata[["count_point_id", "easting", "northing"]].rename(
        columns={"easting": "metadata_easting", "northing": "metadata_northing"})
    year_results = []
    for year in [2024, 2025]:
        print(f"[AADF审计] {year} 年计数点位置与候选道路单元", flush=True)
        frame = annual.loc[annual.year.eq(str(year))].copy().reset_index(drop=True)
        frame = frame.merge(metadata_coords, on="count_point_id", how="left", validate="many_to_one")
        x = pd.to_numeric(frame.easting, errors="coerce")
        y = pd.to_numeric(frame.northing, errors="coerce")
        invalid = x.isna() | y.isna() | ~np.isfinite(x) | ~np.isfinite(y)
        mx = pd.to_numeric(frame.metadata_easting, errors="coerce")
        my = pd.to_numeric(frame.metadata_northing, errors="coerce")
        frame["metadata_position_shift_m"] = np.hypot(x - mx, y - my)
        frame["invalid_coordinate"] = invalid
        frame["collision_index"] = frame.count_point_id
        points = gpd.GeoDataFrame(frame, geometry=gpd.points_from_xy(x, y), crs=27700)
        points.loc[invalid, "geometry"] = None
        matches, _candidates = matcher.match_units(points, units, config)
        matches = matches.rename(columns={"collision_index": "count_point_id"})
        # This is only a spatial candidate. DfT link name/direction and junction approach are not verified.
        matches["year"] = year
        matches["aadf_usable_as_prediction_feature"] = False
        merged = frame.drop(columns="collision_index").merge(matches, on="count_point_id", validate="one_to_one")
        merged.to_parquet(OUT / f"count_point_unit_candidates_{year}.parquet", index=False)
        points.drop(columns="collision_index").to_parquet(OUT / f"count_points_{year}.parquet", index=False)
        candidate_units = set(matches.unit_id.dropna())
        inside_candidate_units = candidate_units & inside_ids
        counted = matches.merge(frame[["count_point_id", "estimation_method"]], on="count_point_id", validate="one_to_one")
        counted_units = set(counted.loc[counted.estimation_method.eq("Counted"), "unit_id"].dropna())
        row = {
            "year": year, "count_points": len(frame), "counted_rows": int(frame.estimation_method.eq("Counted").sum()),
            "estimated_rows": int(frame.estimation_method.eq("Estimated").sum()),
            "invalid_coordinates": int(invalid.sum()), "points_with_metadata_position_shift_over_10m": int(frame.metadata_position_shift_m.gt(10).sum()),
            "points_missing_metadata_position": int(frame.metadata_position_shift_m.isna().sum()),
            "matched_points": int(matches.unit_id.notna().sum()), "unmatched_points": int(matches.unit_id.isna().sum()),
            "ambiguous_points": int(matches.ambiguous.sum()),
            "all_units_with_spatial_candidate": len(candidate_units), "total_unit_denominator": len(units),
            "inside_units_with_spatial_candidate": len(inside_candidate_units), "inside_unit_denominator": len(inside_ids),
            "inside_unit_spatial_candidate_fraction": len(inside_candidate_units) / len(inside_ids),
            "inside_units_with_counted_candidate": len(counted_units & inside_ids),
            "intersection_candidate_units": int(units.loc[units.unit_id.isin(candidate_units), "unit_type"].eq("intersection").sum()),
            "segment_candidate_units": int(units.loc[units.unit_id.isin(candidate_units), "unit_type"].eq("segment").sum()),
            "official_method_counts": frame.estimation_method_detailed.value_counts().to_dict(),
        }
        year_results.append(row)
    eligible = comparison.comparison_eligible
    summary = {
        "metadata_count_points": len(metadata), "annual_rows": len(annual), "directional_rows": len(directional),
        "year_min": int(pd.to_numeric(annual.year).min()), "year_max": int(pd.to_numeric(annual.year).max()),
        "duplicate_direction_records": int(duplicated.sum()),
        "duplicate_direction_key_groups": int(directional.loc[duplicated, ["count_point_id", "year", "direction_of_travel"]].drop_duplicates().shape[0]),
        "direction_comparison_eligible": int(eligible.sum()),
        "direction_comparison_within_two_vehicles": int(comparison.within_two_vehicles_rounding.sum()),
        "direction_comparison_above_two_vehicles": int((eligible & comparison.absolute_difference.gt(2)).sum()),
        "directional_missing_from_annual": int(comparison.annual_flow.isna().sum()),
        "years": year_results,
        "units": "vehicles per average day of the entire year, not hourly observed flow",
        "historical_release_time_verified": False, "exposure_assignment_finalized": False,
        "notes": ["Yearly records use their own location, not overwritten by current count-point metadata.",
                  "Counted means the official AADF estimation used a count, not a complete observed daily series.",
                  "Spatial candidate fraction is a diagnostic lower-scope measure, not verified exposure coverage.",
                  "Unmatched, ambiguous, junction-approach, name/direction and duplicate-direction issues require review.",
                  "2025 AADF is retrospective for a 2025 forecast; 2024 data also require actual publication-time verification."],
    }
    (OUT / "audit.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# DfT伦敦年度交通量覆盖审计", "",
             "来源：DfT伦敦官方页面 https://roadtraffic.dft.gov.uk/regions/E12000007 。下载原件、年份、哈希、HTTP修改时间见 `external_sources_manifest.json`。", "",
             f"- 计数点元数据{len(metadata):,}行；AADF年度表{len(annual):,}行，覆盖{summary['year_min']}–{summary['year_max']}；分方向表{len(directional):,}行。",
             f"- 分方向重复键有{summary['duplicate_direction_key_groups']}组、{int(duplicated.sum())}行；保留原件并导出复核，不自动去重或求和作为真值。",
             f"- 年总量与方向合计可核对{int(eligible.sum()):,}组；两车/日以内差异{summary['direction_comparison_within_two_vehicles']:,}组；超过两车/日{summary['direction_comparison_above_two_vehicles']:,}组。两车只是舍入诊断容差，不表示误差标准已获确认。", "",
             "| 年份 | 年度计数点 | Counted记录 | Estimated记录 | 空间候选点 | 区内候选单元 / 区内单元 | 比例 |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in year_results:
        lines.append(f"| {row['year']} | {row['count_points']:,} | {row['counted_rows']:,} | {row['estimated_rows']:,} | {row['matched_points']:,} | {row['inside_units_with_spatial_candidate']:,} / {row['inside_unit_denominator']:,} | {row['inside_unit_spatial_candidate_fraction']:.2%} |")
    lines += ["", "## 使用限制", "",
              "AADF为全年平均日车辆数。Counted表示官方估计使用计数资料；Estimated有进一步方法说明，不能把二者混成无质量差异的实测日流量。",
              "年度计数点与元数据位置可能移动，已保留位移；本次匹配用年度坐标。初步空间归属没有校验道路名、方向、桥隧和路口进口道；空间候选覆盖不能当作已验证暴露量覆盖。",
              "同一单元可能对应多计数点，不直接相加。路口主次路交通量和双向/分方向口径由交通工程设定决定。",
              "2025年AADF是全年事后数据，不能用于2025年起点的无泄漏预测。2024年数据也需核实实际发布日期，而不是简单用year-1假设可得；当前没有接入模型特征。",
              "本轮仅审计数据条件，未填补缺少交通量的单元，不把未覆盖标为0。", "",
              "产物：`data/processed/aadf_audit_v1/`。", ""]
    (ROOT / "docs/aadf_coverage_audit.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    print("AADF COVERAGE AUDIT COMPLETED")


if __name__ == "__main__":
    main()
