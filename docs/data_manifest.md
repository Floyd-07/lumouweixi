# STATS19 首次数据下载记录

用途：读取与检查 2025 年完整年度事故表。下列原件保持官方全部地区记录；处理链路已筛选伦敦并生成时间、空间点产物，尚未构造道路—时间训练样本。

来源页面：https://www.gov.uk/government/statistical-data-sets/road-safety-open-data

原始文件保持下载字节不变。使用与发布前核对来源页面、数据指南中的许可及适用限制；本记录不另行授予数据权利。

## dft-road-casualty-statistics-collision-2025.csv

- 本地路径：`data/raw/stats19/dft-road-casualty-statistics-collision-2025.csv`
- 下载地址：https://data.dft.gov.uk/road-accidents-safety-data/dft-road-casualty-statistics-collision-2025.csv
- 检查时间（Asia/Shanghai）：2026-12-04T23:35:44.263194+08:00
- 文件大小：19349153 bytes
- SHA256：`e699c19bdb82e47e449b6f3381ac87631865f6a31cef118c9955ba80ca870e2b`

## dft-road-casualty-statistics-road-safety-open-dataset-data-guide-2025.xlsx

- 本地路径：`data/raw/stats19/dft-road-casualty-statistics-road-safety-open-dataset-data-guide-2025.xlsx`
- 下载地址：https://assets.publishing.service.gov.uk/media/6ab2a71d997a4b2950cced58/dft-road-casualty-statistics-road-safety-open-dataset-data-guide-2025.xlsx
- 检查时间（Asia/Shanghai）：2026-12-04T23:35:41.803642+08:00
- 文件大小：85112 bytes
- SHA256：`51b08606ef3dad1ae5d4c8726241b022fc8e4bbdc910ef0e5cc2fb92b054fc12`

## greater-london-250101.osm.pbf

- 由付卿通过浏览器下载，原始位置：`D:/lumou/greater-london-250101.osm.pbf`；项目中为字节一致的副本。
- 项目路径：`data/raw/osm/greater-london-250101.osm.pbf`。
- 官方来源：https://download.geofabrik.de/europe/united-kingdom/england/greater-london/greater-london-250101.osm.pbf
- 文件大小：108,894,214 bytes。
- 文件头数据截止时间：`2025-01-01T21:21:00Z`；文件名日期不等于当天零点快照。
- SHA256：`507cb534a12af5a82ac7dae1619472f2eda6848b72afd271f3981173033f8ace`。
- 已完整解析：9,810,227 个节点、1,936,066 个线要素、30,707 个关系。
- 官方独立MD5地址返回404；记录了本地MD5与SHA256、结构解析结果，未声称通过官方独立哈希比对。
- 许可：Open Database License (ODbL) 1.0，署名 © OpenStreetMap contributors；https://www.openstreetmap.org/copyright 。
- 详细机器清单：`docs/osm_snapshot_manifest.json`；道路图与覆盖结果：`docs/road_graph_audit_2025.md`。

## 官方行政边界与交通量

本轮新增ONS 2024年12月伦敦33区完整精度BFE边界，以及DfT伦敦计数点、年度AADF与分方向AADF三个官方原件。来源、许可、哈希与时间分别见：

- `docs/london_boundary_manifest.json`：官方ArcGIS查询、33区原始GeoJSON与元数据。
- `docs/external_sources_manifest.json`：DfT三个未修改CSV的来源、下载时间与SHA256；大文件额外带GCS MD5比对。
- `docs/external_data_sources.md`：含义、地理年份、历史可得性和空间关联限制。

派生产物与审计报告均不覆盖既有事故、单元和候选匹配；现阶段不作训练特征或最终暴露量赋值。

## 2021–2025年度事故原件

年度文件均由DfT官方道路安全开放数据页面列出的年度链接获取；已有2025原件复用并核验初次SHA256。新增2021–2024原件及字段结构、全国/伦敦记录数、来源、字节数、下载检查时间见 `docs/collision_history_manifest.json`。

2024文件在常规请求多次停滞后，使用同一官方无查询参数URL重新下载并完成逐行年份、编号和CSV完整性检查；其登记的 acquisition 为已有原件核验，HTTP响应头未保留，不声称有源站独立MD5比对。

本批五年数据用于审计和回溯映射；尚未冻结最终研究年份，不将当前修订文件或2025路网视作历史预测起点已知的信息。处理报告：`docs/multiyear_collision_audit.md`。

## 完整事故档案下载尝试（尚未取得）

官方完整事故CSV声明1,534,937,928字节，两次传输均中断。现有`.part`为无效下载片段，不登记为原件，也未生成2016–2020年度派生文件。尝试与后续复现脚本见 `docs/collision_archive_acquisition_status.json` 和 `scripts/19_extract_earlier_collisions.py`。年度派生文件即便后续提取成功，也将与官方独立年度原件区分登记。

## 天气接口覆盖抽查

Open-Meteo官方接口11个请求的原始JSON与元数据位于 `data/raw/weather/probes/`，SHA256、完整请求、HTTP状态、逐变量有效数和UTC获取时间见 `docs/weather_availability_manifest.json`；解读见 `docs/weather_availability_audit.md`。

保留了不可用批次的HTTP 400响应与HTTP 200但全空的响应。所有样例均未核验历史发布时间，`model_input_usable=False`。免费API限非商业用途，数据许可CC BY 4.0；署名及服务条款链接位于报告。此次为单点抽查，不是全年、全伦敦天气数据集。

## DfT官方主干道路链路（MRDB）

官方页面 `https://roadtraffic.dft.gov.uk/downloads` 列出2024/2025年度主干道路ZIP，原件保存在 `data/raw/major_roads/`。来源URL、下载时间、GCS generation/MD5、SHA256、ZIP成员与CRC校验见 `docs/major_roads_manifest.json`。许可为OGL v3.0，源站另有说明除外。

两版CRS均EPSG:27700，全国17,940/17,941条几何，全部只有两个顶点。记录可按CP_Number对应年度主干道计数点，但几何只是端点连线，不是详细道路轨迹。年度数据和当前文件修改时间不等于历史发布日期。派生链路、两个端点、点与连线的偏差、两年变更表位于 `data/processed/major_roads_v1/`，解读见 `docs/major_road_links_audit.md`。

端点到固定OSM同编号边的完整75米候选与30米接受距离标记位于 `data/processed/major_road_endpoint_candidates_v1/`。匹配过程保留OSM来源ID、u/v、桥隧与单向标签，缺layer列如实记录；平面接近没有被解释为拓扑连通或最终暴露量。

## 天气批次时间元数据

四个官方元数据JSON及响应头保存在 `data/raw/weather/run_metadata/` 的UTC时间戳目录，来源、获取时间、SHA256与检查结论见 `docs/weather_run_metadata_manifest.json`。新采集另建目录，不覆盖旧响应。官方模型更新文档与开放数据目录结构见 `docs/weather_run_metadata_audit.md`。

最新滚动接口可得时间只证明当前滚动分发状态；历史Single Runs的created_at实测为2026年归档创建，不能代替当年发布时间。没有据此启用历史天气特征或创建定时采集任务。

## 官方链路在OSM中的拓扑路径候选

`scripts/24_reconstruct_major_road_routes.py`使用固定2025-01-01 21:21 UTC的真实OSM道路、MRDB官方端点和AADF年度点位置重建同道路编号路径。每年年度点、官方端点、完整端点候选的SHA256写入 `data/processed/major_road_routes_v1/audit.json`；端点哈希与上一阶段产物核对，物理源边ID与道路单元来源集合核对。

路径几何、路径审计和有序物理源边起止里程分别保留，不覆盖早期有界走廊建议。2024/2025分别保存14,484/14,505个候选，256,885/256,845行源边区间；均检查区间总长与几何长度一致，读取后再次验证。当前候选检查阈值为端点/计数点30米、链路长度差max(50米,20%)；搜索每编号最多12条路径且设置长度预算，不能声称穷尽或唯一。路径排名仅供复核，未将AADF值赋给道路单元。

八例局部图和对应CSV位于 `reports/major_road_route_review_2025.*`，由 `scripts/25_review_major_road_routes.py`按确定规则选取；图中展示实际OSM道路、官方端点连线、候选路径、计数点与端点。报告 `docs/major_road_routes_audit.md`。样例不是随机准确率验证，方向、桥隧层高、路口命名与历史有效性仍待复核。

## 候选方向证据、区间一致性与缺编号诊断

`scripts/26_diagnose_major_road_routes.py`复用原有物理边身份计算，并保留全部有向来源。物理边ID与已生成道路单元的来源集合核验一致；没有重建或替换原始道路单元。逐候选方向证据来自完整有向源边，不把确定性物理代表边当作唯一方向。自环方向未知，转弯限制与分方向交通量对应未核验。

派生文件位于 `data/processed/major_road_diagnostics_v1/`：两年分别30,237/30,247行候选区间一致性、逐路径方向证据、逐链路共同区间与并集、失败原因、缺编号连接源边。`audit.json`记录OSM边文件、路径审计、各年路径与区间/复核表SHA256；年度点、官方端点、端点候选哈希与路径阶段记录核验一致。

缺编号连接仅使用同编号或无编号的真实u/v边，按预算搜索，不新增平面相交节点，不经过其他已知道路编号。2024/2025分别发现66/63条记录的连接线索，涉及432/387个唯一缺编号物理源边。长绕行可能并非正确官方链路，因此不将线索接入原候选或暴露量。

`scripts/27_review_route_diagnostics.py`生成六例图与对应CSV，位于 `reports/route_diagnostic_review_2025.*`；图已人工查看。样例按诊断类别确定选择，不能估计总体准确率。质量接口依赖当前路径审计SHA256及配置一致性，未通过时返回503。测试及读回结果在 `reports/route-diagnostics-verification.json`。

## 固定PBF原始标签与交叉编号证据

`scripts/28_audit_route_source_evidence.py`先核验原始PBF的已登记SHA256，回查缺编号及方向冲突候选涉及的12,296条物理源边所对应9,682个way，全部找到。完整way标签、节点ID与涉及目标way的1,197条restriction关系（含成员、角色、车辆例外与条件标签）保存在 `data/processed/route_source_evidence_v1/original_way_and_restriction_evidence.json`，未修改原始标签、尚未将限制应用到路由。

同目录保存物理边原始标签摘要、逐年缺编号线索分类、官方端点附近的真实节点交叉道路编号证据。`audit.json`记录PBF、OSM边文件、方向/失败表、路径源区间、年度计数点及官方端点的SHA256。见证节点要求目标道路和命名交叉编号在同一真实节点连接；不按几何相近合并节点。普通街名、数字路口及同目标编号不作模糊判定。

## 短无编号环岛独立实验

`scripts/29_experiment_short_roundabout_connectors.py`仅临时允许既有诊断中的短无编号环岛源边参与相应编号图搜索，原始标签和正式候选产物不写入。两年各25条线索、223条实验路径、7,401条有序源边区间；实际经过的缺编号总长≤50米，沿用端点/计数点30米、长度检查和搜索预算。各24条链路通过几何候选检查，22条至少有一个源边方向相容候选。

来源证据审计、原始标签摘录、失败表、连接分类及正式路径审计SHA256记录在 `data/processed/short_roundabout_experiment_v1/audit.json`；实验前后正式路径审计哈希一致。相关已提取限制关系ID随候选保留，提取范围不保证覆盖实验路径所有限制，未据未找到关系判断无转弯限制。所有实验产物保留正式未采纳、转弯限制未核验和暴露量未就绪标记。

四例对照图和CSV位于 `reports/short_roundabout_experiment_2025.*`，由 `scripts/30_review_short_roundabout_experiment.py`按检查结果类别选择，已查看；不估计总体准确率。读回、区间/几何长度守恒与基线哈希核对记录在 `reports/short-roundabout-verification.json`。报告 `docs/route_source_evidence_audit.md` 与 `docs/short_roundabout_experiment.md`。

## 实验路径原始转向与限制关系

`scripts/31_audit_experimental_turn_restrictions.py`针对两年全部实验路径源way重新扫描已登记SHA256的固定PBF，提取782个way、2,966个节点坐标及61条引用目标way的restriction类型关系。原始标签、way节点列表、关系成员角色与WGS84节点坐标保存在 `data/processed/experimental_turn_audit_v1/original_experimental_way_restrictions.json`。这补全了当前PBF内引用实验源way的限制关系，未声称源站地理裁边以外或地面现实完整覆盖。

921条物理源边均通过原始节点链与投影几何/长度检查，节点段保留原始way身份；逐实验路径按源区间截取后检查原始转向，正反顺序分开。单from/to/via-node、无条件通用限制按静态motorcar证据核查；复杂成员、via-way、条件限制和车辆例外保留未知，全部保持完整合法性未验证、未纳入基线。原始节点链保留简化边内部转向，不将空间靠近节点合并。

同目录保留逐物理边还原结果、两年各223条逐候选检查、原始有向节点段、关系触发via节点、逐链路诊断CSV/Parquet。`audit.json`记录实验审计、年度候选/来源区间与PBF SHA256。逐候选节点连续性、关系ID引用和支持范围内规则重放检查通过，正式路径审计哈希保持一致；记录 `reports/experimental-turn-verification.json`。

`scripts/32_review_experimental_turn_findings.py`生成四例图/CSV，位于 `reports/experimental_turn_review_2025.*`，已查看。明确禁转样例原本几何检查也失败；不能说静态限制进一步排除了几何合格链路。两个未决链路仅作待查，不当作非法或可通行。报告 `docs/experimental_turn_restrictions_audit.md`。

## 多段限制细化与实际端点见证

`scripts/33_audit_via_way_and_endpoint_witnesses.py`按当前固定PBF SHA256补取相关via-way关系的7个缺失成员way，全部找到。原始成员标签、节点列表和5条相关关系保存在 `data/processed/via_way_endpoint_audit_v1/via_way_member_evidence.json`，此前31/32原始产物不覆盖。CP36120/36803的候选经完整成员及实际原始节点链确认未进入受限掉头序列，两年各8个原先未决候选在本轮支持静态范围内未发现冲突；不是删除限制或将未知设为无限制。

同目录保存两年各223条细化候选检查、正反向限制关系ID/触发情况、各133行实际路径端点见证、25条逐链路汇总。见证节点必须属于真实原始ID、实际截取的源边区间、相应首尾沿路30米内及先前官方端点30米内命名交叉编号节点。截取外的节点、不同ID但同坐标节点、路径中间远处节点不纳入见证。完整合法性、端点顺序和暴露量赋值均未宣布通过。

`audit.json`登记PBF、前轮转弯审计与原始证据、源边节点链、路口来源审计及逐年实验路径/区间/见证文件的SHA256。补充成员完整性、两年各223候选限制关系重放、见证节点区间与沿路距离核验通过，正式基线审计哈希保持一致；验证记录 `reports/via-way-endpoint-verification.json`。

`scripts/34_review_refined_route_evidence.py`生成逐链路 `team_link_review_{year}.csv` 和 `review_manifest.json`，保留官方路口原文、长度、道路编号、估计方法及缺口类别，不将清单当作人工复核完成。四例图 `reports/refined_route_evidence_2025.png` 已查看。报告 `docs/via_way_endpoint_audit.md`、`docs/refined_route_review.md`。

## 端点描述类型与对应来源

`scripts/35_audit_endpoint_descriptor_semantics.py`保留2024/2025全部主干道3,656/3,670个端点原文及解析JSON，不将行政边界、坐标或数字路口当成街名缺失。25条实验链路的50个描述分为38个编号、7个行政边界、2个街名、2个坐标和1个高速路口，两种几何首尾顺序分别核查，各年100个描述/端点配对结果保留。

实验端点附近446个原始way、292个节点全部从固定PBF核对；原始way标签/节点列表和节点标签保存于 `data/processed/endpoint_descriptor_audit_v1/raw_endpoint_way_node_tags.json`。街名仅NFKC、大小写、空白及撇号规范化完整匹配，可查原始name/official_name/alt_name/name:en；同一原始节点还须连接目标编号道路，目标道路自身名称不充当交叉街名。原始标签证据不补写ref，不模糊扩写Rd/Road。

行政边界来源为已有ONS 2024年12月LAD BFE（含伦敦区间内部边界），明确坐标则从DfT原文字段解析WGS84后投影27700。前者要求官方端点距边界≤30米且候选相应首/尾30米实际路径窗口与边界相交；后者仅作官方端点及实际路径首尾的坐标接近检查，不推断路口身份。边界历史有效性未确认，高速数字路口需原始motorway_junction节点/ref/道路上下文，不能只匹配数字。

同目录保存全体描述分类、实验端点详细证据、原始名称/编号见证节点、两年各223条候选双端类型检查及25条更新复核清单。`audit.json`登记PBF、前轮细化审计、边界、节点、原始源区间节点链与逐年官方点/端点/实验路径/区间/细化检查SHA256。原始标签节点、官方边界距离重放及读回通过，基线哈希不变；记录 `reports/endpoint-descriptor-verification.json`。

`scripts/36_review_typed_endpoint_evidence.py`生成 `reports/typed_endpoint_review_2025.png` 和CSV，已查看。各年5条候选链路有双端类型证据，仍不表示人工口径、历史有效性、完整通行或暴露量已验证。报告 `docs/endpoint_descriptor_semantics_audit.md`。

## 扩大证据范围的端点偏移诊断

`scripts/37_diagnose_endpoint_offsets.py`在既有25条实验链路上补查250米内2,072个真实OSM节点及其关联2,266个原始way，均从固定PBF找到。原始标签保留在 `data/processed/endpoint_offset_diagnostics_v1/diagnostic_original_way_node_tags.json`，来源SHA256与此前固定原件一致。搜索以简化图保留的真实节点为范围，不声称穷尽原件中所有非图节点或地面路口。

同目录逐年保存100个端点/原文配对的最近证据距离、原始见证节点与way ID、附近街名原始标签清单、892行候选/诊断距离比较和25条逐链路诊断。30/50/100/250米分别核对官方端点到见证节点距离、候选实际源区间到达位置及沿路到端点距离，行政边界和坐标沿用原有类型规则。四种距离下具备同一合格候选双端证据的链路均5条；4条仅附近证据齐备但未实际到达，13条证据对未找到，3条几何/方向未通过。

诊断不改变端点和候选匹配正式30米条件。原30米名单须与上一阶段一致才发布诊断，所有距离下结果单调性及原始way/node见证重放通过。M4 J2节点距CP36120官方端点约205.99米，仍不能作为候选实际端点见证；MAYLANDS WAY未找到精确同节点名称，不推断改名。`audit.json`登记前轮审计、PBF和各年度点/端点/候选/区间/细化检查哈希；验证记录 `reports/endpoint-offset-verification.json`。

后端`/data/road-links/experiments`从真实审计读取，校验配置、前轮证据哈希、实验所对应正式基线路径哈希、年份和30米数量一致性；返回实验采纳0、人工/历史/完整合法性/训练暴露量未完成。真实数据经进程内HTTP200验证，未重新启动旧服务。报告 `docs/endpoint_offset_diagnostics.md`。

## 四条链路的候选枚举比较

`scripts/38_audit_targeted_route_search.py`针对CP17676、36120、46121、46817，在相同年度官方点/端点、30米吸附、同编号图及已核查短环岛连接源边集合上比较12/120条上限。两年合计280条候选与5,898行有序来源区间保存在 `data/processed/targeted_route_search_v1/`，含逐候选几何、方向、静态关系详情、端点证据、搜索停止原因及8行年度链路比较。

涉及97条物理源边、63个目标原始way，全部找到并还原，提取12条相关restriction关系并补取成员way/节点。`raw_expanded_route_evidence.json`保存固定PBF来源哈希、原始标签、关系成员和节点坐标；新增候选均重新检查，不沿用旧候选判断。`audit.json`记录基线、前轮实验、偏移诊断、PBF及各年度输入哈希。原12条区间签名与前轮实验完全一致，扩大后保留全部原候选，正式基线哈希不变，采纳0条。

两年均在CP17676、46817找到原上限漏掉的同一合格路径双端30米证据；CP36120在24条时触发长度预算，不能称穷尽；CP46121仅1条路径且当前图内穷尽，证据仍不足。原25条接口统计未合并本阶段新候选。`scripts/39_review_targeted_route_search.py`从保存来源重放全部方向、原始节点链、静态关系与端点判断，并生成四例图/CSV；验证 `reports/targeted-route-search-verification.json`，报告 `docs/targeted_route_search_audit.md`。这不是准确率抽样或完整合法性认定。

## 剩余路口的简化前证据与长度必要条件

`scripts/40_audit_unresolved_endpoint_feasibility.py`完整扫描同一固定PBF的9,810,227个原始节点，在两年CP36120、46121官方端点250米内提取所有原始节点，按真实节点ID补查关联highway ways，并补全显式roundabout/circular连通组。局部及完整环岛成员共5,010节点、607原始way、1个显式环岛组；不是仅搜索简化图节点。原始坐标、节点/way标签、环岛成员、16项逐端点必要条件与首个被预算拒绝路径区间存入 `data/processed/unresolved_endpoint_feasibility_v1/`。

两年结果一致：没有新增原简化图未保留的描述见证；CP36120 M4 J2见证距官方尾端205.99米，CP46121 A4/A316共用节点距首端194.10米，未满足30米单节点证据条件。CP46121官方首端距原始Hogarth Roundabout环岛组约23.30米，真实成员与A316共用节点ID导出 `junction_structure_review.csv`，只作路口定义线索，不判为正式通过。

重建同图同端点搜索，完整复现CP36120的24条及CP46121的1条来源签名和停止原因。CP36120首个预算拒绝路径含吸附权重约3,533.56米；每端吸附≤30米，按权重排序的后续路径道路长度下界3,473.56米，超过几何允许最大1,800米。证明限同一图及约束，不把未穷尽图搜索改标为穷尽。配置、前轮/基线/PBF、年度官方源、边界与原始证据SHA256记录在审计中。41读回重放节点、描述、长度下界并绘图；验证记录 `reports/unresolved-endpoint-verification.json`，报告 `docs/unresolved_endpoint_feasibility_audit.md`。正式采纳仍0条。

## 显式路口结构与同一候选双端比较

`scripts/42_experiment_junction_structure_evidence.py`从同一PBF完整提取精确ref=M4且highway=motorway_link的way，以真实标签为J2的节点12194074限定单个连接道连通组，并提取全部接触该组的原始highway way。得到9398046、38815795、636691016三条way，原始单向连续节点链长370.75米，真实A4汇入节点12191187距CP36120官方尾端163.93米，未满足30米内实际到达；没有把高速主线投影或平面相交当接入，也未声称得到互通整体、全车辆口径或完整禁转合法性。

原始Hogarth Roundabout的10个circular way按真实ID组成29节点闭环，A4/A316均有真实接入。CP46121官方首端距环岛23.30米，同一候选首30米实际源区间全部来自环岛way，独立结构证据成立；尾端仍距ONS行政边界最近8.16米而未实际跨界。两年各24+1条原候选，几何、来源签名和静态检查均不变；单个端点补证未形成整条双端通过。未调整原始数据、30米阈值、正式基线或旧实验接口统计。

`data/processed/junction_structure_experiment_v1/`保存原始标签/坐标/节点链、显式结构几何、逐候选原/实验端点标记、104项结构/跨界检查、年度链路比较及输入输出SHA256。43重放原始闭环、真实道路接入、单向支路、源区间实际重叠、跨界距离与原候选一致性；报告 `docs/junction_structure_experiment.md`，图 `reports/junction_structure_experiment_2025.png`，验证 `reports/junction-structure-verification.json`。正式采纳0条。

## 行政边界端点缺口与同源边延续假设

`scripts/44_audit_boundary_endpoint_gaps.py`保持两年各223条短环岛实验候选不变，针对边界描述与路径首尾配对，共176项端点检查，分开记录官方端点距边界、实际端点距边界、实际首尾30米是否相交，以及1/5/10/30米端点接近比较。每年88项检查中42项静态合格；其中11项实际跨界，1/5/10/30米接近分别1/14/21/21项。检查按候选/端点/描述计数，不代表独立道路数，不拼接不同路径的双端证据，也不把两类指标视为相同。

CP46121两年实际尾端均停于源边 `e_8bd2b0b41a0f2c78060cb646` 的35.341515米处，边界交点里程43.966745米；沿路差8.625230米，最近直线差8.159520米。固定原始way165357289的431129983→283262634节点段覆盖整个缺口，不新增道路边或原始节点转向，源方向相容。交点前后0.1米从行政区E09000018变为E09000013；官方端点距该交点10.07米。原路径584.94米，延续假设593.57米仍通过原长度容差，实际候选修改0条。

`data/processed/boundary_endpoint_gap_audit_v1/`保存176项检查、8行阈值比较、2条年度同源边假设、原始来源节点段及2025局部几何图层；审计登记输入/输出SHA256并确认基线未变。45读回重放距离、区界成员变化、沿路里程、原始way节点段及阈值计数，验证 `reports/boundary-endpoint-gap-verification.json`。报告 `docs/boundary_endpoint_gap_audit.md`，图 `reports/boundary_endpoint_gap_2025.png`。接近容差、移动端点和保留规则三种后续方案分别列明，均未采纳改变正式规则或赋交通量。

`GET /data/road-links/experiments/boundaries`读取该审计和明细，不写任何数据。核验配置、端点/路口结构上游审计与当前配置、正式路径基线及登记输入/输出SHA256，再按年度从176项端点明细重新核对8行距离统计，并检查两条延续假设的来源里程与长度守恒、行政区变更和未采纳标记。输出统计单位固定为候选端点/描述检查，整条链路数量未计算、候选修改0条、采纳0条。与原25条端点实验接口分别提供结果，不合并计数。真实TestClient返回HTTP200，验证 `reports/boundary-quality-api-verification.json`；未重启现有服务。说明 `docs/boundary_quality_api.md`。

## 13条描述缺口的局部原始节点与环岛线索

46按前轮`descriptor_pair_not_found_in_250m_search`分类选取2024/2025各13条链路，保留每条两个官方端点与两个文字描述的4种配对，共104项。扫描固定原件全部9,810,227节点，250米范围有31,085原始节点；补齐环岛成员后31,102节点、3,056个原始highway way、16个显式环岛连通组，全部保留来源标签和真实ID。环岛成员之外的接入way按全部原始成员节点补查，避免只靠局部简化图推断连接。

完整原始节点补查没有新增同节点见证。两年每年12条链路具有同编号目标与交叉道路分别通过真实ID接入同一显式闭环的线索，共26项端点/描述线索；这不是路径实际到达或整条双端通过。CP56694（A316）尚无这类闭环线索。MAYLANDS WAY仍无精确原始同节点街名，不推断改名；Charlton Church Lane已有3个原始见证，其记录2024为CP16746、2025为CP97314，分别保留，不自动认定计数点ID迁移或建立跨年等价。

`data/processed/missing_descriptor_triage_v1/`保存104项端点分类、两年26行链路清单、原始节点/way/闭环及道路接入ID、26项环岛配对线索和附近原始名称。输入/输出SHA256及基线不变标记记录于audit；47从保存来源重放同节点/街名、闭环、接入和逐项分类，另导出`team_review.csv`及四例图 `reports/missing_descriptor_triage_2025.png`。验证 `reports/missing-descriptor-triage-verification.json`，报告 `docs/missing_descriptor_triage.md`。候选未改、路径到达待查、采纳0条。

## 环岛结构线索在同一候选端点上的实际到达

48对上述两年各13条保留全部98个原候选（包含无环岛线索和街名缺口控制记录），读取已还原的物理源边原始节点段及有序区间，核对首尾30米窗口是否实际使用对应显式闭环way；官方端点距该环岛仍须≤30米，目标/交叉编号道路均按原始ID接入。原同节点/街名证据继续要求实际节点到达与两种30米距离，行政边界仍要求实际窗口相交。两端只在同一候选配对，静态合格判断不变，不能跨路径或跨年组合。

两年结论相同：CP17024（A408）、6243（A20）、6783（A223）分别有2、2、1个静态合格候选具双端结构实验支持；CP17732、46211、58197只新增一端；另7条没有新增端点支持。原单节点口径在这些13条中仍无双端通过。六条附近有闭环的记录（CP36803、46833、56256、56708、7064及2024 CP16746/2025 CP97314）没有在相应候选端点窗口实际使用该环岛源区间，CP56694无对应闭环线索。道路编号文字与环岛整体的等价解释尚未确认，独立实验未合并旧接口或正式结果。

`data/processed/ring_path_evidence_experiment_v1/`保存196条原路径及来源签名、784项端点证据、178项环岛来源重叠检查、26行年度链路清单及输入/输出SHA256。49读回原路径几何/签名、静态合格标记，从原始节点里程重放端点到达与环岛源区间重叠，并重算单候选双端和逐链路分类。验证 `reports/ring-path-evidence-verification.json`，报告 `docs/ring_path_endpoint_experiment.md`，四例图 `reports/ring_path_endpoint_evidence_2025.png`。正式基线未变、候选修改0、采纳0；完整通行、历史与交通量口径仍未冻结。

## 显式环岛遍历与接入节点证据的区分

50保留上轮正长度环岛源区间证据，另查候选在真实环岛接入节点开始/结束的情形。候选源区间内原始节点ID必须等于目标编号道路与显式闭环的共用节点ID；节点距官方端点与沿候选距相应首尾均≤30米，官方端点距环岛也≤30米。不同节点平面接近、被源区间截掉的节点、路径中部节点均不计。原始闭环、目标及交叉编号道路接入来源重验；只有接入线索不代表候选遍历环岛，不代表已验证完整合法通行。

两年每年13条中原3条双端实验支持保留；新增CP46833、56256、56708、7064及2024 CP16746/2025 CP97314，分别有1、3、1、2、4个静态合格候选得到同路径双端结构实验支持。固定13条样本合计8条；CP36803仅同一侧节点13919147支持结构描述，另一端缺证据，不把同侧多个描述拼作双端。CP17732、46211、58197、56694无新增接入证据，街名与实际跨界条件均未改变。上轮“无环岛源重叠”继续有效，但不能由此推断“未到达接入节点”。

`data/processed/ring_contact_node_experiment_v1/`保存196条未改路径、784项端点、178项环岛接入检查及逐项真实节点/双距离、26行年度清单、输入/输出SHA256。51独立按源段里程计算实际到达节点，重放162条节点见证记录、单候选端点配对及链路分类，验证 `reports/ring-contact-node-verification.json`。报告 `docs/ring_contact_node_experiment.md`，图 `reports/ring_contact_node_evidence_2025.png`。正式基线哈希不变、候选修改0、采纳0，旧接口未合并新计数；环岛整体端点语义仍待决定。

## 剩余五条端点的同源边假设与全原件精确来源

52完整扫描同一固定PBF的1,936,066个原始way，提取highway且精确ref含B353的24个way、精确规范化名称等于Maylands Way的5个way；保存其全部节点坐标和所有接触这些节点的highway ways。Maylands Way与A12共用节点10852615261、10852615271在原件中存在，但该街最近几何距CP46211官方尾端913.84米。B353最近几何距CP56694首端764.47米，固定原件的精确B353 way与精确A316 way无共用节点。范围从局部扩为全原件后说明来源存在的位置，不能据此推断历史改名、重编号或正式移动端点。

CP17732的静态合格原候选结束于物理源边140.974106米，A232原始共用节点14849404位于143.093528米，沿路差2.119422米、距官方尾端7.20米；CP58197的原候选起于78.788281米，行政区变更交点77.789146米，向起点外侧差0.999135米、距官方首端6.07米。两年各两条、共4条延续假设均位于同一物理源边，源方向相容、假设长度在原容差内；实际候选修改0条。CP36803官方尾端距最近A205物理道路几何561.08米，明确只作几何上下文，不当作路口连接。

`data/processed/remaining_endpoint_gap_audit_v1/`保存精确来源29条几何、58行年度几何距离、8行局部上下文、4条延续假设与源里程、2025局部图层、5条复核清单及输入/输出SHA256。53读回原始标签与节点几何、同ID接触、同源边里程与区界前后成员、方向和距离；记录 `reports/remaining-endpoint-gap-verification.json`，报告 `docs/remaining_endpoint_gap_audit.md`，图 `reports/remaining_endpoint_gaps_2025.png`。正式基线未变、采纳0、完整假设路径合法性未验证。

## 小端点缺口的独立调整与单元来源长度变化

54按52登记的原始假设，对CP17732/58197两年各一条静态合格候选另建实验路径，只更改同一终端源边的一个起止里程；原候选、道路集合与正式端点规则保持不变。43条物理源边从原始way节点/坐标重新还原，保存全路径原/新有向节点段，正反遍历重新应用原件限制与via-way成员证据。4条实验候选全部满足原端点/计数点30米和长度容差、源边方向及支持静态限制未发现冲突；节点转向段序列均未变。结合独立环岛结构证据，4条具同路径双端支持，但原单节点口径仍不具双端证据，完整通行/历史有效性未认定。

CP17732增加2.119422米至A232原始节点14849404，新增长度落入现有单元s_85fafab67e8f1171fa437f93；CP58197起点外侧增加0.999135米至边界交点，新增长度落入s_cd4097cbef7aa219a2a04913。单元来源区间通过已验证单物理源边路径的单元端点里程恢复，再核对几何、长度及无间隙/重叠，未用整边比例或平面交叠估算；适用范围仅本次未吸收入路口的单源边segment路径。两年共6行来源长度记录，增量与路径延长守恒，没有新增单元或交通量赋值。

CP58197重建后的理论边界交点与边界距离约1.82e-11米，实验明确以1e-6米数值容差识别接触，保存严格intersects=false及numerical_contact_only=true；没有将厘米/米级缺口纳入该容差，也未改旧正式条件。`data/processed/endpoint_adjustment_experiment_v1/`保存4条独立实验几何、86行有序来源区间、16项端点、完整原/新静态关系证据、43条重建轨迹、6行来源分配变化及输入输出SHA256。55重放8次正反限制检查和单候选配对，验证 `reports/endpoint-adjustment-verification.json`；报告 `docs/endpoint_adjustment_experiment.md`，图 `reports/endpoint_adjustment_experiment_2025.png`。正式候选修改0、采纳0，旧接口结果未合并。

## 固定样本统一证据清单与展示

### 几何/方向失败三例专项诊断

`scripts/58_diagnose_geometry_direction_failures.py`把CP37103、CP38364、CP92072两年各12条短环岛实验候选，与逐候选方向、几何、原始节点轨迹、支持范围内静态转向和端点实际见证关联，独立输出`data/processed/geometry_direction_failure_diagnosis_v1/`。72条候选完成GeoParquet/Parquet读回和唯一ID核验；专项审计记录四项上游审计文件SHA256及三项输出SHA256。A402/A2043每年各12条几何通过但都为`neither_order`，A117各12条均未通过原长度门槛；坐标只用于端点距离对照。路径候选未更改、正式路径采纳0、端点规则变更0、完整转向合法性仍未验证。复核报告`docs/geometry_direction_failure_diagnosis.md`。

`scripts/59_audit_direction_conflict_source_ways.py`进一步从原始固定PBF抽取相关237个way，将候选方向冲突逐段与原始标签精确对应。A402组38个有方向约束的way分别属于路径源顺序-only及反向-only两组；A2043组13个way也分属相反组。两组way均反复出现于12条候选，佐证路径方向冲突并非只在未编号连接边。原始标签、每段证据及输入输出哈希位于`data/processed/direction_conflict_source_audit_v1/`；详细报告`docs/direction_conflict_source_audit.md`。结论不外推到未枚举路径，正式路径不变。

`scripts/60_expand_cp92072_search.py`用相同端点吸附、连接边及长度容差重跑CP92072两年12/120/500条候选，并从固定PBF重放所需way、原始节点链及限制关系。12条重建复现原路径签名，扩大集合逐级保留原候选。500条中每年404条通过几何条件，7条反向方向候选还通过支持范围内静态转向检查；完整合法通行仍未验证。每个上限均停止于候选数限制，正式基线未改。详情与输入输出哈希位于`data/processed/cp92072_expanded_search_v1/`，报告`docs/cp92072_expanded_search.md`。

`scripts/61_build_route_failure_followup.py`把3条未决记录最新两年状态输出为6行独立清单，引用A402/A2043原始way方向复核、A117上限500候选和固定配置哈希。Parquet读回校验身份、正式采纳0、正式规则变化0；报告`docs/route_failure_followup.md`。既有25条阶段总表保留作为历史快照。

`scripts/62_review_cp92072_reverse_candidates.py`复核A117七条未采纳的2025候选，检查逐段里程守恒，保存候选属性、两两物理路边Jaccard、候选覆盖频次和输入/输出/图像SHA256。七条共用28条物理边，联合37条，平均两两Jaccard 0.867，说明它们主要是同一走廊的局部变体。图`reports/cp92072_reverse_candidates_2025.png`；报告`docs/cp92072_candidate_review.md`。候选未采纳、完整通行合法性未验证。

`scripts/63_audit_cp92072_aadf_directions.py`按来源清单校验CP92072伦敦计数点、年度AADF与分方向AADF原件SHA256，核对2020–2025的N/S行与年总流量，Parquet/CSV读回后差值≤2辆/日。Direction字母没有被映射到DfT端点顺序或路线way顺序，不生成交通量候选分配。结果与SHA256位于`data/processed/cp92072_aadf_direction_audit_v1/`，报告`docs/cp92072_aadf_direction_audit.md`。

脚本57的静态本地HTML增加单独的最新专项摘要，渲染前核对`route_failure_followup_v1`与`cp92072_aadf_direction_audit_v1`的审计输入/输出哈希及6条年度记录身份。旧阶段统计保持独立并原样显示。浏览器复核摘要在`reports/endpoint-review-followup-browser-verification.json`，390px图在`output/playwright/endpoint-review-mobile.png`。

56从8轮配置/审计和候选明细重构2024/2025各25条年度链路记录，来源清单登记78个输入文件的SHA256。逐条保留5类实验条件下同一合格候选双端支持的见证ID，按首次支持阶段互斥计数：每年原类型5条、扩大枚举新增2条、环岛遍历新增3条、真实接入节点新增5条、独立小端点调整新增2条；另8条待查（3条几何/方向、3条来源位置、2条端点定义/到达）。17条汇总只表示不同实验条件下的证据存在，不能用于统一规则准确率、正式采纳或暴露量覆盖；不跨候选拼接两端，也不合并年度不同计数点身份。

`data/processed/endpoint_evidence_review_v1/`保存`review.json`、50行`team_review.csv`及输入输出版本审计。`GET /data/road-links/experiments/review`核对当前配置/上游版本、基线和来源，重新计算同候选证据及阶段汇总，与保存结果严格对照，缺失或陈旧返回503。原接口保持原统计；真实TestClient返回HTTP200，未重启现有服务。

57在上述校验后生成无外部依赖的 `reports/endpoint_evidence_review.html`，嵌入证据版本、条件与原始文字，支持年份、阶段、未决类别、文字搜索和候选ID展开；这是本地快照，来源更新后重新生成。17项新增自动测试覆盖身份/重复、阶段包含关系、原候选关联、静态合格条件、误采纳、汇总陈旧等；Playwright桌面与390像素浏览器验证筛选、空结果、详情和年度原ID。报告 `docs/endpoint_evidence_review.md`；接口记录 `reports/endpoint-review-api-verification.json`；浏览器记录 `reports/endpoint-review-browser-verification.json`。候选正式修改0、采纳0，训练暴露量未就绪。
