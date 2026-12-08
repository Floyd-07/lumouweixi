# CP92072（A117）分方向AADF口径复核

DfT官方元数据将AADF by direction定义为按行驶方向拆分的年度日均流量；方向代码`N`为North、`S`为South，年度方向值可以合并为总流量。元数据没有说明这些方向代码如何对应本计数点的两个文字端点或OSM单行way的node顺序。[DfT方向AADF元数据](https://data.dft.gov.uk/gb-traffic-matrix/aadf-majorroads-dir-metadata.pdf#page=4)

本地固定DfT原件中，CP92072在2020–2025每年都有一条N和一条S方向记录，二者与年度总AADF之和差异均不超过2辆/日；2022差1辆，其余5年完全相等。2022为Counted/Manual count；2020、2021、2023、2024、2025均为Estimated，其中2020、2021、2023–2025均标记“使用上一年本链路AADF估算”。

| 年份 | 年总AADF | N | S | N+S与年总差 | 方法 |
| --- | ---: | ---: | ---: | ---: | --- |
| 2020 | 8,151 | 4,499 | 3,652 | 0 | Estimated |
| 2021 | 8,767 | 4,841 | 3,926 | 0 | Estimated |
| 2022 | 12,428 | 6,760 | 5,669 | +1 | Counted / Manual count |
| 2023 | 12,435 | 6,763 | 5,672 | 0 | Estimated |
| 2024 | 12,405 | 6,745 | 5,660 | 0 | Estimated |
| 2025 | 12,309 | 6,692 | 5,617 | 0 | Estimated |

这证明DfT对该计数点提供了南北两个方向的流量；不能仅凭N/S字母或端点坐标序列把N/S流量分配给某一条OSM单行way。A117七条反向候选继续未采纳，未将年总或分方向AADF赋给路线。官方下载说明亦提醒单条道路链路的流量估计可能不够稳健，且Estimated应谨慎使用。[DfT数据下载与质量说明](https://roadtraffic.dft.gov.uk/downloads)

复现：`.venv/Scripts/python.exe scripts/63_audit_cp92072_aadf_directions.py`。原始年度表、方向表与计数点元数据均按`docs/external_sources_manifest.json`登记SHA256核验；逐年结果与审计位于`data/processed/cp92072_aadf_direction_audit_v1/`。
