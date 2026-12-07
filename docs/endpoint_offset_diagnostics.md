# 端点位置差异与搜索距离诊断

在原有25条短环岛实验上比较30/50/100/250米的证据搜索窗口；正式端点、计数点与路径匹配距离仍30米。没有重新生成候选、补写名称或把扩大窗口的结果纳入正式链路。

| 年份 | 原30米双端证据链路 | 50米诊断 | 100米诊断 | 250米诊断 |
| --- | ---: | ---: | ---: | ---: |
| 2024 | 5 | 5 | 5 | 5 |
| 2025 | 5 | 5 | 5 | 5 |

## 原始证据与限制

道路编号和街名仍要求原始way在同一个真实节点连接，街名仍为完整精确名称，不使用编辑距离或缩写猜测。候选还必须实际经过该节点，沿路径距相应首/尾不超过诊断阈值。扩大搜索发现附近路口但不在同一合格路径上的情况单列。
行政边界继续使用官方ONS 2024年12月边界，要求路径相应首/尾窗口与边界相交；明确坐标只验证位置。30米结果必须与上一阶段逐链路名单完全一致，扩大搜索不能悄悄改变基线。
相似或不同街名只列原始标签和way/node ID供查看，不作自动采纳，不把当期名称差异推断为历史改名。未找到证据仅表示在当前原件与搜索范围内未找到，不能证明路口不存在。

逐年原因分类：

- 2024：`{"descriptor_pair_not_found_in_250m_search": 13, "both_endpoint_evidence_at_baseline_distance_manual_review_open": 5, "nearby_descriptor_pair_exists_but_not_same_qualified_path": 4, "geometry_or_direction_checks_incomplete": 3}`
- 2025：`{"descriptor_pair_not_found_in_250m_search": 13, "both_endpoint_evidence_at_baseline_distance_manual_review_open": 5, "nearby_descriptor_pair_exists_but_not_same_qualified_path": 4, "geometry_or_direction_checks_incomplete": 3}`

产物 `data/processed/endpoint_offset_diagnostics_v1/`：原始way/node标签、每个端点与描述的最近证据距离、原始街名清单、逐候选距离比较和逐链路诊断。
复现：`.venv/Scripts/python.exe scripts/37_diagnose_endpoint_offsets.py`。正式阈值与交通量赋值无变更；诊断距离更大不等于匹配准确率提高。
