import hashlib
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
ROUTE_AUDIT_FILE = ROOT / "data/processed/major_road_routes_v1/audit.json"
ROUTE_DIAGNOSTICS_FILE = ROOT / "data/processed/major_road_diagnostics_v1/audit.json"
ROUTE_CONFIG_FILE = ROOT / "configs/risk/major_road_routes.json"
ROUTE_DIAGNOSTICS_CONFIG_FILE = ROOT / "configs/risk/route_diagnostics.json"


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/data/road-links/quality")
def road_link_quality():
    """Expose actual audit counts; reject stale diagnostics without implying exposure is ready."""
    try:
        route_bytes = ROUTE_AUDIT_FILE.read_bytes()
        routes = json.loads(route_bytes)
        diagnostics = json.loads(ROUTE_DIAGNOSTICS_FILE.read_text(encoding="utf-8"))
        route_config = json.loads(ROUTE_CONFIG_FILE.read_text(encoding="utf-8"))
        diagnostic_config = json.loads(ROUTE_DIAGNOSTICS_CONFIG_FILE.read_text(encoding="utf-8"))
        if routes["config"] != route_config or diagnostics["config"] != diagnostic_config:
            raise ValueError("配置已改变，请重新运行路径重建与诊断")
        if diagnostics["input_sha256"]["route_audit"] != hashlib.sha256(route_bytes).hexdigest():
            raise ValueError("诊断与当前路径审计版本不一致，请重新运行诊断")
        years = {row["year"]: row for row in routes["years"]}
        diagnosed_years = {row["year"]: row for row in diagnostics["years"]}
        if (len(years) != len(routes["years"]) or len(diagnosed_years) != len(diagnostics["years"])
                or set(years) != set(diagnosed_years) or set(years) != set(route_config["years"])
                or set(years) != set(diagnostic_config["years"])):
            raise ValueError("路径与诊断年份不一致")
        result = []
        for year in sorted(years):
            route, diagnostic = years[year], diagnosed_years[year]
            if route["links_with_passing_candidates"] != diagnostic["passing_links"]:
                raise ValueError("路径与诊断的链路数量不一致")
            result.append({"year": year, "annual_count_points": route["annual_count_points"],
                           "route_status_counts": route["status_counts"],
                           "links_with_geometric_candidates": route["links_with_passing_candidates"],
                           "links_with_multiple_geometric_candidates": route["links_with_multiple_passing_candidates"],
                           "links_with_direction_compatible_candidate": diagnostic["links_with_direction_compatible_candidate"],
                           "links_with_unexhausted_search": route["links_with_truncated_or_unexhausted_search"],
                           "passing_candidate_direction_counts": diagnostic["passing_direction_status"],
                           "missing_reference_diagnosis_counts": diagnostic["connector_diagnosis_counts"],
                           "endpoint_50m_sensitivity_links": diagnostic["endpoint_50m_sensitivity_links"]})
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise HTTPException(status_code=503, detail="道路链路质量结果尚不可用或需要重建") from error
    return {"area": "London", "stage": "route_candidates_and_diagnostics", "years": result,
            "exposure_assignment_finalized": False, "historical_availability_validated": False,
            "turn_restrictions_validated": False, "training_exposure_ready": False,
            "limitations": ["行车方向仅为OSM源边证据，未核验转弯限制与分方向交通量对应。",
                            "50米端点与缺编号道路搜索仅为诊断，没有改变正式30米阈值或补齐道路。",
                            "候选搜索未保证穷尽；几何合格或共同区间不等于已验证暴露量。"]}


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
