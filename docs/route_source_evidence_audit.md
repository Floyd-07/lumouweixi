# 原始道路标签与端点交叉道路编号核查

回查已校验的固定2025-01-01 PBF，抽取缺编号连接和方向冲突候选所用way的原始标签及相关restriction关系。保留完整标签、way节点ID、关系成员和来源SHA256，不修改OSM原件或原候选。

目标物理源边12,296条，原始way 9,682个，找到9,682个；相关转弯限制关系1,197条（只提取，未应用）。

| 年份 | 缺编号连接线索 | 缺编号总长≤50m | 所有缺编号边为环岛/环行 | 原始way均无ref |
| --- | ---: | ---: | ---: | ---: |
| 2024 | 66 | 30 | 38 | 66 |
| 2025 | 63 | 30 | 37 | 63 |

## 端点路口编号证据

只在官方端点30米内查找真实OSM节点；同一个节点必须同时连接目标道路编号与官方命名交叉道路编号。相近但不共享节点的道路不能拼成路口。起终路口名称的编号与源几何首尾作两种顺序比较，保留正序、倒序、两种均支持、无完整证据或无可区分编号。

- 2024：`{"named_refs_not_discriminating": 989, "no_complete_reference_pair": 413, "source_order_has_witnesses": 377, "both_orders_have_witnesses": 48, "swapped_order_has_witnesses": 1}`
- 2025：`{"named_refs_not_discriminating": 994, "no_complete_reference_pair": 415, "source_order_has_witnesses": 377, "both_orders_have_witnesses": 48, "swapped_order_has_witnesses": 1}`

## 仍需核查

短连接和环岛缺编号不等于已证明属于目标道路；50米是线索分组阈值，不是新匹配接受距离。没有补ref、修改路网或提升候选。
端点附近节点的编号证据仅提示复核次序，尚未证明候选路径到达该节点；同编号多路口、桥隧、端点偏移、普通街名和纯数字路口仍可能无法判定。不作模糊名称匹配，也不按几何首尾顺序强行绑定start/end。
限制关系只针对本轮目标way被选中，不代表全伦敦完整转弯限制库。包含via-way、条件限制、车辆例外等关系，未应用到路由，因此方向检查仍仅是源边证据。缺layer标签为未知，不当作地面层。
2025固定原件不能作为2024及更早路网真值，AADF历史发布日期仍待核验。

复现：`.venv/Scripts/python.exe scripts/28_audit_route_source_evidence.py`。产物 `data/processed/route_source_evidence_v1/`；配置 `configs/risk/route_source_evidence.json`。

短环岛连接的独立重建实验见 `short_roundabout_experiment.md`。下一步核查实验候选转弯限制及端点路口，改变正式赋值口径前再提交具体方案。
