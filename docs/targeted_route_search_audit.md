# 四条链路的路径枚举上限比较

保持官方端点吸附30米、原有道路编号及相同已核验短环岛连接源边，独立比较每编号12/120条候选上限。新增候选重新从原始way节点还原，并补查全部相关限制关系；不把原有候选的静态检查直接继承给新候选。

| 年份 | 计数点 | 12条上限保存候选 | 120条上限保存候选 | 原/新合格候选 | 新搜索穷尽 | 同一合格候选双端证据30m/250m |
| --- | --- | ---: | ---: | --- | --- | --- |
| 2024 | 17676 | 12 | 42 | 4/12 | True | True/True |
| 2024 | 36120 | 12 | 24 | 5/6 | False | False/False |
| 2024 | 46121 | 1 | 1 | 1/1 | True | False/False |
| 2024 | 46817 | 12 | 36 | 5/12 | True | True/True |
| 2025 | 17676 | 12 | 42 | 4/12 | True | True/True |
| 2025 | 36120 | 12 | 24 | 5/6 | False | False/False |
| 2025 | 46121 | 1 | 1 | 1/1 | True | False/False |
| 2025 | 46817 | 12 | 36 | 5/12 | True | True/True |

合格候选仅指通过原几何、源边方向、原始节点链及支持范围内静态禁转检查，不等于完整合法通行或最终链路。新候选仍不采纳、不赋交通量。
双端30米证据与250米诊断分别报告；后者不能替代正式阈值。穷尽只限当前同编号+指定短环岛源边图及现有端点吸附，不代表现实道路所有可行路径。
12条重建必须复现上一阶段来源区间签名，120条集合必须保留12条集合；原始基线审计哈希前后保持一致。

CP17676（A5109）与CP46817（A222）在原12条上限时没有同一合格候选双端30米证据，扩大枚举后找到；两年结论一致。这说明所选案例存在候选截断遗漏，不能据此直接修改全体正式路径上限或宣布完整合法性。
CP36120（A4）扩大后枚举24条即因search_length_budget停止，仍未穷尽，并非达到120条上限；CP46121（A4）在当前允许源边图及端点吸附下只有1条路径，搜索穷尽仍无双端证据。

复现：`.venv/Scripts/python.exe scripts/38_audit_targeted_route_search.py`；产物 `data/processed/targeted_route_search_v1/`；配置 `configs/risk/targeted_route_search.json`。
读回证据重放及四例图：`.venv/Scripts/python.exe scripts/39_review_targeted_route_search.py`；验证记录 `reports/targeted-route-search-verification.json`；图 `reports/targeted_route_search_2025.png` 与同名CSV。图例中的附近见证不代表候选已实际到达，是否双端成立按同一合格路径判定。
