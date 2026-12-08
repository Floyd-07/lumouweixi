# 固定25条道路链路的端点证据总览

本表整合现有独立实验，正式采纳0条。每年25条记录按原始年度计数点ID列出，不合并2024 CP16746与2025 CP97314。阶段条件不同，‘具备候选证据’只能解释为在各自实验条件下有同一合格候选的双端证据，不能作为统一规则下的通过率或全伦敦准确率。

| 年份 | 原类型规则 | 扩大候选搜索新增 | 环岛实际遍历新增 | 真实接入节点新增 | 独立端点调整新增 | 仍待查 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2024 | 5 | 2 | 3 | 5 | 2 | 8 |
| 2025 | 5 | 2 | 3 | 5 | 2 | 8 |

表内按首次具备证据的阶段互斥计数，每条每年只计一次；相同候选在多个阶段出现时不能重复累计。候选数量与道路记录数量也不能混用。

| 阶段 | 本阶段条件 |
| --- | --- |
| original_typed_endpoints | 原12条上限候选；同节点/精确街名/行政边界等按原类型核查，未引入环岛整体解释 |
| expanded_candidate_search | 相同源边和30米端点，独立扩大至120条候选上限；搜索长度预算保持原值 |
| ring_traversal | 原候选；端点30米实际源区间含对应闭环way，采用待确认的环岛整体语义 |
| ring_contact_node | 原候选；实际到达同ID目标道路/环岛接入节点，仍采用待确认的环岛整体语义 |
| adjusted_terminal_interval | 另建实验候选；同源边延长不超过3米，重验几何/方向/支持静态限制，仍依赖环岛整体语义 |

| 2025计数点 | 道路 | 起点原文 | 终点原文 | 首次证据阶段/未决类别 |
| --- | --- | --- | --- | --- |
| 17024 | A408 | A4 | A3044 | ring_traversal |
| 17676 | A5109 | A5 | A5100 | expanded_candidate_search |
| 17732 | A217 | B2230 | A232 | adjusted_terminal_interval |
| 27674 | A4005 | A4089 | A4090 | original_typed_endpoints |
| 36120 | A4 | A3002 | M4 J2 | endpoint_definition_or_actual_reach_unresolved |
| 36803 | A206 | A2204 | A205 | descriptor_source_position_disagreement |
| 37103 | A402 | A315 | A219 | geometry_or_direction_checks_incomplete |
| 38364 | A2043 | A3(T) | A308 | geometry_or_direction_checks_incomplete |
| 38815 | A21 | A233 | A222 | original_typed_endpoints |
| 46121 | A4 | A316 roundabout | LA Boundary | endpoint_definition_or_actual_reach_unresolved |
| 46211 | A12 | A118/A127 | MAYLANDS WAY | descriptor_source_position_disagreement |
| 46817 | A222 | LA Boundary | A214 | expanded_candidate_search |
| 46833 | A232 | A215 | LA Boundary | ring_contact_node |
| 47505 | A1009 | A112 | LA Boundary | original_typed_endpoints |
| 56256 | A21 | B2158 Farnborough Hill | A232 | ring_contact_node |
| 56694 | A316 | B353 | A205 | descriptor_source_position_disagreement |
| 56708 | A312 | A311 | A313 | ring_contact_node |
| 56711 | A316 | LA Boundary | A310 | original_typed_endpoints |
| 58197 | A4 | LA Boundary | A312 | adjusted_terminal_interval |
| 6243 | A20 | A205 | A208 | ring_traversal |
| 6783 | A223 | A211 Maidstone Rd | A2018 | ring_traversal |
| 7064 | A410 | A409 | A4140 | ring_contact_node |
| 73165 | A232 | LA Boundary | A214 | original_typed_endpoints |
| 92072 | A117 | lat: 51.5111 long: 0.0686 | lat: 51.5204 long: 0.0588 | geometry_or_direction_checks_incomplete |
| 97314 | A206 | Charlton Church Lane | A2204 | ring_contact_node |

未决项分为三类：3条几何/方向失败记录（CP37103、38364、92072），3条来源/描述位置差异（CP36803、46211、56694），2条端点定义或实际到达未完成（CP36120、46121）。来源距离只作几何上下文，不是路口连接证据；大型路口、行政边界以及2016–2020事故/天气历史可得性问题仍然保留。

当前执行方案：保持正式路径和原端点规则，把各类证据作为分层辅助结果对外提供给本地质量界面。继续实现只读汇总与质量核验，不需要为每次可逆诊断暂停确认。

后续若要改变正式结果，须分别讨论：是否将编号文字按整个显式环岛解释；是否允许同源边移动端点；是否调整全体路径候选枚举策略。这些决定还需要交通工程口径、独立样本评估和历史有效性，不能因为本固定疑难样本的数量增加就自动采用。当前不执行全局采纳、不赋AADF、不创建训练标签。

机器结果 `data/processed/endpoint_evidence_review_v1/review.json`；完整清单 `team_review.csv`，每条保留各阶段同一候选的见证ID；audit登记配置、来源及输出SHA256。复现：`scripts/56_build_endpoint_evidence_review.py`。

只读接口：`GET /data/road-links/experiments/review`。请求时重新从候选明细配对、逐阶段汇总，并核对汇总输入版本和保存结果；缺文件、陈旧配置/基线/来源、年度身份冲突、阶段证据丢失或与保存汇总不一致均返回503。原质量接口及25条实验接口保持原统计。真实产物经FastAPI TestClient得到HTTP200；未重启现有服务器，不表示旧进程已加载路由。

本地中文复核页：运行 `scripts/57_render_endpoint_review_page.py` 生成 `reports/endpoint_evidence_review.html`，可直接用浏览器打开。支持年份/阶段/未决类别/文字筛选、记录详情、候选见证ID及来源距离提示；不用网络和外部资源。页面是证据快照，来源变化后重新运行56、57生成。

页面中的“当前几何/方向专项复核”是另一个只读补充区，不合并进以上17/8阶段统计。生成时会核验CP37103/A402、CP38364/A2043和CP92072/A117最新专项清单及逐方向AADF原件哈希；任何来源陈旧或产物被改写都会拒绝生成。该区表明A117七条反向候选未采纳、未赋AADF。Playwright在桌面与390像素视口复核年份切换、三行补充记录、旧阶段统计与0采纳状态；手机宽度下document宽度仍390、页面无横向溢出，控制台无错误/警告。截图 `output/playwright/endpoint-review-mobile.png`，记录 `reports/endpoint-review-followup-browser-verification.json`。

验证：17项新增自动检查覆盖候选/年度身份、阶段单调性、同一候选配对、误采纳、陈旧汇总等；完整回归142项通过。Playwright实测中文页面筛选、空结果、候选见证、2024原ID、小屏390像素及1440像素显示；最终页面控制台无错误。浏览器检查记录 `reports/endpoint-review-browser-verification.json`，接口实测 `reports/endpoint-review-api-verification.json`。
