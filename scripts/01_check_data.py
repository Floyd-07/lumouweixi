"""第一课：读取真实事故表，检查数据；不修改、删除原始记录。"""

import hashlib
import json
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "stats19"
CSV_PATH = RAW / "dft-road-casualty-statistics-collision-2025.csv"
GUIDE_PATH = RAW / "dft-road-casualty-statistics-road-safety-open-dataset-data-guide-2025.xlsx"
REPORT_PATH = ROOT / "reports" / "01-data-check.json"


def inspect_codes(data):
    """按官方字典统计特殊编码；空白和编码缺失分别报告。"""
    book = load_workbook(GUIDE_PATH, read_only=True, data_only=True)
    special_codes = {}
    for table, field, code, label, _note in book["2024_code_list"].iter_rows(
        min_row=2, values_only=True
    ):
        if table != "collision" or field not in data.columns or code is None:
            continue
        label = str(label or "")
        if str(code) == "-1" or any(
            word in label.lower()
            for word in ["missing", "unknown", "deprecated", "predates", "not known"]
        ):
            special_codes[(field, str(code))] = label
    book.close()

    # 即使字典没有同名字段说明，也单独列出实际出现的 -1，避免漏报。
    for field in data.columns:
        if data[field].eq("-1").any():
            special_codes.setdefault(
                (field, "-1"), "未找到同名字段的编码说明，需进一步核对字典"
            )
    result = []
    for (field, code), meaning in special_codes.items():
        count = int(data[field].eq(code).sum())
        if count:
            result.append({"field": field, "code": code, "meaning": meaning, "rows": count})
    return result


def main():
    # 1. 把 CSV 读成表格。全部先按字符串读取，保留编号的前导零。
    # keep_default_na=False：不擅自把 NA 等文本变成空值。
    data = pd.read_csv(CSV_PATH, dtype="string", keep_default_na=False, encoding="utf-8-sig")

    # 2. shape 是“行数、列数”；head(5) 是前五行；columns 是字段名。
    rows, columns = data.shape
    preview_fields = ["collision_index", "date", "longitude", "latitude", "collision_severity"]
    print("第一课：读懂一份事故数据\n")
    print(f"事故记录：{rows:,} 行；字段：{columns} 列")
    print("\n前十行（只展示五个关键字段）：")
    print(data[preview_fields].head(10).to_string(index=False))

    # 3. 官方日期格式是 日/月/年；解析失败保留为 NaT，单独统计。
    date_text = data["date"].str.strip()
    dates = pd.to_datetime(date_text, format="%d/%m/%Y", errors="coerce")
    date_min = dates.min().date().isoformat() if dates.notna().any() else None
    date_max = dates.max().date().isoformat() if dates.notna().any() else None
    blank_dates = int(date_text.eq("").sum())
    invalid_dates = int((date_text.ne("") & dates.isna()).sum())

    # 4. 空白、重复与特殊编码分开检查，不自动删除或填零。
    blank_counts = {field: int(data[field].str.strip().eq("").sum()) for field in data.columns}
    ids = data["collision_index"].str.strip()
    duplicate_ids = int(ids[ids.ne("")].duplicated().sum())
    duplicate_rows = int(data.duplicated().sum())
    codes = inspect_codes(data)
    print(f"\n日期范围：{date_min} 至 {date_max}")
    print(f"日期空白：{blank_dates}；非空但无法解析：{invalid_dates}")
    print(f"事故编号空白：{blank_counts['collision_index']}")
    print(f"重复编号（超出首次的行数）：{duplicate_ids}")
    print(f"整行重复（超出首次的行数）：{duplicate_rows}")
    print("\n有空白的字段（各字段计数可能来自同一条记录）：")
    nonempty_counts = {field: count for field, count in blank_counts.items() if count}
    for field, count in nonempty_counts.items():
        print(f"  {field}: {count}")
    if not nonempty_counts:
        print("  无")
    print(f"\n特殊编码：发现 {len(codes)} 种字段与编码组合，详细计数见报告。")
    print("例如 -1 和天气编码 9 有各自含义；不能当作 0，也不能一律删除。")
    print("\n全部字段：\n" + "\n".join(f"  {field}" for field in data.columns))

    # 5. 保存检查结果到 reports；不写回 data/raw 原始文件。
    with CSV_PATH.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    report = {
        "source_file": CSV_PATH.relative_to(ROOT).as_posix(),
        "sha256": digest,
        "rows": rows,
        "columns": columns,
        "fields": list(data.columns),
        "date_format": "%d/%m/%Y",
        "date_min": date_min,
        "date_max": date_max,
        "blank_dates": blank_dates,
        "invalid_nonblank_dates": invalid_dates,
        "blank_identifiers": blank_counts["collision_index"],
        "duplicate_identifiers_after_first": duplicate_ids,
        "duplicate_rows_after_first": duplicate_rows,
        "blank_cells_by_field": blank_counts,
        "special_codes_observed": codes,
        "scope_note": "尚未筛选伦敦。读取与检查成功不等于数据完全合格或模型训练成功。",
        "code_check_note": "按字典同名字段匹配并补充 -1；不是全部字段编码合法性的完整验证。",
    }
    REPORT_PATH.parent.mkdir(exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告已保存：{REPORT_PATH}")
    print("\nDATA CHECK COMPLETED — 读取与检查已完成；原始文件未修改。")


if __name__ == "__main__":
    main()
