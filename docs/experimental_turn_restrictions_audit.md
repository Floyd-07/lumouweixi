# 实验路径的原始转弯限制核查

针对短环岛实验所有源way重新扫描固定PBF，保存相关restriction类型关系、way原始节点与节点位置。该范围覆盖本原件中引用这些源way的限制关系；不代表地面交通管制完整，也不证明原件裁边之外的关系存在。

目标物理源边921条，目标way 782个，找到782个；相关限制关系61条。原始节点2966/2966；可由原始节点链及几何核验的物理边921条。

| 年份 | 实验候选数 | 原始路径链可还原数 | 有几何/源边方向通过且简单静态检查未发现冲突的链路 | 纳入正式结果 |
| --- | ---: | ---: | ---: | ---: |
| 2024 | 223 | 223 | 20 | 0 |
| 2025 | 223 | 223 | 20 | 0 |

## 检查的具体含义

物理简化边重新还原为原始节点与way有序段，再按候选的部分边里程截取。节点链的长度与几何均须吻合；不能还原的边、自环或多个way共享同一节点段，保留未知，不能无条件通过。
只对明确的单from-way、单to-way、单via-node、无条件通用restriction作静态motorcar证据检查。no_*禁止对应转向，only_*要求对应出口；同way掉头区分返回来路与继续直行。仅在源边方向支持的遍历顺序中汇总，正反结果独立保留。
条件限制、车辆专用标签、via-way、多成员和不支持的例外保持unresolved。车辆profile仅用于静态审计，不代表已决定AADF车辆口径；路径无时间戳，不对时段限制猜测。即使未发现支持范围内冲突，也保持full_turn_legality_verified=False。
only/no规则涉及的via-node转向必须在实际路径中出现；仅附近有关系不当作违规。原始way还原保留简化边内部转向，不只检查简化图节点。

逐年候选状态：

- 2024：`{"edge_direction_incompatible_or_unknown": 119, "no_conflict_in_supported_static_checks": 78, "unresolved": 8}`
- 2025：`{"edge_direction_incompatible_or_unknown": 119, "no_conflict_in_supported_static_checks": 78, "unresolved": 8}`

原始证据、逐物理边还原结果、逐候选正反向检查、关系ID与触发转向节点均保留在 `data/processed/experimental_turn_audit_v1/`。
复现：`.venv/Scripts/python.exe scripts/31_audit_experimental_turn_restrictions.py`（先完成29）。配置 `configs/risk/turn_restriction_audit.json`。
本阶段不重建路线、不改变原始标签、正式阈值或正式链路数量，也未分配交通量。下一步结合端点路口证据及未决关系复核后，再评估实验规则是否适合采纳。
逐链路表与四例复核图：运行 `scripts/32_review_experimental_turn_findings.py`；查看本目录产物的 `link_turn_review_{year}.parquet` 及 `reports/experimental_turn_review_2025.png`。
