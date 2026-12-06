import json
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException

app = FastAPI(title="路眸危析 API")

# 找到之前保存的伦敦数据
ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = ROOT / "data/processed/london_collisions_2025.parquet"
POINTS_FILE = ROOT / "data/processed/london_collision_points_2025.parquet"
BOUNDARY_AUDIT_FILE = ROOT / "data/processed/boundary_audit_v1/audit.json"


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/data/summary")
def data_summary():
    # 文件不存在时，返回明确提示
    if not DATA_FILE.exists():
        raise HTTPException(
            status_code=503,
            detail="伦敦数据文件不存在，请先运行筛选脚本"
        )

    # 读取真实数据并计算统计值
    data = pd.read_parquet(DATA_FILE)

    return {
        "area": "London",
        "record_count": len(data),
        "column_count": len(data.columns),
        "district_count": int(
            data["local_authority_ons_district"].nunique()
        ),
    }


@app.get("/data/quality")
def data_quality():
    """从当前空间点文件汇总质量标记，不把坐标完整误称为匹配成功。"""
    if not POINTS_FILE.exists():
        raise HTTPException(
            status_code=503,
            detail="空间点数据尚未生成，请运行坐标审计脚本",
        )
    columns = [
        "collision_index",
        "event_time_utc",
        "time_parse_failed",
        "time_needs_review",
        "coordinate_invalid",
        "coordinate_outside_broad_bounds",
        "coordinate_inconsistent",
    ]
    data = pd.read_parquet(POINTS_FILE, columns=columns)
    boundary_audit = None
    if BOUNDARY_AUDIT_FILE.exists():
        candidate = json.loads(BOUNDARY_AUDIT_FILE.read_text(encoding="utf-8"))
        if candidate.get("accidents") == len(data):
            boundary_audit = candidate
    return {
        "area": "London",
        "year": 2025,
        "record_count": len(data),
        "time": {
            "timezone": "Europe/London",
            "parse_failed_count": int(data["time_parse_failed"].sum()),
            "needs_review_count": int(data["time_needs_review"].sum()),
            "valid_utc_count": int(data["event_time_utc"].notna().sum()),
        },
        "coordinates": {
            "crs": "EPSG:27700",
            "unit": "metre",
            "invalid_count": int(data["coordinate_invalid"].sum()),
            "outside_broad_bounds_count": int(data["coordinate_outside_broad_bounds"].sum()),
            "inconsistent_with_wgs84_count": int(data["coordinate_inconsistent"].sum()),
            "official_boundary_check_completed": boundary_audit is not None,
        },
        "boundary": {
            "status": "audited_not_destructively_clipped" if boundary_audit else "not_audited",
            "vintage": boundary_audit["official_boundary_vintage"] if boundary_audit else None,
            "accidents_outside_london": boundary_audit["accidents_outside_london"] if boundary_audit else None,
            "district_code_disagreement": boundary_audit["inside_accident_district_code_disagreement"] if boundary_audit else None,
        },
        "road_matching_completed": False,
    }
