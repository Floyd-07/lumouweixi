# 2025 年伦敦事故坐标审计

检查时间（Asia/Shanghai）：2026-12-06T16:48:18.967521+08:00

- 输入记录：20,869 条，SHA256：`edda61a6916d9a6c7652461c31d5d3ba7038ad07cf3be181afe3378a02a69b1a`。
- 使用 British National Grid / EPSG:27700；坐标为米，适合距离计算。
- 可用网格坐标：20,869 条；缺失或无效：0 条。
- Easting 范围：503758.0 至 559358.0 米。
- Northing 范围：156032.0 至 200890.0 米。
- 落入宽松伦敦范围：20,869 条；超出：0 条。
- 与官方经纬度交叉核验：20,869 对；超过舍入容差：0 条。
- 输出读回验证通过：GeoParquet 和 GeoPackage 均保留全部事故行与 EPSG:27700 CRS。

## 输出文件

- 完整属性空间点：`data/processed/london_collision_points_2025.parquet`。
- GIS 查看图层：`data/processed/london_collision_points_2025.gpkg`，图层名 `collision_points_2025`。
- 结构化结果：`reports/coordinate-audit-2025.json`。

## 边界

宽松包围范围只用于发现明显坐标错位，不代替 ONS 官方边界裁切。点图层也不代表已完成路段或路口匹配。下一步用固定版本 OSM 道路快照生成道路单元，并评估最近距离、第二近距离与匹配歧义。
