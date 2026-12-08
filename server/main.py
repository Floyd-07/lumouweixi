import hashlib
import json
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException

from server.boundary_quality import boundary_quality
from server.endpoint_review import endpoint_review_quality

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
SHORT_CONNECTOR_AUDIT_FILE = ROOT / "data/processed/short_roundabout_experiment_v1/audit.json"
TYPED_ENDPOINT_AUDIT_FILE = ROOT / "data/processed/endpoint_descriptor_audit_v1/audit.json"
ENDPOINT_OFFSET_AUDIT_FILE = ROOT / "data/processed/endpoint_offset_diagnostics_v1/audit.json"
TYPED_ENDPOINT_CONFIG_FILE = ROOT / "configs/risk/endpoint_descriptor_audit.json"
ENDPOINT_OFFSET_CONFIG_FILE = ROOT / "configs/risk/endpoint_offset_diagnostics.json"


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


@app.get("/data/road-links/experiments")
def road_link_experiments():
    """Keep endpoint experiments visibly separate from baseline route quality."""
    try:
        typed_bytes = TYPED_ENDPOINT_AUDIT_FILE.read_bytes()
        typed = json.loads(typed_bytes)
        offsets = json.loads(ENDPOINT_OFFSET_AUDIT_FILE.read_text(encoding="utf-8"))
        short = json.loads(SHORT_CONNECTOR_AUDIT_FILE.read_text(encoding="utf-8"))
        typed_config = json.loads(TYPED_ENDPOINT_CONFIG_FILE.read_text(encoding="utf-8"))
        offset_config = json.loads(ENDPOINT_OFFSET_CONFIG_FILE.read_text(encoding="utf-8"))
        if typed["config"] != typed_config or offsets["config"] != offset_config:
            raise ValueError("Experiment configurations changed")
        if offsets["typed_endpoint_audit_sha256"] != hashlib.sha256(typed_bytes).hexdigest():
            raise ValueError("Offset diagnostics are stale")
        if short["baseline_audit_sha256"] != hashlib.sha256(ROUTE_AUDIT_FILE.read_bytes()).hexdigest():
            raise ValueError("Baseline changed since the experiment")
        rows, typed_rows, offset_rows = [], {r["year"]: r for r in typed["years"]}, {r["year"]: r for r in offsets["years"]}
        if (len(typed_rows) != len(typed["years"]) or len(offset_rows) != len(offsets["years"])
                or set(typed_rows) != set(offset_rows) or set(typed_rows) != set(typed_config["years"])
                or set(typed_rows) != set(offset_config["years"])):
            raise ValueError("Experiment years disagree")
        for year in sorted(typed_rows):
            source, diagnostic = typed_rows[year], offset_rows[year]
            if diagnostic["links_with_pair_evidence_by_diagnostic_distance"]["30"] != source["links_with_qualified_candidate_and_both_typed_descriptor_evidence"]:
                raise ValueError("Baseline endpoint counts disagree")
            rows.append({"year": year, "review_links": diagnostic["review_links"],
                         "focused_original_descriptor_type_counts": source["focused_descriptor_classes"],
                         "qualified_links_with_baseline_endpoint_evidence": source["links_with_qualified_candidate_and_both_typed_descriptor_evidence"],
                         "diagnostic_pair_evidence_counts_by_distance_m": diagnostic["links_with_pair_evidence_by_diagnostic_distance"],
                         "diagnostic_status_counts": diagnostic["link_status_counts"]})
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise HTTPException(status_code=503, detail="道路端点实验结果尚不可用或版本不一致，请重新核查") from error
    return {"area": "London", "stage": "experimental_endpoint_evidence", "years": rows,
            "baseline_endpoint_distance_m": 30, "baseline_promotions": 0,
            "full_turn_legality_verified": False, "historical_validity_verified": False,
            "training_exposure_ready": False, "manual_review_completed": False,
            "limitations": ["50/100/250米只作诊断，正式阈值仍30米。",
                            "扩大搜索发现端点来源证据，不等于正确匹配或已验证暴露量。",
                            "街名只按原始标签精确核对，未证实历史改名，实验尚未采纳。"]}


@app.get("/data/road-links/experiments/boundaries")
def boundary_endpoint_diagnostics():
    """Versioned endpoint checks and unadopted same-edge continuation hypotheses."""
    try:
        return boundary_quality(ROOT)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
        raise HTTPException(status_code=503, detail="边界端点诊断尚不可用或证据版本不一致，请重新核查") from error


@app.get("/data/road-links/experiments/review")
def endpoint_evidence_review():
    """Fixed diagnostic sample, with separate stage conditions and candidate witnesses."""
    try:
        return endpoint_review_quality(ROOT)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
        raise HTTPException(status_code=503, detail="端点复核清单尚不可用或证据版本已变化，请重新生成汇总") from error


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
