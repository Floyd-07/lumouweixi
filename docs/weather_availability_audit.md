# 历史天气预报可得性审计

本轮只抽查伦敦中心点，不能据此宣称全年或全伦敦完整覆盖。原始JSON、请求参数、UTC获取时间和SHA256分别保留。

| 接口样例 | HTTP | 小时数 | 温度有效数 | 降水有效数 | 风速有效数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| single_ecmwf_2023-01-02 | 400 | — | — | — | — |
| single_ecmwf_2024-01-02 | 400 | — | — | — | — |
| single_ecmwf_2024-03-01 | 400 | — | — | — | — |
| single_ecmwf_2024-04-01 | 200 | 48 | 48 | 47 | 48 |
| single_ecmwf_2025-01-02 | 200 | 48 | 48 | 47 | 48 |
| stitched_history_gfs_2021-01-01 | 200 | 24 | 0 | 0 | 0 |
| fixed_lead_gfs_2021-01-01 | 200 | 24 | 0 | 0 | 0 |
| stitched_history_gfs_2021-04-01 | 200 | 24 | 24 | 24 | 24 |
| fixed_lead_gfs_2021-04-01 | 200 | 24 | 24 | 0 | 0 |
| stitched_history_gfs_2024-04-01 | 200 | 24 | 24 | 24 | 24 |
| fixed_lead_gfs_2024-04-01 | 200 | 24 | 24 | 24 | 24 |

## 使用约束

- HTTP 400的具体返回原因保留在机器清单中，不与网络故障混为一谈。有效数不足时不补零；官方所称的起始月份不等于从该月1日就完整。
- Historical Forecast 是不同批次前几小时拼接的连续历史序列，不代表在共同预测起点可知的未来天气。
- Previous Runs 的 previous_day1 等是各有效时刻的固定提前量，不能直接当成某一批次的完整未来窗口。
- Single Runs 保留指定初始化批次。官方说明ECMWF IFS从2024年3月起归档，其他模型从2026年4月2日起；具体变量仍需实测。
- 初始化时间不等于发布时间。未核验 available_at 和延迟口径前，所有抽查记录均禁止接入预测特征。
- HTTP 200但所有值为null仍然是无数据；变量缺失、长度错位、时区不符、未来批次均不能通过检查。
- 不以事故表中事后记录的天气替代当时可获得的预报。2016–2020天气预报仍未取得。
- 来源条款：免费API用于非商业用途，限制低于每日10,000次、每小时5,000次、每分钟600次；数据需按CC BY 4.0署名。当前仅作学术原型抽查，未购买服务。

来源：

- https://open-meteo.com/en/docs/single-runs-api
- https://open-meteo.com/en/docs/previous-runs-api
- https://open-meteo.com/en/docs/historical-forecast-api
- https://open-meteo.com/en/terms

复现：`.venv/Scripts/python.exe scripts/20_audit_weather_availability.py`。已缓存且哈希一致的响应会复用；网络失败保留在清单中，可重跑。
