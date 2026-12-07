# 13条端点描述证据缺口的原始来源分类

完整扫描固定PBF的9,810,227个原始节点，局部250米内31,085个节点，补全环岛成员后31,102个节点、3,056个highway way、16个显式环岛连通组。保留2024/2025各13条目标链路，不缩减研究范围；250米仅为诊断范围，正式条件仍30米。

| 2025计数点 | 道路 | 起点原文 | 终点原文 | 新增原始见证记录 | 显式环岛连接线索 |
| --- | --- | --- | --- | ---: | --- |
| 17024 | A408 | A4 | A3044 | 0 | [15] |
| 17732 | A217 | B2230 | A232 | 0 | [3] |
| 36803 | A206 | A2204 | A205 | 0 | [14] |
| 46211 | A12 | A118/A127 | MAYLANDS WAY | 0 | [10] |
| 46833 | A232 | A215 | LA Boundary | 0 | [2] |
| 56256 | A21 | B2158 Farnborough Hill | A232 | 0 | [8] |
| 56694 | A316 | B353 | A205 | 0 | [] |
| 56708 | A312 | A311 | A313 | 0 | [13] |
| 58197 | A4 | LA Boundary | A312 | 0 | [0] |
| 6243 | A20 | A205 | A208 | 0 | [9] |
| 6783 | A223 | A211 Maidstone Rd | A2018 | 0 | [7] |
| 7064 | A410 | A409 | A4140 | 0 | [6] |
| 97314 | A206 | Charlton Church Lane | A2204 | 0 | [14] |

2025的26个原始描述包括22个道路编号、2个街名、2个行政边界。每年13条链路中12条有道路编号连接同一显式闭环环岛的线索；CP56694（A316，B353/A205）尚未找到这类闭环线索，需要另查复杂路口结构或原始ref范围。两年共26项环岛配对线索，按端点/描述计数，不是26条道路。

MAYLANDS WAY（CP46211）在全部局部原始同节点证据中仍无精确名称；Charlton Church Lane已有3个精确见证节点，不能把另一端没有该街名解释为街名缺失，其待补的是A2204一端的道路连接证据。相同端点文字在2024记录为CP16746、2025为CP97314，按年度保留原ID，不自动合并为同一计数点或声称已证实ID迁移。

原始同节点证据与显式环岛线索分别报告。环岛线索要求原始roundabout/circular ways按真实节点闭环，目标与交叉道路分别有真实节点接入同一环岛，且官方端点距其≤250米。接入点可能不同，不能当作两条编号道路的同节点见证；尚未核查同一合格路径是否实际到达，也未确立端点描述的整体路口含义。

原始名称只做精确规范化相等；附近名称另存，不据此推断历史改名。行政区边界按官方源单独保留，不把缺节点当作缺边界。各年4种端点/描述配对均保存，未假定MRDB几何顺序就是文字起终顺序。

分类计数：`{"2024": {"explicit_ring_reference_connection_requires_path_replay": 11, "exact_name_gap_and_reference_clues_kept_separate": 1, "raw_reference_gap_persists_without_explicit_ring_clue": 1}, "2025": {"explicit_ring_reference_connection_requires_path_replay": 11, "exact_name_gap_and_reference_clues_kept_separate": 1, "raw_reference_gap_persists_without_explicit_ring_clue": 1}}`。这些是复核类别，不是新通过道路数量。

复现：运行 `scripts/46_triage_missing_endpoint_descriptors.py`，再运行 `scripts/47_review_missing_descriptor_triage.py`。产物 `data/processed/missing_descriptor_triage_v1/`，团队清单 `team_review.csv`；图 `reports/missing_descriptor_triage_2025.png`；重放记录 `reports/missing-descriptor-triage-verification.json`。基线未变、候选未改、采纳0条。
