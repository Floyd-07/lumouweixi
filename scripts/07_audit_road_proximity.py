"""事故点到道路几何的初步覆盖审计；不等于路口/路段单元的最终匹配。"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

ROOT = Path(__file__).resolve().parents[1]
SEARCH_RADIUS_M = 50.0
DISTANCE_THRESHOLDS_M = [10, 20, 30, 50]


def distinct_road_geometries(edges: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """消除同一OSM道路的往返方向副本，保留不同来源的重叠道路。"""
    result = edges.reset_index().copy()
    if result.crs.to_epsg() != 27700:
        raise ValueError("道路几何必须为 EPSG:27700")
    if result.empty:
        raise ValueError("道路表为空，不能运行覆盖审计")
    geometry_keys = shapely.to_wkb(shapely.normalize(result.geometry.array), hex=True)
    # OSM来源不同或跨层属性不同的重叠几何不合并。
    result["_geometry_key"] = geometry_keys
    keys = ["_geometry_key"]
    for column in ["osmid", "bridge", "tunnel"]:
        if column in result:
            result[column] = result[column].map(
                lambda value: json.dumps(sorted(value), default=str)
                if isinstance(value, (list, tuple)) else str(value)
            )
            keys.append(column)
    result = result.drop_duplicates(subset=keys).reset_index(drop=True)
    result["road_geometry_id"] = np.arange(len(result))
    return result.drop(columns="_geometry_key")


def audit_proximity(points: gpd.GeoDataFrame, roads: gpd.GeoDataFrame) -> pd.DataFrame:
    if points.crs.to_epsg() != 27700 or roads.crs.to_epsg() != 27700:
        raise ValueError("点与道路必须使用 EPSG:27700 米制坐标")
    points = points.reset_index(drop=True)
    roads = roads.reset_index(drop=True)
    result = pd.DataFrame({"collision_index": points["collision_index"].astype("string")})
    result["nearest_road_geometry_id"] = pd.Series(pd.NA, index=result.index, dtype="Int64")
    result["nearest_distance_m"] = np.nan
    result["second_distance_m_within_50m"] = np.nan
    result["candidate_geometries_within_50m"] = 0
    result["distance_ratio_d1_d2"] = np.nan
    if roads.empty:
        raise ValueError("没有可用道路几何")

    print("[道路覆盖] 查询每起事故50米内的不同道路几何", flush=True)
    point_indices, road_indices = roads.sindex.query(
        points.geometry, predicate="dwithin", distance=SEARCH_RADIUS_M
    )
    if len(point_indices):
        distances = shapely.distance(
            points.geometry.array.take(point_indices), roads.geometry.array.take(road_indices)
        )
        candidates = pd.DataFrame({
            "row": point_indices, "road": road_indices, "distance": distances,
        }).sort_values(["row", "distance", "road"], kind="stable")
        grouped = candidates.groupby("row", sort=False)
        first = grouped.head(1).set_index("row")
        second = candidates.loc[grouped.cumcount().eq(1)].set_index("row")
        result.loc[first.index, "nearest_distance_m"] = first["distance"]
        result.loc[first.index, "nearest_road_geometry_id"] = roads.loc[
            first["road"].to_numpy(), "road_geometry_id"
        ].to_numpy()
        result.loc[second.index, "second_distance_m_within_50m"] = second["distance"]
        counts = grouped.size()
        result.loc[counts.index, "candidate_geometries_within_50m"] = counts.to_numpy()
        denominator = result["second_distance_m_within_50m"]
        both_zero = denominator.eq(0) & result["nearest_distance_m"].eq(0)
        result["distance_ratio_d1_d2"] = result["nearest_distance_m"].div(
            denominator.where(denominator.gt(0))
        )
        result.loc[both_zero, "distance_ratio_d1_d2"] = 1.0
    for threshold in DISTANCE_THRESHOLDS_M:
        result[f"has_road_within_{threshold}m"] = result["nearest_distance_m"].le(threshold)
    result["geometry_available"] = points.geometry.notna() & ~points.geometry.is_empty
    return result


def main() -> None:
    points_path = ROOT / "data/processed/london_collision_points_2025.parquet"
    edges_path = ROOT / "data/processed/osm_20250101/road_edges.parquet"
    audit_path = ROOT / "data/processed/osm_20250101/road_graph_audit.json"
    points = gpd.read_parquet(points_path)
    edges = gpd.read_parquet(edges_path)
    roads = distinct_road_geometries(edges)
    result = audit_proximity(points, roads)
    output = ROOT / "data/processed/london_road_proximity_2025.parquet"
    result.to_parquet(output, index=False)
    result.loc[~result["has_road_within_50m"]].to_csv(
        ROOT / "data/processed/london_no_road_within_50m_2025.csv",
        index=False, encoding="utf-8-sig",
    )
    snapshot = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    graph_audit = json.loads(audit_path.read_text(encoding="utf-8"))
    summary = {
        "rows": len(result),
        "directed_edges": len(edges),
        "distinct_road_geometries": len(roads),
        "snapshot_replication_timestamp": snapshot["pbf_contents"]["header"].get(
            "osmosis_replication_timestamp"
        ),
        "search_radius_m": SEARCH_RADIUS_M,
        "coverage": {
            str(threshold): {
                "count": int(result[f"has_road_within_{threshold}m"].sum()),
                "fraction_of_all_records": float(result[f"has_road_within_{threshold}m"].mean()),
            }
            for threshold in DISTANCE_THRESHOLDS_M
        },
        "nearest_distance_quantiles_m_among_candidates": {
            str(q): float(result["nearest_distance_m"].quantile(q))
            for q in [0, 0.5, 0.9, 0.95, 0.99, 1]
        },
        "no_road_within_50m": int((~result["has_road_within_50m"]).sum()),
        "multiple_candidates_within_50m": int(result["candidate_geometries_within_50m"].gt(1).sum()),
        "nearest_distance_ties_within_0_01m": int(
            (result["second_distance_m_within_50m"] - result["nearest_distance_m"]).le(0.01).sum()
        ),
        "second_distance_is_censored_at_50m": True,
        "road_unit_matching_completed": False,
        "note": "只审计点到道路几何距离；路口附近多条道路同距是预期现象。没有方向、层高或官方边界裁切验证，不可直接作训练标签。",
    }
    (ROOT / "reports/road-proximity-2025.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# 2025 年伦敦道路图与事故邻近覆盖审计", "",
        f"固定快照数据截止：{summary['snapshot_replication_timestamp']}；源文件SHA256：`{snapshot['sha256']}`。", "",
        "## 道路图", "",
        f"- 原始机动车道路节点：{graph_audit['raw_nodes']:,}；原始有向边：{graph_audit['raw_directed_edges']:,}。",
        f"- 简化节点：{graph_audit['simplified_nodes']:,}；简化有向边：{graph_audit['simplified_directed_edges']:,}。",
        f"- 保留弱连通分量：{graph_audit['weakly_connected_components']:,}；坐标系 EPSG:27700，单位米。",
        f"- 去除同源同几何的往返方向副本后，共 {len(roads):,} 条道路几何用于覆盖审计。", "",
        "## 事故到道路几何的初步覆盖", "",
        "| 距离阈值 | 覆盖事故记录 | 占全部记录比例 |",
        "| --- | ---: | ---: |",
    ]
    for threshold, record in summary["coverage"].items():
        lines.append(f"| {threshold} 米 | {record['count']:,} | {record['fraction_of_all_records']:.2%} |")
    lines.extend([
        "", f"50米内没有候选道路：{summary['no_road_within_50m']:,} 条。",
        f"50米内存在多个候选道路：{summary['multiple_candidates_within_50m']:,} 条。",
        f"最邻近两条道路距离差不超过0.01米：{summary['nearest_distance_ties_within_0_01m']:,} 条。", "",
        "## 解释范围", "",
        "这是道路几何覆盖诊断，不是最终道路单元匹配率。原始事故行全部保留；第二近距离只在50米候选范围内搜索，缺值不表示没有其他道路。路口处同距多候选不能直接作为低质量误差剔除。",
        "",
        "快照晚于2025年1月1日零点；首日数据及后续多年训练需按历史可得性方案处理。本次还没有选择训练/测试年份。下一步完成路口合并与道路单元切分，再评估最终匹配质量。",
        "",
        "尚未取得官方行政边界，不宣称已完成边界内外验证。OSM路网拓扑与方向在GraphML中保留；桥隧、平行道路等仍需检查。",
        "",
        "结构化结果：`reports/road-proximity-2025.json`。逐事故诊断：`data/processed/london_road_proximity_2025.parquet`。", "",
    ])
    (ROOT / "docs/road_graph_audit_2025.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("ROAD PROXIMITY AUDIT COMPLETED")


if __name__ == "__main__":
    main()
