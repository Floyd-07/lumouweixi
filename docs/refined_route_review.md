# 实验链路剩余复核清单

25条实验链路逐条导出道路编号、官方起终路口文字、长度、候选检查数量与下一步证据缺口；不是人工复核已完成或最终赋值名单。

- 2024：`{"official_endpoint_reference_pair_not_confirmed": 10, "street_name_or_numeric_junction_evidence_needed": 9, "geometry_direction_or_turn_evidence_incomplete": 3, "both_path_junction_witnesses_found_still_manual_review": 2, "nearby_junction_witnesses_not_on_same_qualified_path": 1}`
- 2025：`{"official_endpoint_reference_pair_not_confirmed": 10, "street_name_or_numeric_junction_evidence_needed": 9, "geometry_direction_or_turn_evidence_incomplete": 3, "both_path_junction_witnesses_found_still_manual_review": 2, "nearby_junction_witnesses_not_on_same_qualified_path": 1}`

20→22条在支持静态检查范围内未发现冲突，来自原先两条via-way关系经原始成员和实际顺序确认未被驶入；不是移除规则或宣称实际无管制。
当前只有CP27674和38815有同一合格候选实际到达两个命名路口编号见证节点，且沿路径各距端点≤30米。该项仍不解决候选唯一性、历史有效性、交通量口径和全车辆转弯规则。
其余记录按缺口保留：普通街名/数字路口需名称证据、缺完整编号对需位置及来源核查、有附近节点但不在同一合格路径需路径端点核查、几何/方向失败需继续排查。没有以模糊匹配或单纯放宽距离填补。

清单：`data/processed/via_way_endpoint_audit_v1/team_link_review_{year}.csv`；四例图：`reports/refined_route_evidence_2025.png`。
复现：`.venv/Scripts/python.exe scripts/34_review_refined_route_evidence.py`（先完成33）。所有实验保持未采纳、完整合法性与人工复核未完成。
