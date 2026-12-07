# 短无编号环岛连接的独立重建实验

仅针对原始PBF标签已核验、缺编号总长≤50米、所有缺编号源way均为roundabout/circular的既有连接线索。正式道路、原始标签、30米端点/计数点阈值及已有路径产物均不变；临时图仅增加这些已知源边的图成员资格。

| 年份 | 允许实验的链路 | 实验路径候选 | 有几何通过候选的链路 | 有几何+源边方向相容候选的链路 | 纳入正式结果 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2024 | 25 | 223 | 24 | 22 | 0 |
| 2025 | 25 | 223 | 24 | 22 | 0 |

本实验每条候选保存实际使用的缺编号源边区间，实际经过的缺编号总长度也不得超过50米。路径位置、申报长度、搜索预算和枚举上限沿用正式配置。几何与源边方向通过只是实验检查，不证明官方完整交通链路正确。
原始限制关系若涉及候选源way，ID随候选保留供复核；原件提取仅针对上一轮目标way，不保证覆盖实验路径全部限制。条件限制、via-way和车辆例外尚未应用，全部保持turn_restrictions_validated=False。
未把没有找到限制关系当成无转弯限制，也未将实验候选赋AADF或加入正式结果。是否采纳需要先完成路口及转弯限制核查，再比较明确的赋值方案。

复现：`.venv/Scripts/python.exe scripts/29_experiment_short_roundabout_connectors.py`（先完成28）。产物 `data/processed/short_roundabout_experiment_v1/`；配置 `configs/risk/short_roundabout_experiment.json`。
四例对照图：运行 `scripts/30_review_short_roundabout_experiment.py`，查看 `reports/short_roundabout_experiment_2025.png` 和对应CSV。样例按类别选择，不估计总体准确率。
