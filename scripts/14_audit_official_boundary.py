"""官方33区边界空间审计；保留原始单元，另存归属和边缘复核标记。"""

import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/boundary_audit_v1"


def assign_districts(points, districts, id_column, code_field="LAD24CD", name_field="LAD24NM"):
    if points.crs.to_epsg() != 27700 or districts.crs.to_epsg() != 27700:
        raise ValueError("Boundary checks require EPSG:27700")
    if not points[id_column].is_unique or not districts[code_field].is_unique:
        raise ValueError("Identifiers must be unique")
    points = points.reset_index(drop=True)
    districts = districts.reset_index(drop=True)
    result = pd.DataFrame({id_column: points[id_column].to_numpy()})
    result["district_code"] = pd.Series(pd.NA, index=result.index, dtype="string")
    result["district_name"] = pd.Series(pd.NA, index=result.index, dtype="string")
    result["district_candidate_count"] = 0
    pi, di = districts.sindex.query(points.geometry, predicate="intersects")
    if len(pi):
        candidates = pd.DataFrame({"row": pi, "code": districts[code_field].iloc[di].to_numpy(),
                                   "name": districts[name_field].iloc[di].to_numpy()})
        counts = candidates.groupby("row").size()
        first = candidates.sort_values(["row", "code"]).drop_duplicates("row").set_index("row")
        result.loc[first.index, "district_code"] = first.code
        result.loc[first.index, "district_name"] = first.name
        result.loc[counts.index, "district_candidate_count"] = counts.to_numpy()
    union = districts.geometry.union_all()
    missing_geometry = points.geometry.isna() | points.geometry.is_empty
    outside = result.district_candidate_count.eq(0) & ~missing_geometry
    result["outside_london"] = outside
    result["missing_geometry"] = missing_geometry
    result["distance_outside_london_m"] = 0.0
    result.loc[outside, "distance_outside_london_m"] = shapely.distance(points.geometry.array[outside], union)
    result.loc[result.missing_geometry, "distance_outside_london_m"] = np.nan
    result["boundary_tie"] = result.district_candidate_count.gt(1)
    return result


def main():
    districts = gpd.read_parquet(ROOT / "data/processed/london_lad_dec2024_bfe.parquet")
    units = gpd.read_parquet(ROOT / "data/processed/road_units_v1/road_units.parquet")
    accidents = gpd.read_parquet(ROOT / "data/processed/london_collision_points_2025.parquet")
    references = gpd.GeoDataFrame(units[["unit_id", "unit_type"]].copy(),
                                  geometry=gpd.points_from_xy(units.reference_x, units.reference_y), crs=27700)
    print("[官方边界] 事故点与道路单元参考点逐区归属", flush=True)
    unit_assignment = assign_districts(references, districts, "unit_id")
    point_assignment = assign_districts(accidents, districts, "collision_index")
    recorded_codes = accidents.local_authority_ons_district.reset_index(drop=True).astype("string")
    point_assignment["recorded_district_code"] = recorded_codes
    point_assignment["code_agrees"] = point_assignment.district_code.eq(recorded_codes).fillna(False)
    recorded_geometries = districts.set_index("LAD24CD").geometry.reindex(recorded_codes.to_numpy()).array
    point_assignment["distance_to_recorded_district_m"] = shapely.distance(
        accidents.geometry.array, recorded_geometries
    )
    union = districts.geometry.union_all()
    unit_assignment["geometry_intersects_london"] = shapely.intersects(units.geometry.array, union)
    # A labelled audit rather than destructive clipping: preserve original stable IDs and adjacency.
    eligible = ~unit_assignment.outside_london & ~unit_assignment.missing_geometry
    eligible_ids = set(unit_assignment.loc[eligible, "unit_id"])
    region_units = units.loc[units.unit_id.isin(eligible_ids)].merge(
        unit_assignment[["unit_id", "district_code", "district_name", "boundary_tie"]], on="unit_id", validate="one_to_one"
    )
    adjacency = pd.read_parquet(ROOT / "data/processed/road_units_v1/adjacency.parquet")
    region_adjacency = adjacency.loc[adjacency.unit_id_a.isin(eligible_ids) & adjacency.unit_id_b.isin(eligible_ids)]
    OUT.mkdir(parents=True, exist_ok=True)
    unit_assignment.to_parquet(OUT / "unit_district_assignment.parquet", index=False)
    point_assignment.to_parquet(OUT / "accident_district_assignment.parquet", index=False)
    region_units.to_parquet(OUT / "units_with_reference_inside_london.parquet", index=False)
    region_adjacency.to_parquet(OUT / "induced_adjacency_inside_london.parquet", index=False)
    point_assignment.loc[point_assignment.outside_london | ~point_assignment.code_agrees | point_assignment.boundary_tie].to_csv(
        OUT / "accident_boundary_review.csv", index=False, encoding="utf-8-sig"
    )
    unit_counts = region_units.groupby("unit_type").size().to_dict()
    code_mismatch = ~point_assignment.outside_london & ~point_assignment.code_agrees
    summary = {
        "official_boundary_vintage": "December 2024 BFE", "districts": len(districts),
        "unit_total_before_boundary_audit": len(units), "unit_reference_inside_london": len(region_units),
        "unit_reference_outside_london": int(unit_assignment.outside_london.sum()),
        "inside_units_by_type": {str(k): int(v) for k, v in unit_counts.items()},
        "outside_reference_but_geometry_intersects": int((unit_assignment.outside_london & unit_assignment.geometry_intersects_london).sum()),
        "units_entirely_disjoint_from_london": int((~unit_assignment.geometry_intersects_london).sum()),
        "unit_reference_on_multiple_districts": int(unit_assignment.boundary_tie.sum()),
        "accidents": len(accidents), "accidents_inside_london": int(point_assignment.district_candidate_count.gt(0).sum()),
        "accidents_missing_geometry": int(point_assignment.missing_geometry.sum()),
        "accidents_outside_london": int(point_assignment.outside_london.sum()),
        "accidents_outside_within_5m": int((point_assignment.outside_london & point_assignment.distance_outside_london_m.le(5)).sum()),
        "inside_accident_district_code_disagreement": int(code_mismatch.sum()),
        "district_code_disagreement_within_5m_of_recorded_district": int(
            (code_mismatch & point_assignment.distance_to_recorded_district_m.le(5)).sum()
        ),
        "accident_boundary_ties": int(point_assignment.boundary_tie.sum()),
        "region_adjacency_edges": len(region_adjacency),
        "scope": "Reference-point inclusion audit; original units and matches preserved. Boundary-crossing geometry is not clipped; region subset is not yet an approved modelling domain.",
        "labels_ready_for_training": False,
    }
    (OUT / "audit.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# ONS官方伦敦边界审计", "",
             "使用ONS发布的2024年12月行政区BFE完整精度边界，33个伦敦区，总面积约1594.66平方公里。来源、请求参数、原始响应哈希见 `london_boundary_manifest.json`。", "",
             f"- 原始单元{len(units):,}个；参考点位于伦敦内{len(region_units):,}个；参考点位于区外{summary['unit_reference_outside_london']:,}个。",
             f"- 区内参考点单元：路口{unit_counts.get('intersection', 0):,}，路段{unit_counts.get('segment', 0):,}。",
             f"- 参考点在区外但几何与伦敦相交：{summary['outside_reference_but_geometry_intersects']:,}个。",
             f"- 事故点区内{summary['accidents_inside_london']:,}条，区外{summary['accidents_outside_london']:,}条，其中距区界5米内{summary['accidents_outside_within_5m']:,}条。",
             f"- 区内事故的空间行政区与STATS19原记录不一致{summary['inside_accident_district_code_disagreement']:,}条；这不直接等于原记录错误。", "",
             f"- 上述不一致记录中，距原行政区边界5米内有{summary['district_code_disagreement_within_5m_of_recorded_district']:,}条，保留边缘误差复核。", "",
             "Source: Office for National Statistics licensed under the Open Government Licence v.3.0. Contains OS data © Crown copyright and database right 2024.", "",
             "## 处理边界", "",
             "原始单元、事故及候选匹配没有被删除或改写。另存参考点区内的子集和诱导邻接；边界跨越几何仍保留原形状。边界上多个行政区覆盖时按代码稳定排序选一个，另留多候选标记。",
             "边界数据的地理年份不等于已证实其在历史预测时刻发布可得。本轮用于空间审计；若进入最终特征或研究域需在研究设计中注明。区外事故保持原始行政区代码并进入复核表，不强行挪入伦敦。",
             "单元规模仍应通过道路拓扑与交通工程定义评估，不能根据规划估计数删除单元。", "",
             "产物：`data/processed/boundary_audit_v1/`。", ""]
    (ROOT / "docs/official_boundary_audit.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    print("OFFICIAL BOUNDARY AUDIT COMPLETED")


if __name__ == "__main__":
    main()
