# 端点描述含义与原始来源核查

官方起终端描述可能是道路编号、街名、行政区边界、明确坐标或高速路口号。先按原文分型，再使用对应证据核查，不把LA Boundary解释成街名缺失。

## 2024

全体主干道路端点描述：`{"road_reference": 2626, "street_name": 527, "local_authority_boundary": 451, "explicit_coordinates": 26, "numeric_junction_with_motorway_context": 18, "motorway_junction": 4, "missing": 4}`。
25条实验链路的50个原始端点描述：`{"road_reference": 38, "local_authority_boundary": 7, "street_name": 2, "explicit_coordinates": 2, "motorway_junction": 1}`。
同一几何/源边方向/支持静态检查未发现冲突的候选，两端分别有对应类型证据的链路5条：`27674, 38815, 47505, 56711, 73165`。这些仍是来源证据，不是正式采纳。

## 2025

全体主干道路端点描述：`{"road_reference": 2630, "street_name": 532, "local_authority_boundary": 452, "explicit_coordinates": 30, "numeric_junction_with_motorway_context": 18, "motorway_junction": 4, "missing": 4}`。
25条实验链路的50个原始端点描述：`{"road_reference": 38, "local_authority_boundary": 7, "street_name": 2, "explicit_coordinates": 2, "motorway_junction": 1}`。
同一几何/源边方向/支持静态检查未发现冲突的候选，两端分别有对应类型证据的链路5条：`27674, 38815, 47505, 56711, 73165`。这些仍是来源证据，不是正式采纳。

## 证据规则与限制

- 行政区边界：使用ONS 2024年12月伦敦33区BFE边界（含区间内部边界）。官方端点距边界≤30米，候选相应首/尾30米实际路径窗口必须与边界相交；没有穿越则保留未证实。边界年份与事故/路网年份不同，历史有效性未核验。
- 明确坐标：按原文解析WGS84经纬度投影27700，检查官方端点和实际路径首/尾距所述坐标≤30米；只证实位置，不自动认定路口。
- 街名：仅Unicode/大小写/空白/撇号规范化后的完整名称精确相等，允许原始name/official_name/alt_name/name:en；不作模糊匹配、缩写展开或拼写猜测。名称way与目标道路必须在同一个真实原始节点出现，节点还须在候选实际区间且沿路距端点≤30米。
- 数字/高速路口：仅有明确高速道路上下文才检查原始motorway_junction节点及ref；数字本身不当作道路编号。道路编号和混合编号文字仍按精确编号原始节点证据处理，不能凭接近另一个道路认定相交。
所有端点顺序、人工工程复核、完整合法性、历史可得性和暴露量赋值保持未完成。实验候选未加入正式结果；正式距离阈值仍30米。

复现：`.venv/Scripts/python.exe scripts/35_audit_endpoint_descriptor_semantics.py`。配置 `configs/risk/endpoint_descriptor_audit.json`；产物 `data/processed/endpoint_descriptor_audit_v1/`，包括全体主干道描述分类、实验端点详细证据、原始way/node标签和逐候选两端检查。
逐链路更新清单：`typed_endpoint_team_review_{year}.csv`；四类来源复核图由 `scripts/36_review_typed_endpoint_evidence.py`生成，位于 `reports/typed_endpoint_review_2025.png`。
