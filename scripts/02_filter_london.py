from pathlib import Path

import pandas as pd

# 找到项目目录和原始数据文件
ROOT = Path(__file__).resolve().parents[1]
file_path = ROOT / "data/raw/stats19/dft-road-casualty-statistics-collision-2025.csv"

# 读取数据，先把各字段保留为字符串
data = pd.read_csv(file_path, dtype="string", keep_default_na=False)

# 按项目指南，保留行政区代码以 E09 开头的伦敦记录
mask = data["local_authority_ons_district"].str.startswith("E09")
london = data.loc[mask].copy()

# 显示筛选结果
print("伦敦事故记录数：", len(london))
print("行政区代码数：", london["local_authority_ons_district"].nunique())
# 按行政区分组，统计每组的记录数
counts = london.groupby("local_authority_ons_district").size()

# 按记录数从多到少排列
counts = counts.sort_values(ascending=False)

print("\n事故记录数最多的5个行政区：")
print(counts.head(5))

print("\n分组后的行政区数：", len(counts))
print("分组计数合计：", counts.sum())
# 按“日/月/年”把日期文字转换为日期
dates = pd.to_datetime(
    london["date"],
    format="%d/%m/%Y",
    errors="coerce"
)

print("\n日期检查：")
print("最早日期：", dates.min())
print("最晚日期：", dates.max())
print("空白或无法识别的日期数：", dates.isna().sum())

# 检查经度、纬度是否有空白；任意一项为空就计入
missing_coordinates = (
    london["longitude"].str.strip().eq("")
    | london["latitude"].str.strip().eq("")
)

print("\n经纬度至少一项为空白的记录数：", missing_coordinates.sum())
# 准备存放处理结果的文件夹
output_dir = ROOT / "data/processed"
output_dir.mkdir(parents=True, exist_ok=True)

# 保存伦敦事故数据，供后续程序继续处理
london_file = output_dir / "london_collisions_2025.parquet"
london.to_parquet(london_file, index=False)

# 保存行政区统计表，方便查看
counts_file = output_dir / "london_district_counts_2025.csv"
counts_table = counts.reset_index(name="collision_count")
counts_table.to_csv(counts_file, index=False, encoding="utf-8-sig")

# 重新读取刚保存的文件，检查能否读回来
saved_data = pd.read_parquet(london_file)

print("\n伦敦数据已保存到：", london_file)
print("行政区统计已保存到：", counts_file)
print("重新读取后的行数、列数：", saved_data.shape)
