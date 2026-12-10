from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
file_path = ROOT / "data/processed/london_collisions_2025.parquet"

# 直接读取已经保存的伦敦数据
data = pd.read_parquet(file_path)

# 拼接日期和时刻，例如：04/02/2025 15:00
time_text = data["date"].str.strip() + " " + data["time"].str.strip()

# 转换为程序能够处理的日期时间
event_time = pd.to_datetime(
    time_text,
    format="%d/%m/%Y %H:%M",
    errors="coerce"
)

print("总记录数：", len(data))
print("成功解析数：", event_time.notna().sum())
print("无法解析数：", event_time.isna().sum())

print("\n前5条事故时间：")
print(event_time.head(5))

# 如果存在无法解析的记录，显示原始内容以便检查
bad_rows = data.loc[
    event_time.isna(),
    ["collision_index", "date", "time"]
]

print("\n无法解析的记录（最多显示10条）：")
print(bad_rows.head(10))

# 附加伦敦时区；遇到重复或不存在的本地时刻，先标记为 NaT
local_time = event_time.dt.tz_localize(
    "Europe/London",
    ambiguous="NaT",
    nonexistent="NaT"
)

# 日期格式正确，但附加时区后无法确定的记录
needs_review = event_time.notna() & local_time.isna()

print("\n时区检查：")
print("可以确定时刻的记录数：", local_time.notna().sum())
print("需要复核时区的记录数：", needs_review.sum())

print("\n需要复核的原始记录：")
print(
    data.loc[
        needs_review,
        ["collision_index", "date", "time"]
    ].head(10)
)

# 复制数据，保留全部记录和原始 date、time 字段
result = data.copy()

# 保存带时区的时间，以及统一的 UTC 时间
result["event_time_local"] = local_time
result["event_time_utc"] = local_time.dt.tz_convert("UTC")

# 分别标记格式解析失败、时区需要复核
result["time_parse_failed"] = event_time.isna()
result["time_needs_review"] = needs_review

output_dir = ROOT / "data/processed"
output_dir.mkdir(parents=True, exist_ok=True)

# 使用新文件名，保留之前的伦敦数据文件
result_file = output_dir / "london_collisions_2025_with_time.parquet"
result.to_parquet(result_file, index=False)

# 单独导出需要复核的记录，方便查看
review_file = output_dir / "london_time_review_2025.csv"
result.loc[
    needs_review,
    ["collision_index", "date", "time"]
].to_csv(review_file, index=False, encoding="utf-8-sig")

# 读回文件，检查保存结果
saved = pd.read_parquet(result_file)

print("\n保存后总记录数：", len(saved))
print("保存后有效 UTC 时间数：", saved["event_time_utc"].notna().sum())
print("保存后待复核记录数：", saved["time_needs_review"].sum())
print("数据文件：", result_file)
print("复核清单：", review_file)
