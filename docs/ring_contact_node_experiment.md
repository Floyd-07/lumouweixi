# 环岛遍历与真实接入节点到达的独立比较

原有正长度环岛源区间检查保留；另查同一静态合格候选首/尾30米是否到达目标编号道路接入对应显式闭环的真实节点。节点ID须一致、在实际截取区间内，且该节点距官方端点及沿路径距相应首尾均≤30米。没有经过环岛way不等于没有到达接入节点；接入证据也不等于遍历环岛。

| 年份 | 计数点 | 原候选/静态合格 | 上轮结构双端候选 | 加接入节点后的双端候选 | 分类 |
| --- | --- | --- | ---: | ---: | --- |
| 2024 | 16746 | 12/4 | 0 | 4 | additional_same_candidate_pair_from_actual_ring_contact |
| 2024 | 17024 | 3/3 | 2 | 2 | previous_ring_traversal_pair_already_supported |
| 2024 | 17732 | 12/1 | 0 | 0 | no_additional_endpoint_evidence_from_ring_contacts |
| 2024 | 36803 | 3/3 | 0 | 0 | contact_added_endpoint_but_same_candidate_pair_incomplete |
| 2024 | 46211 | 4/2 | 0 | 0 | no_additional_endpoint_evidence_from_ring_contacts |
| 2024 | 46833 | 2/2 | 0 | 1 | additional_same_candidate_pair_from_actual_ring_contact |
| 2024 | 56256 | 12/3 | 0 | 3 | additional_same_candidate_pair_from_actual_ring_contact |
| 2024 | 56694 | 12/4 | 0 | 0 | no_additional_endpoint_evidence_from_ring_contacts |
| 2024 | 56708 | 1/1 | 0 | 1 | additional_same_candidate_pair_from_actual_ring_contact |
| 2024 | 58197 | 1/1 | 0 | 0 | no_additional_endpoint_evidence_from_ring_contacts |
| 2024 | 6243 | 12/8 | 2 | 2 | previous_ring_traversal_pair_already_supported |
| 2024 | 6783 | 12/2 | 1 | 1 | previous_ring_traversal_pair_already_supported |
| 2024 | 7064 | 12/8 | 0 | 2 | additional_same_candidate_pair_from_actual_ring_contact |
| 2025 | 17024 | 3/3 | 2 | 2 | previous_ring_traversal_pair_already_supported |
| 2025 | 17732 | 12/1 | 0 | 0 | no_additional_endpoint_evidence_from_ring_contacts |
| 2025 | 36803 | 3/3 | 0 | 0 | contact_added_endpoint_but_same_candidate_pair_incomplete |
| 2025 | 46211 | 4/2 | 0 | 0 | no_additional_endpoint_evidence_from_ring_contacts |
| 2025 | 46833 | 2/2 | 0 | 1 | additional_same_candidate_pair_from_actual_ring_contact |
| 2025 | 56256 | 12/3 | 0 | 3 | additional_same_candidate_pair_from_actual_ring_contact |
| 2025 | 56694 | 12/4 | 0 | 0 | no_additional_endpoint_evidence_from_ring_contacts |
| 2025 | 56708 | 1/1 | 0 | 1 | additional_same_candidate_pair_from_actual_ring_contact |
| 2025 | 58197 | 1/1 | 0 | 0 | no_additional_endpoint_evidence_from_ring_contacts |
| 2025 | 6243 | 12/8 | 2 | 2 | previous_ring_traversal_pair_already_supported |
| 2025 | 6783 | 12/2 | 1 | 1 | previous_ring_traversal_pair_already_supported |
| 2025 | 7064 | 12/8 | 0 | 2 | additional_same_candidate_pair_from_actual_ring_contact |
| 2025 | 97314 | 12/4 | 0 | 4 | additional_same_candidate_pair_from_actual_ring_contact |

年度分类：`{"2024": {"additional_same_candidate_pair_from_actual_ring_contact": 5, "no_additional_endpoint_evidence_from_ring_contacts": 4, "previous_ring_traversal_pair_already_supported": 3, "contact_added_endpoint_but_same_candidate_pair_incomplete": 1}, "2025": {"additional_same_candidate_pair_from_actual_ring_contact": 5, "no_additional_endpoint_evidence_from_ring_contacts": 4, "previous_ring_traversal_pair_already_supported": 3, "contact_added_endpoint_but_same_candidate_pair_incomplete": 1}}`。计数为独立结构实验中的同路径端点证据，不是正式通过道路数或预测准确率。

两年均新增5条同路径双端实验支持：CP46833、56256、56708、7064及2024 CP16746/2025 CP97314；对应合格候选数为1、3、1、2、4。加上上一轮已有的CP17024、6243、6783，这一固定13条样本中有8条具双端结构实验支持。两轮证据分别保留，不修改旧统计。
CP36803只在source_first实际到达环岛节点13919147；同一侧可以对多个文字描述提供整体结构线索，但另一端没有相应证据，不能把同侧两个描述当作双端通过。CP17732、46211、58197及56694没有新增接入证据，原有单端/街名/边界缺口仍保留。

此前6条候选端点窗口没有正长度环岛源区间，仍属有效的遍历检查结果；本轮检查其中是否实际到达同ID接入节点，避免将‘没有遍历’误写为‘没有到达’。附近同坐标不同ID节点不计，区间之外节点不计，跨候选/跨年拼接不计。

新增接入证据只用于对应道路编号与显式环岛结构的独立实验。街名仍须精确原始标签，行政边界仍须实际跨界。是否允许将DfT编号描述解释为整个环岛仍未冻结；完整通行、车辆及历史口径未完成。旧实验、原接口和正式候选保持不变，采纳0条。

复现：`scripts/50_experiment_actual_ring_contact_nodes.py`，再运行来源重放 `scripts/51_verify_actual_ring_contact_nodes.py`。产物 `data/processed/ring_contact_node_experiment_v1/`；图 `reports/ring_contact_node_evidence_2025.png`；验证 `reports/ring-contact-node-verification.json`。
