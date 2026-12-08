"""Refresh the three route-failure cases with the latest bounded-search evidence."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/processed"
OUT = DATA / "route_failure_followup_v1"


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    diagnosis_path = DATA / "geometry_direction_failure_diagnosis_v1/link_diagnosis.parquet"
    source_way_path = DATA / "direction_conflict_source_audit_v1/oneway_source_way_summary.csv"
    search_summary_path = DATA / "cp92072_expanded_search_v1/search_comparison.csv"
    expanded_routes_path = DATA / "cp92072_expanded_search_v1/expanded_candidates.parquet"
    source_audit_path = DATA / "direction_conflict_source_audit_v1/audit.json"
    search_audit_path = DATA / "cp92072_expanded_search_v1/audit.json"
    diagnosis = pd.read_parquet(diagnosis_path)
    way_summary = pd.read_csv(source_way_path)
    search = pd.read_csv(search_summary_path)
    expanded = pd.read_parquet(expanded_routes_path)
    rows = []

    for record in diagnosis.itertuples(index=False):
        year, cp = int(record.year), str(record.count_point_id)
        row = {
            "year": year, "count_point_id": cp, "road_name": record.road_name,
            "baseline_geometry_and_direction_status": record.classification,
            "baseline_candidate_promoted": False,
            "formal_endpoint_or_route_rule_changed": False,
        }
        if cp in {"37103", "38364"}:
            ways = way_summary.loc[(way_summary.year.eq(year)) & (way_summary.count_point_id.astype(str).eq(cp))]
            grouped = (ways.groupby("interval_direction_status").way_id.nunique().to_dict())
            route_counts = json.loads(record.direction_status_counts_json)
            if route_counts != {"neither_order": 12}:
                raise ValueError(f"Original 12-path direction result changed for {year}/{cp}")
            row.update({
                "expanded_search_caps_json": json.dumps({"12": {"geometric_pass": int(record.geometric_candidate_count),
                                                                    "direction_status_counts": route_counts}}, sort_keys=True),
                "original_oneway_way_counts_by_orientation_json": json.dumps(grouped, sort_keys=True),
                "latest_bounded_result": "all_12_candidates_direction_incompatible_search_not_exhausted",
                "latest_geometric_and_direction_static_candidate_count": 0,
                "decision_required_for_this_diagnostic": False,
            })
        elif cp == "92072":
            caps = search.loc[search.year.eq(year)].sort_values("path_limit")
            cap_details = {}
            for item in caps.itertuples(index=False):
                cap_details[str(item.path_limit)] = {
                    "candidate_count": int(item.candidate_count),
                    "geometric_pass_count": int(item.geometric_pass_count),
                    "geometric_direction_and_supported_static_no_conflict_count": int(
                        item.geometric_direction_and_supported_static_no_conflict_count
                    ),
                    "geometric_and_reverse_order_count": int(item.geometric_and_reverse_order_count),
                    "search_exhausted": bool(item.search_exhausted),
                }
            group = expanded.loc[expanded.year.eq(year) & expanded.path_limit.eq(500)
                                & expanded.geometric_and_direction_and_static_no_conflict]
            if len(group) != 7 or not group.explicit_coordinate_pair_within_30m.all():
                raise ValueError(f"A117 cap-500 candidate evidence changed for {year}")
            lengths = group.length_m.astype(float)
            row.update({
                "expanded_search_caps_json": json.dumps(cap_details, sort_keys=True),
                "original_oneway_way_counts_by_orientation_json": "{}",
                "latest_bounded_result": "seven_reverse_direction_candidates_pass_geometry_and_supported_static_checks_at_cap_500",
                "latest_geometric_and_direction_static_candidate_count": len(group),
                "candidate_length_min_m": float(lengths.min()),
                "candidate_length_max_m": float(lengths.max()),
                "coordinate_pair_within_30m_count": int(group.explicit_coordinate_pair_within_30m.sum()),
                "full_turn_legality_verified": False,
                "decision_required_for_formal_promotion_or_directional_aadf": True,
            })
        else:
            raise ValueError(f"Unexpected count point in failure diagnosis: {cp}")
        rows.append(row)

    frame = pd.DataFrame(rows).sort_values(["year", "count_point_id"]).reset_index(drop=True)
    if len(frame) != 6 or set(frame.count_point_id) != {"37103", "38364", "92072"}:
        raise ValueError("Follow-up review identity check failed")
    OUT.mkdir(parents=True, exist_ok=True)
    frame.to_csv(OUT / "team_route_failure_followup.csv", index=False, encoding="utf-8-sig")
    frame.to_parquet(OUT / "team_route_failure_followup.parquet", index=False)
    reread = pd.read_parquet(OUT / "team_route_failure_followup.parquet")
    if len(reread) != 6 or reread.baseline_candidate_promoted.any() or reread.formal_endpoint_or_route_rule_changed.any():
        raise ValueError("Follow-up review readback or non-promotion check failed")
    inputs = [diagnosis_path, source_way_path, search_summary_path, expanded_routes_path,
              source_audit_path, search_audit_path,
              DATA / "short_roundabout_experiment_v1/audit.json",
              ROOT / "configs/risk/major_road_routes.json"]
    audit = {
        "count_point_ids": ["37103", "38364", "92072"], "years": [2024, 2025],
        "rows": len(frame), "input_sha256": {str(path.relative_to(ROOT)): sha256(path) for path in inputs},
        "baseline_candidate_promotions": 0, "formal_route_or_endpoint_rule_changes": 0,
        "full_turn_legality_verified": False,
        "output_sha256": {name: sha256(OUT / name) for name in [
            "team_route_failure_followup.csv", "team_route_failure_followup.parquet"]},
    }
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(frame[["year", "count_point_id", "latest_bounded_result",
                 "latest_geometric_and_direction_static_candidate_count"]].to_string(index=False))
    print(f"ROUTE FAILURE FOLLOW-UP COMPLETED: {OUT}")


if __name__ == "__main__":
    main()
