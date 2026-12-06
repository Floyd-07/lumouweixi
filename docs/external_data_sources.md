# 官方边界与交通量来源

## ONS行政区边界

选择2024年12月伦敦33区BFE完整精度范围，不使用海岸线裁切的简化边界代替完整研究范围。

- 官方发布页：https://www.arcgis.com/home/item.html?id=a4d56f9755be48b0a78c120e499fa9df
- 发布者：ONSGeography_data；服务URL、字段、请求和返回原件哈希见 `london_boundary_manifest.json`。
- 原件：`data/raw/boundary/ons_london_lad_dec2024_bfe.geojson`。
- 行政区编号：`LAD24CD`；名称：`LAD24NM`；伦敦代码前缀`E09`；共33个代码。
- 许可：https://www.ons.gov.uk/methodology/geography/licences 。
- Source: Office for National Statistics licensed under the Open Government Licence v.3.0.
- Contains OS data © Crown copyright and database right 2024.

地理年份与预测时刻可得性分开：本次是空间审计，还没有确认这个下载版本在每个历史预测起点的发布状态。不覆盖或删除原始道路单元；另存参考点归属及边缘复核清单。

## DfT伦敦道路交通量

- 官方下载入口：https://roadtraffic.dft.gov.uk/regions/E12000007
- 定义与质量说明：https://roadtraffic.dft.gov.uk/about
- 原始文件URL、字节数、下载时间、Last-Modified与SHA256登记在 `external_sources_manifest.json`。AADF及分方向大文件额外记录GCS MD5，并在分块组装时比对；首个计数点元数据文件记录本地SHA256及下载大小，尚未进行源站独立MD5比对。
- `dft_countpoints_region_id_6.csv`：计数点元数据，共3,665行。
- `dft_aadf_region_id_6.csv`：按计数点、年汇总的AADF，共56,321行，2000–2025年。
- `dft_aadfbydirection_region_id_6.csv`：分方向AADF，共104,226行，2000–2025年。
- 原件保留于 `data/raw/aadf/`，不手工去重、不改坐标，不进入Git。

DfT说明区分Counted与Estimated，并保留详细估算方法。AADF是全年平均日车辆数，不是每个预测小时的实际流量。官方当前说明本网站使用2026年5月20日发布的数据；不能把当前修订的历史年份记录直接当作当年起点已发布的输入。

本次只生成空间候选关联，尚未校验道路名、路口主次进口道、方向或层高；点覆盖比例不能代表整条DfT道路链路暴露量的覆盖比例。真实暴露量匹配方案需和李谷涛的EB-SPF设定对齐。

## 复现

在已完成道路单元和事故空间点后运行：

```powershell
.\.venv\Scripts\python.exe scripts/run_external_audit.py
```

下载器保留下载原件，使用官方GCS generation固定同次分块版本并用MD5验证组装，再记录SHA256。边界查询会检查发布者、字段、33区完整返回及有效几何。原件已存在时校验与登记一致性；若需获取新版，应单独登记新版本，不能覆盖本次数据。

结果报告：`official_boundary_audit.md`、`aadf_coverage_audit.md`；产物位于 `data/processed/boundary_audit_v1`、`data/processed/aadf_audit_v1`。
