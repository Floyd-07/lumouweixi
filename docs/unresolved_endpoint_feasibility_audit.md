# 剩余两条A4链路：原始端点证据与搜索长度下界

扫描固定PBF全部原始节点，并提取官方端点250米内原始节点的关联highway ways及显式roundabout/circular连通组。该范围补查简化前节点，250米仅是诊断搜索范围，正式证据条件仍30米。

| 年份 | 计数点 | 搜索停止 | 已枚举 | 后续道路长度下界(m) | 几何允许最大长度(m) | 后续均因长度不合格 |
| --- | --- | --- | ---: | ---: | ---: | --- |
| 2024 | 36120 | search_length_budget | 24 | 3473.56 | 1800.0 | True |
| 2024 | 46121 | exhausted_reference_paths | 1 | 无后续路径 | 840.0 | False |
| 2025 | 36120 | search_length_budget | 24 | 3473.56 | 1800.0 | True |
| 2025 | 46121 | exhausted_reference_paths | 1 | 无后续路径 | 840.0 | False |

最短简单路径按含两端吸附的总权重非递减枚举；每端吸附≤30米，因此首个被长度预算拒绝的路径总权重减60米，是它及其后所有路径的道路长度下界。下界超过原几何允许最大长度时，仅扩大搜索预算无法增加几何合格候选。此结论限同一图、同一端点吸附和当前路径定义，不声称完整道路图穷尽。

端点配对的必要条件仅检查相应类型30米内是否存在原始见证；有见证不代表实际路径到达，缺见证也不等于官方路口描述错误。高速出口或大型环岛可能需要路口整体定义，不能自动拿远处节点替换端点，也不能自动修改道路编号。

原始证据、必要条件表、长度下界和附近显式环岛组位于 `data/processed/unresolved_endpoint_feasibility_v1/`。复现：`.venv/Scripts/python.exe scripts/40_audit_unresolved_endpoint_feasibility.py`。未更改正式基线、端点阈值或交通量。

## 原始来源读回与路口结构复核

扫描9,810,227个原始节点，局部及完整环岛成员节点共5,010个、原始highway ways共607个。16项端点/描述检查从保存来源重放通过，两年的双端必要条件均未满足；未发现未保留在简化图中的新增描述见证。

| 2025计数点/描述 | 官方端点侧 | 最近原始见证距离(m) | 30米内必要证据 |
| --- | --- | ---: | --- |
| 36120 / A3002 | source_first | 5.56 | True |
| 36120 / M4 J2 | source_last | 205.99 | False |
| 46121 / A316 roundabout | source_first | 194.10 | False |

CP46121的官方首端距原始显式环岛组约23.30米；成员原名为["Hogarth Roundabout"]。原始A4/A316共用节点距官方端点约194.10米，节点是否属于环岛组：False。已保存A316与环岛真实共用节点ID：[24952339, 1681545654, 1715004787, 1715004875]。这表明单个编号共用节点与环岛整体不是同一对象，不能将当前失败直接解释为道路不相连。环岛整体定义仍未采纳。

复核图：`reports/unresolved_junction_evidence_2025.png`；结构清单：`data/processed/unresolved_endpoint_feasibility_v1/junction_structure_review.csv`；重放记录：`reports/unresolved-endpoint-verification.json`。

复现图与读回检查：`.venv/Scripts/python.exe scripts/41_review_unresolved_junction_evidence.py`。没有采用平面交点作为连接，不补写缺失编号或层高；原始桥隧、访问限制及其他标签保留供后续口径核查。
