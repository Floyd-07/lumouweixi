# 同一候选路径的环岛实际到达实验

对两年各13条缺口链路保持原候选、静态合格判断和30米条件，核查候选首尾30米的实际原始源way区间是否属于对应显式闭环。原始同节点/街名与行政边界实际跨界沿用原规则，只有道路编号增加独立结构证据；道路编号文字是否允许解释为环岛整体尚未确认。

| 年份 | 计数点 | 原候选/静态合格 | 原双端候选 | 结构实验双端候选 | 诊断 |
| --- | --- | --- | ---: | ---: | --- |
| 2024 | 16746 | 12/4 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |
| 2024 | 17024 | 3/3 | 0 | 2 | same_qualified_candidate_pair_supported_in_structure_experiment |
| 2024 | 17732 | 12/1 | 0 | 0 | structure_added_endpoint_but_same_candidate_pair_incomplete |
| 2024 | 36803 | 3/3 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |
| 2024 | 46211 | 4/2 | 0 | 0 | structure_added_endpoint_but_same_candidate_pair_incomplete |
| 2024 | 46833 | 2/2 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |
| 2024 | 56256 | 12/3 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |
| 2024 | 56694 | 12/4 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |
| 2024 | 56708 | 1/1 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |
| 2024 | 58197 | 1/1 | 0 | 0 | structure_added_endpoint_but_same_candidate_pair_incomplete |
| 2024 | 6243 | 12/8 | 0 | 2 | same_qualified_candidate_pair_supported_in_structure_experiment |
| 2024 | 6783 | 12/2 | 0 | 1 | same_qualified_candidate_pair_supported_in_structure_experiment |
| 2024 | 7064 | 12/8 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |
| 2025 | 17024 | 3/3 | 0 | 2 | same_qualified_candidate_pair_supported_in_structure_experiment |
| 2025 | 17732 | 12/1 | 0 | 0 | structure_added_endpoint_but_same_candidate_pair_incomplete |
| 2025 | 36803 | 3/3 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |
| 2025 | 46211 | 4/2 | 0 | 0 | structure_added_endpoint_but_same_candidate_pair_incomplete |
| 2025 | 46833 | 2/2 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |
| 2025 | 56256 | 12/3 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |
| 2025 | 56694 | 12/4 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |
| 2025 | 56708 | 1/1 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |
| 2025 | 58197 | 1/1 | 0 | 0 | structure_added_endpoint_but_same_candidate_pair_incomplete |
| 2025 | 6243 | 12/8 | 0 | 2 | same_qualified_candidate_pair_supported_in_structure_experiment |
| 2025 | 6783 | 12/2 | 0 | 1 | same_qualified_candidate_pair_supported_in_structure_experiment |
| 2025 | 7064 | 12/8 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |
| 2025 | 97314 | 12/4 | 0 | 0 | no_additional_endpoint_support_in_qualified_candidates |

年度分类：`{"2024": {"no_additional_endpoint_support_in_qualified_candidates": 7, "same_qualified_candidate_pair_supported_in_structure_experiment": 3, "structure_added_endpoint_but_same_candidate_pair_incomplete": 3}, "2025": {"no_additional_endpoint_support_in_qualified_candidates": 7, "same_qualified_candidate_pair_supported_in_structure_experiment": 3, "structure_added_endpoint_but_same_candidate_pair_incomplete": 3}}`。结构实验双端候选数量不是新通过正式道路数，更不是准确率或暴露量覆盖率。

两年结果一致：CP17024（A408）、6243（A20）、6783（A223）各有同一静态合格候选的双端结构实验支持，候选数分别2、2、1；CP17732、46211、58197只新增一端支持；其余7条没有新增端点支持。CP36803、46833、56256、56708、7064及2024 CP16746/2025 CP97314的附近环岛没有进入相应候选端点30米实际源区间。CP56694没有对应显式闭环线索。

环岛证据必须同时满足：原始way为显式闭环，目标及描述交叉编号道路有真实接入节点，官方端点距该环岛≤30米，该候选首/尾30米有实际原始环岛源区间。附近环岛、路径中部经过或不同道路平面相交不计。两端必须在同一静态合格候选上成立，不能把不同路径或不同年份的端点证据拼接。

MAYLANDS WAY仍只接受精确原始名称，环岛连接不能替代街名证据；行政边界仍要求实际相交，不因附近有环岛而放宽。CP56694没有对应闭环线索，保持单独缺口。2024 CP16746与2025 CP97314分别保留原ID，不建立跨年等价。

复现：`.venv/Scripts/python.exe scripts/48_experiment_ring_path_endpoint_evidence.py`。产物 `data/processed/ring_path_evidence_experiment_v1/`；逐候选端点与实际环岛源重叠明细、`team_link_review.csv`。来源独立重放：`scripts/49_verify_ring_path_endpoint_evidence.py`；记录 `reports/ring-path-evidence-verification.json`；四例图 `reports/ring_path_endpoint_evidence_2025.png`。未改候选、正式规则或交通量，采纳0条。
