# CP92072 七条未采纳候选的走廊对照

复现：`.venv/Scripts/python.exe scripts/62_review_cp92072_reverse_candidates.py`。仅展示2025年固定快照下500条上限搜索中的7条几何/反向方向/支持静态检查均通过的候选；它们仍保持未采纳。

![CP92072七条候选路径对照](/D:/codex/路眸危析/lumou-risk/reports/cp92072_reverse_candidates_2025.png)

七条路径共有28条相同物理路边，合并后共37条不同路边；任意两条的物理路边Jaccard相似度为0.778–1.000，平均0.867。因此它们大多是同一走廊上的局部路径变体，不是七条互相独立的走廊证据。最短与最长候选约1,441.79米和1,466.99米。所有路径端点都符合原坐标30米条件，但方向均与DfT端点列示顺序相反；静态检查有限，完整合法通行仍未验证。

CSV机器表 `data/processed/cp92072_candidate_review_v1/candidate_review.csv`列长度误差、两端坐标/官方端点距离和转向状态；`pairwise_route_overlap.csv`及`physical_edge_support.csv`列路径相似性与共同路边。输入、输出及图像哈希在同目录`audit.json`。没有提升候选或分配AADF。
