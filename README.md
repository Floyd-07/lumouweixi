# 路眸危析 LuMou

路眸危析是团队面向道路风险预测、交通事件分析和证据组织的研发主仓库。当前代码以风险数据处理、道路单元构建、审计接口和可复现实验为主，后续按团队分工接入事件引擎、风险引擎、证据引擎、智能体和平台工作台。

主仓库地址是 [Floyd-07/lumouweixi](https://github.com/Floyd-07/lumouweixi)。开发阶段继续使用公开仓库，所有成员应遵守数据、模型和凭据排除规则。

## 团队分工

- 吴义锋：事件引擎，负责检测跟踪、弱标定 BEV、EventNet 和 QualityGate。
- 李谷涛：风险引擎，负责 STATS19、OSM、AADF 数据处理、EB-SPF、图模型和风险特征。
- 付一顺：系统整合，负责 FastAPI、Vue3 工作台、任务队列、证据引擎、智能体、SUMO 集成和离线演示。

分工依据团队路线文档，跨模块接口先通过文档和样例数据约定，再合并实现。

## 第一次使用

1. 双击 `first-data.cmd`，查看事故记录数、字段和日期范围；简明操作说明在 `docs/01_first_data.md`。
2. 双击 `open-project.cmd` 打开编辑器，按提示确认这是你自己的项目目录，再打开 `scripts/01_check_data.py` 看读取代码。
3. 需要检查工具时，双击 `check-environment.cmd`；`ALL CHECKS PASSED` 表示主要工具可以运行。
4. 需要交互式实验时，双击 `start-jupyter.cmd`，保持启动窗口打开；结束实验时在该窗口按 Ctrl+C。

编辑器已配置使用项目中的 `.venv`。不需要重新安装 Python，也不需要手动执行 PowerShell 环境激活脚本。

## 目录与代码分区

- `data/raw`：原始数据，保留下载原件。
- `data/processed`：清洗和样本构造结果。
- `scripts`：可以重复执行的脚本。
- `notebooks`：交互式探索与学习。
- `reports`：环境检查、数据检查及后续实验结果。
- `models`：后续模型文件。
- `requirements.in`：直接依赖清单。
- `requirements.txt`：安装验证后保存的完整版本清单。
- `server`：FastAPI 后端与数据质量接口。
- `tests`：回归测试和接口测试。
- `configs`：数据和实验配置。
- `docs`：数据审计、决策记录和项目状态。
- `web`、`algorithms`、`sim`：后续按团队分工扩展的平台、模型和仿真模块。

原始数据、处理数据、大模型权重、实验输出、虚拟环境和本机凭据不提交到 Git。对应路径已写入 `.gitignore`，共享数据通过团队数据母盘和清单管理。

## 开发环境

- Windows 11 + PowerShell，项目当前已在 Python 3.12.9 环境验证。
- 使用项目根目录的 `.venv`，依赖版本见 `requirements.txt`。
- 后续团队环境统一到 Python 3.11 后，需要重新安装依赖并完成回归测试。
- 本地后端可用 `.\.venv\Scripts\python.exe -m uvicorn server.main:app --reload` 启动。

## 测试与代码检查

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
.\.venv\Scripts\python.exe -m ruff check .
```

数据脚本默认读取本机数据目录，缺少原始数据时只运行不依赖数据文件的测试。实验结果和审计结论写入 `docs` 或 `reports`，并保留复现命令、输入版本和限制说明。

## 提交与协作约定

- 分支按 `wyf/*`、`lgt/*`、`fys/*` 或 `fix/*` 命名，功能完成后通过 Pull Request 合并到 `main`。
- 提交信息使用简短动词开头，例如 `Add route quality audit` 或 `Fix boundary API validation`。
- Pull Request 说明改动目的、影响范围、测试命令和未解决限制。涉及数据或模型时，同时记录来源、版本和哈希。
- `main` 只接受 Pull Request，至少一名审阅者通过后才能合并；禁止强推、禁止直接删除分支保护。
- 不同历史的本地工作线先建立对照分支和合并方案，经团队确认后再合并。当前 `wyf/codex` 暂不并入 `main`。

## 工具用途

- VS Code：编辑代码与查看项目。
- Git：保存代码版本。
- Python、pandas、NumPy：读取、清洗和统计数据。
- GeoPandas、NetworkX：处理道路空间信息和关系。
- scikit-learn、LightGBM：建立和评价简单模型。
- JupyterLab：一小段一小段地运行实验。
- FastAPI、Uvicorn：后续提供模型接口。
- pytest、Ruff：检查功能与代码问题。
- Node.js、npm：后续前端开发。

## 已安装的 Codex skills

- `jupyter-notebook`：协助建立清晰、可复现的实验笔记本。
- `playwright`：协助检查网页交互和浏览器流程。
- `security-best-practices`：在明确请求时检查 Python 或前端代码的安全问题。
- `screenshot`：在请求截图或需要界面核查时提供截图流程。

这些 skills 位于用户的 Codex skills 目录，会在下一轮对话中可用；它们不是 Python 软件包。

## 下一步

当前已进入真实项目的数据审计阶段，进度以 `docs/project_status.md` 为准。`docs/01_first_data.md` 保留作入门练习；现有道路单元、多年事故、边界和交通量产物的复现命令见下方。先核验更早事故与预报可得时间，再确定训练样本和时间切分。

环境检查脚本中的数据是人工生成的小样例，仅用于确认工具能运行，不能用于证明项目效果。

## 当前可以运行的项目链路

- 双击 `rebuild-data.cmd`，或运行 `.\.venv\Scripts\python.exe scripts/run_data_pipeline.py`：从原始 CSV 依次重建伦敦筛选、时间处理和空间点产物。
- 运行 `.\.venv\Scripts\python.exe -m uvicorn server.main:app --reload` 启动本机后端。
- 浏览器访问 `http://127.0.0.1:8000/data/summary` 查看数据规模；`http://127.0.0.1:8000/data/quality` 查看时间和坐标检查；`/docs` 提供交互测试。
- 运行 `.\.venv\Scripts\python.exe -m pytest -q tests` 验证空间点转换、接口和合成道路图。
- 数据状态、限制与待办见 `docs/project_status.md`；坐标审计见 `docs/coordinate_audit_2025.md`。

## 固定道路快照

固定来源配置位于 `configs/risk/osm_snapshot.json`，使用 2025-01-01 的 Geofabrik 大伦敦快照，先服务于 2025 年工程原型。

1. 下载并验证原件：`.\.venv\Scripts\python.exe scripts/05_download_osm.py`。
2. 快照下载成功后，读取 PBF、筛机动车道路、投影并保存道路图：`.\.venv\Scripts\python.exe scripts/06_build_road_graph.py`。

下载失败会返回非零状态并写 `reports/osm-download-status.json`。现已登记付卿在 `D:/lumou` 下载的历史原件，真实道路图已构建并验证。快照的实际数据截止时间为2025-01-01 21:21 UTC；官方独立MD5不可用的限制如实记录在清单中。

3. 初步道路距离覆盖审计：`.\.venv\Scripts\python.exe scripts/07_audit_road_proximity.py`。
4. 生成道路与事故点总览：`.\.venv\Scripts\python.exe scripts/08_plot_road_audit.py`，图片位于 `reports/london_road_audit_2025.png`。

报告在 `docs/road_graph_audit_2025.md`。30米内道路几何覆盖98.95%，尚不代表完成最终道路单元匹配；候选搜索半径、第二近距离的50米截断与路口歧义都保留在诊断结果中。

练习与当前原型继续使用已验证的 Python 3.12.9 环境。团队 Python 3.11 环境尚待另建并重验；当前 requirements.txt 仅锁定 3.12 环境，不声称已验证跨版本兼容。

## 道路单元与事故匹配初版

在道路图和事故空间点已生成后，双击 `build-road-units.cmd`，或运行：

```powershell
.\.venv\Scripts\python.exe scripts/run_road_units.py
```

流程依次生成道路单元、逐事故候选归属、候选清单、拓扑邻接、来源长度分配、9组参数对比与人工复核样例。参数在 `configs/risk/road_units.json`，产物在 `data/processed/road_units_v1`。

当前初版：交叉口87,782个、路段118,031个；事故候选归属20,629条，未匹配240条，歧义2,031条。参数仍待交通工程复核，没有生成最终训练标签。道路单元数量高于原规划估计，当前保持真实提取结果，不按预估数量强行删路。

审计报告：`docs/road_unit_matching_2025.md`；局部图：`reports/road_unit_review_examples.png`。运行测试：`.\.venv\Scripts\python.exe -m pytest -q tests`。新阶段的源边来源、短路段、闭环、输入乱序稳定编号及歧义均有专门检查。

## 官方边界与交通量审计

已下载ONS 2024年12月伦敦33区BFE边界，以及DfT伦敦计数点、2000–2025年AADF和分方向AADF原件。

```powershell
.\.venv\Scripts\python.exe scripts/run_external_audit.py
```

当前区内参考点单元203,531个；20,869条事故中1条位于区外约1.69米。数据全部保留，没有覆盖原始单元和事故。

2025年2,050个交通计数点可关联到2,035个区内候选单元（约1%），只代表当前点到单元的候选关联，不是DfT道路链路的已验证暴露量覆盖率。Counted/Estimated、年度坐标差异、分方向重复与合计差异均单列诊断，交通量尚未作为预测输入。

来源清单和限制见 `docs/external_data_sources.md`；结果见 `docs/official_boundary_audit.md`、`docs/aadf_coverage_audit.md`。

## 多年份事故与交通量道路编号诊断

```powershell
.\.venv\Scripts\python.exe scripts/run_history_audit.py
.\.venv\Scripts\python.exe scripts/18_audit_aadf_road_corridors.py
```

2021–2025五年伦敦原始事故共111,335条，已逐年保留完整事件、时间/坐标质量标记、官方边界归属、固定路网候选和稀疏单元日记录。20条时区歧义、1条无网格坐标均保留。第一批五年不是将8–10年计划缩减为五年；更早原件需通过官方全量档案或已核验归档来源继续获取。

重要：2025道路快照用于历史事故回溯候选，并不代表2021–2024历史道路真值。所有记录保留 `road_snapshot_temporally_validated=False`，当前没有生成无泄漏训练标签或负样本。

道路编号审计中，A1/A10等精确区分；种子沿唯一同编号道路保守延伸，遇分叉、记录起终交叉道路或长度预算停止。2025年1,742个计数点产生种子建议，有界走廊触及11,387个区内候选单元。尚未验证完整链路端点、方向和层高，交通量值没有填入单元；不把建议数当作暴露量覆盖率。

报告：`docs/multiyear_collision_audit.md`、`docs/aadf_road_corridor_audit.md`。产物：`data/processed/collision_history_v1`、`data/processed/aadf_corridor_v1`。

## 更早事故档案与历史天气

```powershell
.\.venv\Scripts\python.exe scripts/19_extract_earlier_collisions.py
.\.venv\Scripts\python.exe scripts/20_audit_weather_availability.py
```

19下载官方完整事故档案，完整校验后才提取2016–2020派生年度CSV。本机两种方式的下载均中断，目前没有新增已验证年份。失败片段不能用于提取，现有2021–2025产物保持可用；情况见 `docs/collision_archive_acquisition_status.json`。

20已完成11组伦敦中心点天气接口抽查，缓存原始响应和SHA256，并检查逐变量有效数。HTTP 200不代表有值；不同批次拼接的历史序列不代表共同预测起点已知的未来天气。完整预报批次的发布时间仍待核验，当前所有天气样例都未接入模型。

报告：`docs/weather_availability_audit.md`；请求与结果清单：`docs/weather_availability_manifest.json`。离线测试覆盖缺变量、全空、未来批次、发布时间缺失和不完整窗口。

## 官方主干道路端点与天气批次证据

```powershell
.\.venv\Scripts\python.exe scripts/21_audit_major_road_links.py
.\.venv\Scripts\python.exe scripts/22_audit_weather_run_metadata.py
.\.venv\Scripts\python.exe scripts/23_audit_link_endpoint_candidates.py
```

21取得并核验官方MRDB年度ZIP，2024/2025伦敦1,828/1,835个主干道计数点全部按精确ID对应。文件中的几何仅有两个顶点，是端点连线，不能当作真实道路中心线。23将其端点与真实OSM同编号道路建立候选，2025年1,511条链路的两端均有候选；仍需沿u/v拓扑重建路径，尚未分配交通量。

22记录最新滚动接口与两组历史单批次元数据，默认重放缓存，`--refresh`另存新证据。实测历史批次归档创建于2026年，不能把归档创建时间解释为2024/2025当时的发布时间。历史天气特征仍未开放。

报告：`docs/major_road_links_audit.md`、`docs/major_road_endpoint_candidates_audit.md`、`docs/weather_run_metadata_audit.md`。原始ZIP、JSON和所有候选保留，不覆盖已有事件/道路单元。

## 官方链路的真实道路路径候选

```powershell
.\.venv\Scripts\python.exe scripts/24_reconstruct_major_road_routes.py
.\.venv\Scripts\python.exe scripts/25_review_major_road_routes.py
```

在21、23产物就绪后，24沿同编号OSM节点拓扑搜索，保留并行边、自环和端点位于边中部的来源区间。2024/2025分别有1,338/1,341条链路取得通过当前端点、计数点位置和长度检查的候选；所有路径、失败与截断原因均保留。使用无向物理图，尚未验证方向/层高，不直接分配AADF或视为最终交通量覆盖。

25生成8例可视复核和对应CSV，图片 `reports/major_road_route_review_2025.png`。多候选可能包含端点截取变化；只检出一个也不等于已证明唯一。每个编号最多枚举12条路径，阈值与长度预算见 `configs/risk/major_road_routes.json`。

报告 `docs/major_road_routes_audit.md`；路径、逐源边区间和复核表位于 `data/processed/major_road_routes_v1/`。当前完整回归39项通过；原有事故与道路单元产物不变。

## 路径方向、共同区间与断点诊断

```powershell
.\.venv\Scripts\python.exe scripts/26_diagnose_major_road_routes.py
.\.venv\Scripts\python.exe scripts/27_review_route_diagnostics.py
```

26读取完整有向OSM来源，检查每条候选沿同一遍历方向是否每段均支持；同时对已枚举几何通过候选的物理源边区间求交求并，并诊断缺编号断点。2025年1,300条链路至少有一个源边方向相容候选，41条暂未找到；86条未连通记录中63条发现经过缺编号道路的连接线索，均未加入原候选。

27生成六例针对性复核图 `reports/route_diagnostic_review_2025.png`。缺编号连接长短差异大，不能统一补齐；端点50米只作敏感性比较，正式阈值仍30米。方向相容不代表转弯限制、层高或AADF方向对应已核验。报告 `docs/major_road_diagnostics_audit.md`。

后端新增`GET /data/road-links/quality`，返回各年度真实审计数量及限制；陈旧配置、路径版本不一致或缺文件返回503。真实数据的FastAPI进程内测试通过，未重启旧服务；需要在新代码启动的服务中访问。当前完整回归50项通过，尚未生成可训练暴露量。

## 原始标签核查与短环岛连接实验

```powershell
.\.venv\Scripts\python.exe scripts/28_audit_route_source_evidence.py
.\.venv\Scripts\python.exe scripts/29_experiment_short_roundabout_connectors.py
.\.venv\Scripts\python.exe scripts/30_review_short_roundabout_experiment.py
```

28从已校验PBF原件回查9,682个目标way（全部找到）及1,197条相关限制关系，确认缺编号线索原始标签也没有ref。端点路口只按真实同节点的道路编号留证据，普通街名和纯数字路口保持未判定；限制关系尚未应用。

29单独试验缺编号总长≤50米、原始标签全部为环岛/环行的连接线索，两年各25条。各24条有几何通过候选，22条至少有一个源边方向相容候选，均未加入正式结果；正式配置及原始ref不变。30生成四例对照图 `reports/short_roundabout_experiment_2025.png`。

报告 `docs/route_source_evidence_audit.md`、`docs/short_roundabout_experiment.md`；派生产物分别在 `data/processed/route_source_evidence_v1/`、`data/processed/short_roundabout_experiment_v1/`。当前完整回归56项通过；仍需核查实验路径的完整转弯限制与端点路口。

## 实验路径的转弯限制核查

```powershell
.\.venv\Scripts\python.exe scripts/31_audit_experimental_turn_restrictions.py
.\.venv\Scripts\python.exe scripts/32_review_experimental_turn_findings.py
```

31从固定PBF补全实验路径所涉782个way、2,966个节点和61条相关限制关系，将921条物理源边全部还原为经几何与长度验证的原始节点链，包含简化道路内部的转向。仅对简单、无条件via-node关系做静态motorcar证据检查；条件限制、车辆专用和多段限制仍待查。

两年各25条实验链路中，20条至少一个几何/源边方向相容候选在支持范围内未发现冲突，2条转弯关系待查、2条方向不相容、1条无几何通过候选。全部保持完整转弯合法性未验证，正式结果仍未采纳。32输出逐链路表和四例图 `reports/experimental_turn_review_2025.png`。

报告 `docs/experimental_turn_restrictions_audit.md`；全部来源、关系触发节点、逐候选正反检查在 `data/processed/experimental_turn_audit_v1/`。当前完整回归63项通过。

## 多段转弯限制与端点实际到达

```powershell
.\.venv\Scripts\python.exe scripts/33_audit_via_way_and_endpoint_witnesses.py
.\.venv\Scripts\python.exe scripts/34_review_refined_route_evidence.py
```

33补全via-way关系缺失的7个成员way，按实际原始节点顺序检查from→via→to；CP36120/36803候选实际没有进入受限掉头连接道。两年各22条实验链路至少有一个几何/源边方向相容且支持范围内静态检查未发现冲突的候选；完整通行合法性仍未验证，正式结果采纳0条。

端点见证还要求真实命名路口节点落在同一候选实际经过的部分源边区间内，且沿路距相应端点≤30米。两年各只有CP27674和38815具备同一合格候选的双端实际见证。34将25条实验链路的剩余缺口导出为 `data/processed/via_way_endpoint_audit_v1/team_link_review_{year}.csv`，并生成四例图 `reports/refined_route_evidence_2025.png`。

报告 `docs/via_way_endpoint_audit.md`、`docs/refined_route_review.md`。当前完整回归68项通过；条件限制、车辆口径、历史有效性和端点人工口径尚待核查。

## 端点原文含义核查

```powershell
.\.venv\Scripts\python.exe scripts/35_audit_endpoint_descriptor_semantics.py
.\.venv\Scripts\python.exe scripts/36_review_typed_endpoint_evidence.py
```

35将全体主干道路端点原文区分为道路编号、街名、行政边界、明确坐标及高速路口。25条实验链路的50个描述包含7个行政边界、2个街名、2个坐标；“LA Boundary”用ONS官方行政区边界核查，街名从原始OSM同节点标签精确核查，不作模糊匹配。

两年各5条实验链路在同一静态合格候选上有双端对应类型证据，比只查交叉道路编号时增加3条。尚未确认历史有效性、人工端点口径或完整合法通行，正式结果采纳0条。36生成四类对照图 `reports/typed_endpoint_review_2025.png`。

报告 `docs/endpoint_descriptor_semantics_audit.md`；更新逐链路清单位于 `data/processed/endpoint_descriptor_audit_v1/typed_endpoint_team_review_{year}.csv`。当前完整回归72项通过。

## 端点位置差异诊断与实验接口

```powershell
.\.venv\Scripts\python.exe scripts/37_diagnose_endpoint_offsets.py
```

在25条实验链路上独立比较30/50/100/250米证据范围；每个候选仍须通过原有几何/源边方向/支持静态检查。两年四种诊断距离的双端证据链路数均为5，扩大范围没有增加；4条仅附近有证据但候选没有实际到达，13条缺完整描述证据，3条几何/方向失败。没有将诊断阈值替换正式30米条件，也不将附近不同名称猜作改名。

报告 `docs/endpoint_offset_diagnostics.md`；逐链路缺口、逐端点最近证据距离、原始街名列表与892行逐候选距离比较位于 `data/processed/endpoint_offset_diagnostics_v1/`。

## 三条几何/方向失败的逐候选复核

```powershell
.\.venv\Scripts\python.exe scripts/58_diagnose_geometry_direction_failures.py
```

CP37103（A402）与CP38364（A2043）两年各12条候选均过几何门槛，但方向结果均为`neither_order`；CP92072（A117）两年各12条候选都因长度比官方值短约372米、超过长度容差而几何失败。前两条路径搜索尚未穷尽；当前候选均无同一路径双端实际节点见证，静态转向不冲突不等于完整合法通行。报告 `docs/geometry_direction_failure_diagnosis.md`；逐链路与72条候选独立记录在 `data/processed/geometry_direction_failure_diagnosis_v1/`。正式候选和端点规则未变。

新增`GET /data/road-links/experiments`返回真实实验统计及未就绪标记，与正式路径质量接口区分。陈旧配置、证据哈希、基线版本、年份或30米计数不一致返回503。真实产物的进程内HTTP200验证通过，现有服务器进程未重启。当前完整回归81项通过，实验仍未采纳或赋交通量。

## 四条链路的路径搜索截断核查

```powershell
.\.venv\Scripts\python.exe scripts/38_audit_targeted_route_search.py
.\.venv\Scripts\python.exe scripts/39_review_targeted_route_search.py
```

固定30米端点吸附和相同短环岛实验源边，单独比较12/120条枚举上限。2024/2025均发现CP17676（A5109）、CP46817（A222）存在被12条上限遗漏的合格候选，扩大搜索后同一候选的双端30米证据齐备。CP36120仍受长度预算限制；CP46121当前图内穷尽仍缺证据。新结果独立保存，不改变正式基线或原25条实验接口统计，不赋交通量。

报告 `docs/targeted_route_search_audit.md`；四例图 `reports/targeted_route_search_2025.png`；读回重放280条候选、5,898行源区间、97条原始节点链和12条相关限制关系通过。完整回归84项通过，Ruff通过。搜索完整性、静态检查未发现冲突和完整合法通行分别报告。

## A402/A2043方向冲突的原始way复核

```powershell
.\.venv\Scripts\python.exe scripts/59_audit_direction_conflict_source_ways.py
```

固定PBF重放确认CP37103候选涉及两组`oneway=yes`、`ref=A402`的Goldhawk Road way，分别只能支持路径源顺序或反向；CP38364候选也串联了只能支持相反方向的`oneway=yes`、`ref=A2043` way。每组两种方向证据都出现于所有12条候选。此结论仅针对已枚举路径，候选上限外仍未排除。逐区间原始标签和逐way计数位于`data/processed/direction_conflict_source_audit_v1/`；报告`docs/direction_conflict_source_audit.md`。不调整正式路径或交通量。

## CP92072 的候选截断复核

```powershell
.\.venv\Scripts\python.exe scripts/60_expand_cp92072_search.py
```

相同端点、同一连接边和原几何规则下，候选上限12→120→500后，500条中404条几何合格；其中7条反向单向候选还通过支持范围静态转向检查，原文坐标距实际首尾均不超过30米。搜索仍因500条上限停止；这7条没有正式采纳，AADF方向口径和完整通行仍未验证。报告`docs/cp92072_expanded_search.md`及逐候选、原始节点链、限制关系、停止原因与哈希记录保存在`data/processed/cp92072_expanded_search_v1/`。

最新三条未决项补充清单：`.venv/Scripts/python.exe scripts/61_build_route_failure_followup.py`，结果 `data/processed/route_failure_followup_v1/`，说明 `docs/route_failure_followup.md`。该表用于展示当前细查状态，不覆盖原25条分阶段证据快照。

七条A117反向候选对照图和路边重叠分析：`.venv/Scripts/python.exe scripts/62_review_cp92072_reverse_candidates.py`；报告`docs/cp92072_candidate_review.md`，图`reports/cp92072_reverse_candidates_2025.png`。七条路径共有28条物理路边、并集37条，候选保持未采纳。

A117分方向AADF核查：`.venv/Scripts/python.exe scripts/63_audit_cp92072_aadf_directions.py`；2020–2025每年都有N/S两方向流量，但源元数据未将方向码对应到DfT端点顺序或OSM单行way。报告`docs/cp92072_aadf_direction_audit.md`，未分配任何流量。

中文端点复核页现还展示上述3条专项记录和CP92072方向AADF限制。重新生成时会校验最新补充清单和原件SHA256：`.venv/Scripts/python.exe scripts/57_render_endpoint_review_page.py`。Playwright桌面/390px验证结果见`reports/endpoint-review-followup-browser-verification.json`，页面截图见`output/playwright/endpoint-review-mobile.png`。

## 剩余两处路口的原始节点与长度下界

```powershell
.\.venv\Scripts\python.exe scripts/40_audit_unresolved_endpoint_feasibility.py
.\.venv\Scripts\python.exe scripts/41_review_unresolved_junction_evidence.py
```

完整扫描固定PBF的9,810,227个原始节点，补查简化前证据；两处30米内缺失的描述见证未增加。CP36120停止后的所有路径道路长度至少3,473.56米，高于原几何条件允许的1,800米，仅扩大长度预算不能增加合格候选。CP46121首端距Hogarth Roundabout原始环岛组约23.30米，而A4/A316共用节点约194.10米，保留为“路口整体与单个节点的定义差异”复核线索，不自动改变正式判定。

报告 `docs/unresolved_endpoint_feasibility_audit.md`；两例图 `reports/unresolved_junction_evidence_2025.png`；原始证据与复核清单 `data/processed/unresolved_endpoint_feasibility_v1/`。完整回归87项通过，正式基线和交通量赋值未改变。

## 大型路口结构独立实验

```powershell
.\.venv\Scripts\python.exe scripts/42_experiment_junction_structure_evidence.py
.\.venv\Scripts\python.exe scripts/43_review_junction_structure_experiment.py
```

保持50条候选（两年各25条）和正式条件，比较单节点与原始显式路口结构证据。CP46121的10个circular way组成29节点闭环，A4/A316都有真实接入点，候选首30米确实使用环岛源区间；尾端却在行政边界前8.16米结束，因此整条仍缺双端证据。M4 J2沿3个motorway_link way单向接入A4，实际汇入节点距官方尾端163.93米，仍未满足30米实际到达条件。此范围是单个标记出口支路，不是整个互通边界。

报告 `docs/junction_structure_experiment.md`；三处端点图 `reports/junction_structure_experiment_2025.png`；独立原始证据和逐路径检查位于 `data/processed/junction_structure_experiment_v1/`。完整回归90项通过；结构实验未采纳或改动正式规则。

## 行政边界端点截取缺口

```powershell
.\.venv\Scripts\python.exe scripts/44_audit_boundary_endpoint_gaps.py
.\.venv\Scripts\python.exe scripts/45_verify_boundary_endpoint_gaps.py
```

CP46121尾端距边界最近8.16米，沿同一条A4物理源边继续8.63米才到实际行政区变更交点；位于同一原始way节点段，方向相容，假设延续后的长度593.57米仍在原几何容差内。只记录延续假设，原候选及区间保持不变。

两年合计176项行政边界端点检查已读回重放；每年42项静态合格端点检查中，实际跨界11项，端点距边界10米内21项。此为候选端点检查数，不是链路数或准确率，两类证据分开报告。报告 `docs/boundary_endpoint_gap_audit.md`；图 `reports/boundary_endpoint_gap_2025.png`。完整回归93项通过，正式规则与交通量未变。

## 边界端点诊断质量接口

新增 `GET /data/road-links/experiments/boundaries`，从真实明细展示年度端点检查数、实际跨界数、各距离接近数，以及CP46121同源边延续假设。输出明确标记统计单位、未修改候选、采纳0条及训练暴露量未就绪；原25条实验链路接口统计保持不变。

接口核对配置、基线、登记输入/输出哈希及上游审计，重新汇总明细与CSV/审计统计核对；陈旧、缺失或含义不一致返回503。真实TestClient验证HTTP200，未重启旧服务。说明 `docs/boundary_quality_api.md`；完整回归109项通过，Ruff通过。

## 13条描述证据缺口的原始来源分类

```powershell
.\.venv\Scripts\python.exe scripts/46_triage_missing_endpoint_descriptors.py
.\.venv\Scripts\python.exe scripts/47_review_missing_descriptor_triage.py
```

补查固定PBF全部原始节点及局部highway标签，没有增加新的同节点见证；每年13条链路中12条找到目标与交叉道路接入同一显式闭环环岛的线索，实际路径到达尚未核查。CP56694尚无这种闭环线索，MAYLANDS WAY仍无精确同节点名称；Charlton Church Lane名称证据已有，缺的是另一端A2204连接证据。两年原始计数点ID分别保存，不自动合并。

团队清单 `data/processed/missing_descriptor_triage_v1/team_review.csv`；报告 `docs/missing_descriptor_triage.md`；四例图 `reports/missing_descriptor_triage_2025.png`。完整回归113项通过，Ruff通过，正式候选与规则未变。

## 候选路径的环岛实际到达实验

```powershell
.\.venv\Scripts\python.exe scripts/48_experiment_ring_path_endpoint_evidence.py
.\.venv\Scripts\python.exe scripts/49_verify_ring_path_endpoint_evidence.py
```

保持两年各13条、98个原候选及30米条件，核对首尾窗口实际源way与对应闭环环岛的重叠。每年3条（CP17024、6243、6783）有同一静态合格候选的双端结构实验支持；3条只新增一端支持；7条没有新增端点支持。附近环岛不自动算实际到达，街名和行政边界条件保持原义。

报告 `docs/ring_path_endpoint_experiment.md`；明细与清单 `data/processed/ring_path_evidence_experiment_v1/`；四例图 `reports/ring_path_endpoint_evidence_2025.png`。196条原候选、784项端点及178项实际环岛源重叠检查已重放，完整回归116项通过。道路编号能否解释为环岛整体尚未冻结，正式采纳0条，旧接口统计未合并。

## 环岛接入节点的实际到达

```powershell
.\.venv\Scripts\python.exe scripts/50_experiment_actual_ring_contact_nodes.py
.\.venv\Scripts\python.exe scripts/51_verify_actual_ring_contact_nodes.py
```

“没有经过环岛路段”与“没有到达环岛接入节点”分别检查。候选即使没有正长度环岛way，也可能在目标道路与环岛的真实共用节点开始或结束。本轮要求节点ID一致且在实际截取区间内，节点距官方端点、沿路距候选首尾均≤30米，分别保存遍历与接入证据。

两年均在CP46833、56256、56708、7064及2024 CP16746/2025 CP97314新增同路径双端结构实验支持；加上上轮3条，固定13条样本中共8条获得双端实验支持。CP36803只补齐一端，其余4条无新增接入证据。原始候选和旧实验统计保持不变，正式采纳0条。报告 `docs/ring_contact_node_experiment.md`；图 `reports/ring_contact_node_evidence_2025.png`；独立产物 `data/processed/ring_contact_node_experiment_v1/`。完整回归119项通过，Ruff通过。

## 剩余五条的截取缺口与精确来源位置

```powershell
.\.venv\Scripts\python.exe scripts/52_audit_remaining_endpoint_gaps.py
.\.venv\Scripts\python.exe scripts/53_review_remaining_endpoint_gaps.py
```

CP17732沿同源边再2.12米可到A232原始共用节点；CP58197沿起点外侧同源边约1米可到行政区变更交点。只保存延续假设，未移动候选。扫描全原件1,936,066个way取得精确Maylands Way的5个way与B353的24个way：它们距对应官方端点最近约914/764米；CP36803尾端距最近A205编号物理几何约561米。这三项是来源位置差异，不自动认定改名、重编号或官方描述错误。

报告 `docs/remaining_endpoint_gap_audit.md`；五条清单 `data/processed/remaining_endpoint_gap_audit_v1/team_five_link_review.csv`；图 `reports/remaining_endpoint_gaps_2025.png`。来源读回重放通过，完整回归122项通过，Ruff通过；正式规则、候选及旧接口统计未改。

## 两处小截取缺口的独立调整实验

```powershell
.\.venv\Scripts\python.exe scripts/54_experiment_small_endpoint_adjustments.py
.\.venv\Scripts\python.exe scripts/55_review_small_endpoint_adjustments.py
```

CP17732在同源边延长2.119422米到A232真实节点，CP58197起点向路径外侧延长0.999135米到行政边界交点；两年共4条独立实验候选通过原端点/计数点/长度条件、源边方向及支持范围内静态禁转检查，配合原环岛结构实验，两端证据在同一路径上成立。43条物理源边重新还原，原始转向节点段序列保持一致，仍不表示完整通行或正式端点定义已冻结。

新增来源长度精确分入原有单元，没有新增单元或赋交通量。CP58197理论交点存在约1.82e-11米浮点接触差，实验单列1e-6米数值容差及原始距离，不改变旧正式跨界条件。报告 `docs/endpoint_adjustment_experiment.md`；四条实验清单 `data/processed/endpoint_adjustment_experiment_v1/team_adjustment_review.csv`；图 `reports/endpoint_adjustment_experiment_2025.png`。完整回归125项通过，Ruff通过；正式候选修改0、采纳0，旧接口统计未合并。

## 统一证据清单与中文复核页

```powershell
.\.venv\Scripts\python.exe scripts/56_build_endpoint_evidence_review.py
.\.venv\Scripts\python.exe scripts/57_render_endpoint_review_page.py
```

直接用浏览器打开 `reports/endpoint_evidence_review.html`，按年份、阶段、未决类别或文字筛选，查看原始端点描述、阶段条件和同一路径的见证ID。两年共50条年度记录，每年25条中17条在不同实验条件下具备同路径双端证据：首次支持分别5/2/3/5/2条，另8条待查。各阶段候选或语义不同，不作为统一通过率或准确率，正式采纳0条。

`GET /data/road-links/experiments/review`重新从真实候选构造上述清单，与来源哈希和保存汇总核对，陈旧或不一致返回503。真实TestClient验证HTTP200，未重启旧服务。说明 `docs/endpoint_evidence_review.md`；清单 `data/processed/endpoint_evidence_review_v1/team_review.csv`。完整回归142项、Ruff和桌面/小屏浏览器流程检查通过；页面为本地证据快照，来源变化后重新生成。
