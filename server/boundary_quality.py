"""Read versioned boundary diagnostics without promoting hypothetical route edits."""

import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path

import pandas as pd


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    info = path.stat()
    return version_digest(path, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@lru_cache(maxsize=256)
def version_digest(path, _size, _mtime_ns, _ctime_ns):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def registered_digest(audit, relative_path):
    entries = {name.replace("\\", "/"): value for name, value in audit["input_sha256"].items()}
    return entries[relative_path]


def require(condition):
    if not condition:
        raise ValueError("Boundary evidence needs regeneration")


def finite_nonnegative(value):
    return not isinstance(value, bool) and math.isfinite(float(value)) and float(value) >= 0


def boundary_quality(root: Path):
    folder = root / "data/processed/boundary_endpoint_gap_audit_v1"
    audit = read_json(folder / "audit.json")
    config = read_json(root / "configs/risk/boundary_endpoint_gap_audit.json")
    require(audit["config"] == config)
    require(config["official_endpoint_distance_m"] == 30 and config["candidate_endpoint_window_m"] == 30)
    require(config["proximity_comparison_m"] == [1., 5., 10., 30.] and config["baseline_promotions"] == 0)
    years = config["years"]
    require(len(years) == len(set(years)) and bool(years))
    require(audit["baseline_unchanged"] is True and audit["actual_candidates_modified"] == 0 and audit["baseline_promotions"] == 0)
    baseline = "data/processed/major_road_routes_v1/audit.json"
    require(digest(root / baseline) == audit["baseline_audit_sha256"] == registered_digest(audit, baseline))
    typed_path = "data/processed/endpoint_descriptor_audit_v1/audit.json"
    structure_path = "data/processed/junction_structure_experiment_v1/audit.json"
    for path in [typed_path, structure_path]:
        require(digest(root / path) == registered_digest(audit, path))
    typed, structure = read_json(root / typed_path), read_json(root / structure_path)
    require(typed["config"] == read_json(root / "configs/risk/endpoint_descriptor_audit.json"))
    require(structure["config"] == read_json(root / "configs/risk/junction_structure_experiment.json"))
    require(set(typed["config"]["years"]) == set(structure["config"]["years"]) == set(years))
    require(structure["baseline_audit_sha256"] == audit["baseline_audit_sha256"])
    # Check registered source files too; changed size/timestamps invalidate cached hashes.
    for path, expected in audit["input_sha256"].items():
        require(digest(root / path.replace("\\", "/")) == expected)
    expected_outputs = {"boundary_endpoint_checks.parquet", "endpoint_proximity_comparison.csv",
                        "same_source_edge_continuation.csv", "same_source_edge_continuation.json", "focus_geometry_comparison_2025.parquet"}
    require(set(audit["output_sha256"]) == expected_outputs)
    for name in expected_outputs:
        require(digest(folder / name) == audit["output_sha256"][name])
    checks = pd.read_parquet(folder / "boundary_endpoint_checks.parquet")
    comparison = pd.read_csv(folder / "endpoint_proximity_comparison.csv")
    hypotheses = read_json(folder / "same_source_edge_continuation.json")
    require(hypotheses == audit["continuation_hypotheses"])
    require(len(checks) == audit["endpoint_checks"] and set(checks.year) == set(years))
    require(not checks.duplicated(["year", "route_id", "source_endpoint", "expected_label"]).any())
    boolean_columns = ["qualified_candidate", "strict_actual_crossing_evidence", "baseline_candidate_promoted"] + [f"endpoint_proximity_at_{int(t)}m" for t in config["proximity_comparison_m"]]
    for column in boolean_columns:
        require(checks[column].notna().all() and pd.api.types.is_bool_dtype(checks[column]))
    require(not checks.baseline_candidate_promoted.any())
    for column in ["official_to_boundary_m", "actual_endpoint_to_boundary_m", "actual_window_to_boundary_m"]:
        require(checks[column].map(finite_nonnegative).all())
    require(set(checks.source_endpoint) <= {"source_first", "source_last"})
    require(set(checks.expected_label) <= {"named_start", "named_end"})
    require(set(comparison.year) == set(years) and not comparison.duplicated(["year", "threshold_m"]).any())
    require(len(comparison) == len(years) * len(config["proximity_comparison_m"]))
    require(len(audit["sensitivity"]) == len(comparison))
    summaries = {(r["year"], r["threshold_m"]): r for r in audit["sensitivity"]}
    require(len(summaries) == len(comparison))
    result = []
    for year in sorted(years):
        group = checks.loc[checks.year.eq(year)]
        qualified = group.loc[group.qualified_candidate]
        strict = int(qualified.strict_actual_crossing_evidence.sum())
        counts = {}
        require((~group.strict_actual_crossing_evidence | (group.official_to_boundary_m.le(30) & group.actual_window_to_boundary_m.le(.000001))).all())
        for threshold in config["proximity_comparison_m"]:
            flags = group.official_to_boundary_m.le(30) & group.actual_endpoint_to_boundary_m.le(threshold)
            require(flags.equals(group[f"endpoint_proximity_at_{int(threshold)}m"]))
            count = int((qualified.official_to_boundary_m.le(30) & qualified.actual_endpoint_to_boundary_m.le(threshold)).sum())
            csv_row = comparison.loc[comparison.year.eq(year) & comparison.threshold_m.eq(threshold)]
            require(len(csv_row) == 1)
            summary = summaries[(year, threshold)]
            for key, value in {"boundary_descriptor_checks": len(group), "qualified_endpoint_checks": len(qualified),
                               "qualified_proximity_checks": count, "qualified_strict_crossing_checks": strict}.items():
                require(csv_row.iloc[0][key] == value == summary[key])
            counts[str(int(threshold))] = count
        result.append({"year": year, "boundary_endpoint_checks": len(group), "qualified_endpoint_checks": len(qualified),
                       "qualified_actual_crossing_checks": strict, "qualified_endpoint_proximity_checks_by_distance_m": counts})
    require(len(hypotheses) == len(years) and {r["year"] for r in hypotheses} == set(years))
    public_hypotheses = []
    for row in hypotheses:
        require(row["count_point_id"] == config["focus_count_point_id"])
        require(row["same_source_edge"] is True and row["new_road_edges_needed"] == 0)
        require(row["actual_candidate_modified"] is False and row["baseline_candidate_promoted"] is False)
        require(row["hypothetical_pair_is_not_validated"] is True and row["full_turn_legality_verified"] is False)
        for key in ["original_from_m", "original_to_m", "measure_m", "source_edge_length_m", "along_edge_gap_m", "euclidean_gap_m",
                    "official_endpoint_to_crossing_m", "original_length_m", "hypothetical_length_to_boundary_m"]:
            require(finite_nonnegative(row[key]))
        require(0 < row["along_edge_gap_m"] and row["measure_m"] <= row["source_edge_length_m"])
        require(abs(abs(row["measure_m"] - row["original_to_m"]) - row["along_edge_gap_m"]) < .001)
        require(abs(row["hypothetical_length_to_boundary_m"] - row["original_length_m"] - row["along_edge_gap_m"]) < .001)
        require(row["before_district_ids"] != row["after_district_ids"])
        fields = ["year", "count_point_id", "route_id", "physical_edge_id", "euclidean_gap_m", "along_edge_gap_m",
                  "official_endpoint_to_crossing_m", "original_length_m", "hypothetical_length_to_boundary_m", "new_road_edges_needed",
                  "source_order_direction_supported", "extension_crosses_raw_node", "actual_candidate_modified", "hypothetical_pair_is_not_validated"]
        public_hypotheses.append({key: row[key] for key in fields})
    return {"area": "London", "stage": "experimental_boundary_endpoint_diagnostics", "years": result,
            "counting_unit": "candidate_endpoint_descriptor_check", "whole_link_counts_computed": False,
            "official_endpoint_distance_m": 30, "candidate_endpoint_window_m": 30,
            "continuation_hypotheses": public_hypotheses, "baseline_promotions": 0, "actual_candidates_modified": 0,
            "full_turn_legality_verified": False, "historical_boundary_validity_verified": False, "training_exposure_ready": False,
            "evidence_version": digest(folder / "audit.json"),
            "limitations": ["统计单位为候选路径的端点/描述检查，同一路段可能出现多项检查，不能作为道路条数或准确率。",
                            "实际跨界与端点接近分别报告，端点接近没有替代正式跨界条件。",
                            "同源边延续仅为假设，未移动候选端点、采纳道路链路或赋交通量。",
                            "边界来自2024年12月ONS，未验证其他年份的历史有效性。"]}
