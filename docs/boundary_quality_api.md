# 行政边界端点诊断接口

`GET /data/road-links/experiments/boundaries`

此接口读取已完成的独立实验。统计单位是“候选路径的端点/描述检查”，同一链路可有多条候选，不能作为道路条数、准确率或交通量覆盖率。原 `/data/road-links/experiments` 的25条实验链路统计保持不变。

| 字段 | 含义 |
| --- | --- |
| `years[].boundary_endpoint_checks` | 当年行政边界端点/描述检查数 |
| `years[].qualified_endpoint_checks` | 所属候选通过已有几何、方向及支持静态检查的端点检查数 |
| `years[].qualified_actual_crossing_checks` | 官方端点距边界≤30米，候选首/尾30米实际窗口与边界相交的检查数 |
| `years[].qualified_endpoint_proximity_checks_by_distance_m` | 官方端点仍须≤30米；实际候选端点按1/5/10/30米分别比较的检查数 |
| `continuation_hypotheses` | 沿同一源边延续至行政区变更交点的诊断假设，包含直线/沿路距离与假设长度 |
| `whole_link_counts_computed` | 固定false，本接口不计算整条链路双端通过数量 |
| `actual_candidates_modified` / `baseline_promotions` | 固定0，诊断没有移动实际端点或采纳候选 |
| `evidence_version` | 本次边界端点审计JSON的SHA256，供展示关联版本 |

真实2024/2025结果均为：88项边界端点检查，其中42项属于静态合格候选；实际跨界11项，端点1/5/10/30米接近分别1/14/21/21项。接近与实际跨界不是同一条件，不根据某个接近阈值展示“已验证道路”。

CP46121的两年假设分别保留：最近直线距8.159520米，沿同一原始节点段继续8.625230米到行政区变更交点，原路径584.940636米，假设延续593.565866米。`hypothetical_pair_is_not_validated=true`、`actual_candidate_modified=false`；完整通行、历史边界有效性及训练暴露量均未验证。

接口核对当前配置、上游端点/路口结构配置和审计版本、正式路径基线哈希、登记输入及输出文件哈希。随后从176项端点明细重新汇总，与CSV及审计内统计对照，检查年份、唯一键、布尔标记、距离、假设长度守恒和未采纳状态。缺文件、版本陈旧或内部不一致返回HTTP503，提示重新核查。文件哈希按路径、大小、修改和创建时间缓存；文件版本变化后重新读取哈希。

真实数据已通过FastAPI TestClient得到HTTP200；冷读约0.13秒，第二次约0.02秒，为本机单次测量，不作为性能承诺。验证记录 `reports/boundary-quality-api-verification.json`。未重启已有服务器，不表示旧进程已加载该路由。启动当前版本的服务后，可在 `/docs` 中找到此GET接口。

测试覆盖缺文件、配置/基线/上游/输出陈旧、正确哈希但统计含义不一致、年份错误、重复端点、无效距离、错误跨界/接近标记、错误假设长度、误采纳及哈希缓存失效。当前完整回归109项通过，Ruff通过。
