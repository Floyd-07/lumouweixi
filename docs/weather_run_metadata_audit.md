# 天气预报批次时间证据

逐批次核验初始化、归档创建、当前滚动接口可得时间；没有把这些时间混用。原始JSON、获取时间、响应头和SHA256均保留。

| 元数据 | 初始化UTC | 当前接口可得/归档创建UTC | 证据含义 |
| --- | --- | --- | --- |
| rolling_ecmwf_latest | 2026-12-06T06:00:00+00:00 | 2026-12-06T12:01:56+00:00 | 当前滚动接口可得时间，不是历史单批次证据 |
| single_ecmwf_latest | 2026-12-06T06:00:00+00:00 | 2026-12-06T12:02:41+00:00 | 归档创建时间，不是原始预报发布时间 |
| single_ecmwf_2024_04_01 | 2024-04-01T00:00:00+00:00 | 2026-07-02T09:30:49+00:00 | 归档创建时间，不是原始预报发布时间 |
| single_ecmwf_2025_01_02 | 2025-01-02T00:00:00+00:00 | 2026-07-01T16:47:32+00:00 | 归档创建时间，不是原始预报发布时间 |

## 结论与实现边界

1. 最新元数据提供last_run_availability_time，官方要求额外等待10分钟以减小多服务器同步差异；last_run_modification_time只是下载转换完成时间。
2. 历史Single Runs元数据中的created_at可能远晚于初始化时间，表示归档文件创建，不能据此推断当年何时已发布。HTTP Last-Modified也不能代替历史发布时间。
3. 当前某一批次的延迟实测值不能推广为2024/2025全年固定延迟，更不能套用到2016–2020；历史延迟策略仍未核验。
4. 暂不开放历史天气特征。若后续从现在开始做前瞻验证，应在预测起点前保存指定批次的完整响应及实际获取时间；不能仅保存latest元数据或请求参数。
5. 降水首小时缺失有官方存储机制解释：后向累积/平均变量在逐批次分发中不含首时间步，因此不能自行补零。

复现：`.venv/Scripts/python.exe scripts/22_audit_weather_run_metadata.py`默认校验缓存；加`--refresh`采集新证据并保留旧目录。此脚本未创建定时采集任务。

来源：

- https://open-meteo.com/en/docs/model-updates
- https://github.com/open-meteo/open-data#data-organization
- https://github.com/open-meteo/open-data#updates-to-real-time-weather-forecasts
