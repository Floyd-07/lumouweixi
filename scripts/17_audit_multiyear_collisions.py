"""多年度事故标准化与固定2025路网的回溯候选审计，不生成无泄漏训练标签。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/collision_history_v1"


def load_script(filename, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def standardize_year(data, year):
    required = {"collision_index", "collision_year", "local_authority_ons_district", "date", "time",
                "location_easting_osgr", "location_northing_osgr"}
    if not required <= set(data.columns):
        raise ValueError(f"Missing required fields: {sorted(required - set(data.columns))}")
    if not data.collision_year.eq(str(year)).all():
        raise ValueError("File year does not match configured year")
    london = data.loc[data.local_authority_ons_district.str.startswith("E09", na=False)].copy().reset_index(drop=True)
    if london.collision_index.str.strip().eq("").any() or london.collision_index.duplicated().any():
        raise ValueError("London event identifiers are missing or duplicated")
    text = london.date.str.strip() + " " + london.time.str.strip()
    parsed = pd.to_datetime(text, format="%d/%m/%Y %H:%M", errors="coerce")
    local_date = pd.to_datetime(london.date.str.strip(), format="%d/%m/%Y", errors="coerce")
    if (local_date.notna() & local_date.dt.year.ne(year)).any():
        raise ValueError("Parsed event date lies outside source year")
    london_time = parsed.dt.tz_localize("Europe/London", ambiguous="NaT", nonexistent="NaT")
    london["local_event_date"] = local_date
    london["event_time_local"] = london_time
    london["event_time_utc"] = london_time.dt.tz_convert("UTC")
    london["time_parse_failed"] = parsed.isna()
    london["time_needs_review"] = parsed.notna() & london_time.isna()
    x = pd.to_numeric(london.location_easting_osgr, errors="coerce")
    y = pd.to_numeric(london.location_northing_osgr, errors="coerce")
    valid = x.notna() & y.notna() & np.isfinite(x) & np.isfinite(y)
    london["coordinate_invalid"] = ~valid
    london["road_snapshot_temporally_validated"] = False
    points = gpd.GeoDataFrame(london, geometry=[Point(float(a), float(b)) if ok else None
                                               for a, b, ok in zip(x, y, valid)], crs=27700)
    return points


def main():
    config = json.loads((ROOT / "configs/risk/collision_history.json").read_text(encoding="utf-8"))
    manifest = json.loads((ROOT / "docs/collision_history_manifest.json").read_text(encoding="utf-8"))
    files = {row["year"]: row for row in manifest["files"]}
    if set(config["years"]) - set(files):
        raise RuntimeError("Not all configured history years have validated originals")
    unit_audit = json.loads((ROOT / "data/processed/road_units_v1/audit.json").read_text(encoding="utf-8"))
    unit_config = json.loads((ROOT / "configs/risk/road_units.json").read_text(encoding="utf-8"))
    if unit_config != unit_audit["config"]:
        raise ValueError("Unit configuration differs from generated units")
    units = gpd.read_parquet(ROOT / "data/processed/road_units_v1/road_units.parquet")
    districts = gpd.read_parquet(ROOT / "data/processed/london_lad_dec2024_bfe.parquet")
    matcher = load_script("10_match_accidents_to_units.py", "history_matching")
    boundary = load_script("14_audit_official_boundary.py", "history_boundary")
    OUT.mkdir(parents=True, exist_ok=True)
    summary, all_ids = [], set()
    for year in config["years"]:
        print(f"[多年事故] {year} 标准化、时间/空间审计", flush=True)
        source = ROOT / files[year]["file"]
        with source.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != files[year]["sha256"]:
                raise ValueError(f"Source checksum changed: {year}")
        data = pd.read_csv(source, dtype="string", keep_default_na=False, encoding="utf-8-sig")
        points = standardize_year(data, year)
        current_ids = set(points.collision_index)
        if current_ids & all_ids:
            raise ValueError("Event identifiers collide across years")
        all_ids.update(current_ids)
        matches, _candidates = matcher.match_units(points, units, unit_config)
        places = boundary.assign_districts(points, districts, "collision_index")
        matches["source_year"] = year
        matches["unit_version"] = unit_audit["version"]
        matches["road_snapshot_temporally_validated"] = False
        result = points.merge(matches.drop(columns="road_snapshot_temporally_validated"), on="collision_index", validate="one_to_one")
        result = result.merge(places, on="collision_index", validate="one_to_one")
        result.to_parquet(OUT / f"london_events_{year}.parquet", index=False)
        # A compact, sparse table of observed event counts. Absent entries do not certify observation/no event.
        countable = result.unit_id.notna() & result.local_event_date.notna()
        observed_counts = result.loc[countable].groupby(["unit_id", "local_event_date"]).agg(
            recorded_event_count=("collision_index", "size"),
            ambiguous_event_count=("ambiguous", "sum"),
            timezone_review_event_count=("time_needs_review", "sum"),
        ).reset_index()
        observed_counts["road_snapshot_temporally_validated"] = False
        observed_counts.to_parquet(OUT / f"recorded_unit_day_counts_{year}.parquet", index=False)
        if int(observed_counts.recorded_event_count.sum()) != int(countable.sum()):
            raise AssertionError("Event count not conserved in sparse aggregation")
        review = result.time_parse_failed | result.time_needs_review | result.coordinate_invalid | result.unit_id.isna() | result.ambiguous | result.outside_london
        result.loc[review, ["collision_index", "date", "time", "coordinate_invalid", "time_parse_failed",
                            "time_needs_review", "unit_id", "ambiguous", "outside_london"]].to_csv(
            OUT / f"review_events_{year}.csv", index=False, encoding="utf-8-sig")
        row = {"year": year, "national_source_rows": len(data), "london_rows": len(result),
               "date_min": result.local_event_date.min().date().isoformat(),
               "date_max": result.local_event_date.max().date().isoformat(),
               "district_codes": result.local_authority_ons_district.nunique(),
               "time_parse_failed": int(result.time_parse_failed.sum()),
               "timezone_review": int(result.time_needs_review.sum()),
               "invalid_grid_coordinates": int(result.coordinate_invalid.sum()),
               "outside_dec2024_london_boundary": int(result.outside_london.sum()),
               "matched_provisionally": int(result.unit_id.notna().sum()),
               "unmatched": int(result.unit_id.isna().sum()),
               "ambiguous_matches": int(result.ambiguous.sum()),
               "recorded_unit_day_rows": len(observed_counts),
               "recorded_events_in_unit_day_aggregation": int(observed_counts.recorded_event_count.sum()),
               "source_column_count": len(data.columns),
               "road_snapshot_temporally_validated": False}
        summary.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    audit = {"years": summary, "total_london_events": len(all_ids), "unit_version": unit_audit["version"],
             "road_snapshot": "2025-01-01T21:21:00Z", "training_labels_ready": False,
             "study_year_range_finalized": False,
             "notes": ["First five-year batch, not a reduction of the intended 8–10 year study scope.",
                       "All pre-2025 assignments are retrospective geometry candidates only, not temporally valid road histories.",
                       "STATS19 reflects police-reported personal injury collisions; no row is not proof of no collision.",
                       "Sparse tables store recorded counts only; no observation mask or dense negative samples are implied.",
                       "Local calendar date can remain known while UTC time is ambiguous."]}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 多年份伦敦事故数据准备与回溯空间审计", "",
             "当前已核验2021–2025年官方年度原件，作为第一批数据准备。完整研究范围仍计划8–10年，2020年及更早需从官方全量档案提取或核验归档来源。训练、验证、校准与测试年份尚未确定。", "",
             "| 年份 | 全国原表 | 伦敦记录 | 时间解析失败 | 时区待复核 | 无效网格坐标 | 固定路网候选 | 未匹配 | 歧义 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in summary:
        lines.append(f"| {row['year']} | {row['national_source_rows']:,} | {row['london_rows']:,} | {row['time_parse_failed']} | {row['timezone_review']} | {row['invalid_grid_coordinates']} | {row['matched_provisionally']:,} | {row['unmatched']} | {row['ambiguous_matches']:,} |")
    lines += ["", f"伦敦总计{len(all_ids):,}条事故，跨年份ID重复为0。完整原件SHA256与记录数见 `collision_history_manifest.json`。", "",
              "## 当前处理的含义", "",
              "使用2025-01-01 21:21 UTC的固定道路快照对历史事故做回溯空间候选映射。它不是历史路网真值，不能据此宣称2010年代或2021–2024的道路属性在事故前已可得。所有行都保留 `road_snapshot_temporally_validated=False`。",
              "每年派生表保留原始44个字段、伦敦本地日期、带时区时间、UTC时间、时间和坐标质量标记、候选单元与边界归属。缺时刻或夏令时歧义不填猜测时间。",
              "稀疏单元日表只汇总已经记录的事故，零记录项未物化，也未声称全部可观测。未匹配不丢失，不能直接把对应范围当作负样本。",
              "## 下一步", "",
              "继续核验更早原件、历史道路/交通量/天气的可得时间，再决定最终年份与窗口。先冻结观测掩码、时区异常处理、边界单元和评测口径，再构造训练样本。", "",
              "复现：`16_download_collision_history.py` → `17_audit_multiyear_collisions.py`；产物 `data/processed/collision_history_v1/`。", ""]
    (ROOT / "docs/multiyear_collision_audit.md").write_text("\n".join(lines), encoding="utf-8")
    print("MULTIYEAR COLLISION AUDIT COMPLETED")


if __name__ == "__main__":
    main()
