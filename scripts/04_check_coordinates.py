"""审计伦敦事故的 EPSG:27700 网格坐标，并导出可空间查询的点图层。"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import Transformer
from shapely.geometry import Point

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "data" / "processed" / "london_collisions_2025_with_time.parquet"
OUTPUT_DIR = ROOT / "data" / "processed"
PARQUET_OUTPUT = OUTPUT_DIR / "london_collision_points_2025.parquet"
GPKG_OUTPUT = OUTPUT_DIR / "london_collision_points_2025.gpkg"
REPORT_JSON = ROOT / "reports" / "coordinate-audit-2025.json"
REPORT_MD = ROOT / "docs" / "coordinate_audit_2025.md"

# 宽松包围范围只用于发现明显错位；真正的伦敦边界包含外缘，应再用官方边界复核。
LONDON_EPSG27700_BOUNDS = (450_000, 100_000, 620_000, 270_000)
# STATS19 经纬度保留到小数点后五位，约为米级精度。
ROUNDED_DEGREE_TOLERANCE = 0.000011


def main() -> None:
    if not INPUT.exists():
        raise FileNotFoundError(f"缺少已完成时区检查的数据：{INPUT}")

    data = pd.read_parquet(INPUT)
    x = pd.to_numeric(data["location_easting_osgr"], errors="coerce")
    y = pd.to_numeric(data["location_northing_osgr"], errors="coerce")
    lon = pd.to_numeric(data["longitude"], errors="coerce")
    lat = pd.to_numeric(data["latitude"], errors="coerce")

    valid_grid = x.notna() & y.notna() & np.isfinite(x) & np.isfinite(y)
    invalid_grid = ~valid_grid
    bounds = LONDON_EPSG27700_BOUNDS
    inside_broad_bounds = (
        valid_grid
        & x.between(bounds[0], bounds[2])
        & y.between(bounds[1], bounds[3])
    )
    outside_broad_bounds = valid_grid & ~inside_broad_bounds

    # 只对有网格坐标的记录做反投影，再与官方经纬度作舍入精度内的交叉核验。
    transformer = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)
    calculated_lon = pd.Series(np.nan, index=data.index, dtype="float64")
    calculated_lat = pd.Series(np.nan, index=data.index, dtype="float64")
    if valid_grid.any():
        lon_values, lat_values = transformer.transform(
            x.loc[valid_grid].to_numpy(), y.loc[valid_grid].to_numpy()
        )
        calculated_lon.loc[valid_grid] = lon_values
        calculated_lat.loc[valid_grid] = lat_values

    comparable = valid_grid & lon.notna() & lat.notna()
    delta_lon = (calculated_lon - lon).abs()
    delta_lat = (calculated_lat - lat).abs()
    inconsistent = comparable & (
        (delta_lon > ROUNDED_DEGREE_TOLERANCE)
        | (delta_lat > ROUNDED_DEGREE_TOLERANCE)
    )

    print(f"事故记录数：{len(data):,}")
    print(f"网格坐标可转为数字：{int(valid_grid.sum()):,}")
    print(f"网格坐标缺失或无效：{int(invalid_grid.sum()):,}")
    print(f"落入伦敦宽松检查范围：{int(inside_broad_bounds.sum()):,}")
    print(f"超出伦敦宽松检查范围：{int(outside_broad_bounds.sum()):,}")
    print(
        "投影与原始经纬度不一致（超过约米级舍入容差）："
        f"{int(inconsistent.sum()):,}"
    )
    if valid_grid.any():
        print(
            "Easting 范围（米）："
            f"{x.loc[valid_grid].min():.1f} 至 {x.loc[valid_grid].max():.1f}"
        )
        print(
            "Northing 范围（米）："
            f"{y.loc[valid_grid].min():.1f} 至 {y.loc[valid_grid].max():.1f}"
        )

    issue_mask = invalid_grid | outside_broad_bounds | inconsistent
    issue_columns = [
        "collision_index",
        "location_easting_osgr",
        "location_northing_osgr",
        "longitude",
        "latitude",
    ]
    print("\n需要进一步核对的记录（最多10条）：")
    issues = data.loc[issue_mask, issue_columns].head(10)
    print(issues.to_string(index=False) if not issues.empty else "无")

    # 保留全部原始事故行；缺坐标的行以空几何保留，当前数据中预期为零。
    geometries = [
        Point(float(easting), float(northing)) if is_valid else None
        for easting, northing, is_valid in zip(x, y, valid_grid)
    ]
    points = gpd.GeoDataFrame(data.copy(), geometry=geometries, crs="EPSG:27700")
    points["coordinate_invalid"] = invalid_grid
    points["coordinate_outside_broad_bounds"] = outside_broad_bounds
    points["coordinate_inconsistent"] = inconsistent

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_JSON.parent.mkdir(parents=True, exist_ok=True)
    REPORT_MD.parent.mkdir(parents=True, exist_ok=True)
    points.to_parquet(PARQUET_OUTPUT, index=False)

    # GeoPackage 用于 QGIS 等 GIS 软件查看；保留关键字段与几何，完整属性在 GeoParquet 中。
    gpkg_fields = [
        "collision_index",
        "collision_year",
        "date",
        "time",
        "collision_severity",
        "local_authority_ons_district",
        "time_parse_failed",
        "time_needs_review",
        "coordinate_invalid",
        "coordinate_outside_broad_bounds",
        "coordinate_inconsistent",
        "geometry",
    ]
    points[gpkg_fields].to_file(
        GPKG_OUTPUT,
        layer="collision_points_2025",
        driver="GPKG",
        index=False,
    )

    # 验证输出记录数、CRS、点数及用于距离匹配的投影单位。
    parquet_roundtrip = gpd.read_parquet(PARQUET_OUTPUT)
    gpkg_roundtrip = gpd.read_file(GPKG_OUTPUT, layer="collision_points_2025")
    if len(parquet_roundtrip) != len(data) or len(gpkg_roundtrip) != len(data):
        raise AssertionError("空间文件读回后的记录数与输入不一致")
    if parquet_roundtrip.crs.to_epsg() != 27700 or gpkg_roundtrip.crs.to_epsg() != 27700:
        raise AssertionError("输出坐标系不是 EPSG:27700")
    if int(parquet_roundtrip.geometry.notna().sum()) != int(valid_grid.sum()):
        raise AssertionError("输出点数量与有效网格坐标数量不一致")

    with INPUT.open("rb") as source_stream:
        source_hash = hashlib.file_digest(source_stream, "sha256").hexdigest()
    checked_at = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
    result = {
        "checked_at_asia_shanghai": checked_at,
        "source_file": INPUT.relative_to(ROOT).as_posix(),
        "source_sha256": source_hash,
        "rows": len(data),
        "crs": "EPSG:27700",
        "linear_unit": "metre",
        "grid_valid_rows": int(valid_grid.sum()),
        "grid_invalid_rows": int(invalid_grid.sum()),
        "broad_london_bounds_epsg27700": list(bounds),
        "inside_broad_london_bounds_rows": int(inside_broad_bounds.sum()),
        "outside_broad_london_bounds_rows": int(outside_broad_bounds.sum()),
        "coordinate_pairs_checked_against_rounded_wgs84": int(comparable.sum()),
        "rounded_degree_tolerance": ROUNDED_DEGREE_TOLERANCE,
        "projection_inconsistency_rows": int(inconsistent.sum()),
        "easting_range_m": [float(x.loc[valid_grid].min()), float(x.loc[valid_grid].max())],
        "northing_range_m": [float(y.loc[valid_grid].min()), float(y.loc[valid_grid].max())],
        "output_geoparquet": PARQUET_OUTPUT.relative_to(ROOT).as_posix(),
        "output_geopackage": GPKG_OUTPUT.relative_to(ROOT).as_posix(),
        "geoparquet_roundtrip_rows": len(parquet_roundtrip),
        "geopackage_roundtrip_rows": len(gpkg_roundtrip),
        "geometries_written": int(parquet_roundtrip.geometry.notna().sum()),
        "scope_note": "坐标点审计与导出完成；宽松范围不是官方边界验证，且不等于事故已匹配到道路单元。",
    }
    REPORT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    md = [
        "# 2025 年伦敦事故坐标审计",
        "",
        f"检查时间（Asia/Shanghai）：{checked_at}",
        "",
        f"- 输入记录：{len(data):,} 条，SHA256：`{source_hash}`。",
        "- 使用 British National Grid / EPSG:27700；坐标为米，适合距离计算。",
        f"- 可用网格坐标：{int(valid_grid.sum()):,} 条；缺失或无效：{int(invalid_grid.sum()):,} 条。",
        f"- Easting 范围：{result['easting_range_m'][0]:.1f} 至 {result['easting_range_m'][1]:.1f} 米。",
        f"- Northing 范围：{result['northing_range_m'][0]:.1f} 至 {result['northing_range_m'][1]:.1f} 米。",
        f"- 落入宽松伦敦范围：{int(inside_broad_bounds.sum()):,} 条；超出：{int(outside_broad_bounds.sum()):,} 条。",
        f"- 与官方经纬度交叉核验：{int(comparable.sum()):,} 对；超过舍入容差：{int(inconsistent.sum()):,} 条。",
        "- 输出读回验证通过：GeoParquet 和 GeoPackage 均保留全部事故行与 EPSG:27700 CRS。",
        "",
        "## 输出文件",
        "",
        f"- 完整属性空间点：`{PARQUET_OUTPUT.relative_to(ROOT).as_posix()}`。",
        f"- GIS 查看图层：`{GPKG_OUTPUT.relative_to(ROOT).as_posix()}`，图层名 `collision_points_2025`。",
        "- 结构化结果：`reports/coordinate-audit-2025.json`。",
        "",
        "## 边界",
        "",
        "宽松包围范围只用于发现明显坐标错位，不代替 ONS 官方边界裁切。点图层也不代表已完成路段或路口匹配。下一步用固定版本 OSM 道路快照生成道路单元，并评估最近距离、第二近距离与匹配歧义。",
        "",
    ]
    REPORT_MD.write_text("\n".join(md), encoding="utf-8")

    print(f"\n空间点 GeoParquet：{PARQUET_OUTPUT}")
    print(f"GIS 图层 GeoPackage：{GPKG_OUTPUT}")
    print(f"审计报告：{REPORT_MD}")
    print("COORDINATE AUDIT COMPLETED")


if __name__ == "__main__":
    main()
