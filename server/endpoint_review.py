"""Rebuild a fixed-sample evidence review from versioned candidate findings."""

from pathlib import Path

import pandas as pd

from server.boundary_quality import digest, read_json

STAGES = ["original_typed_endpoints", "expanded_candidate_search", "ring_traversal", "ring_contact_node", "adjusted_terminal_interval"]
POLICIES = {
    "original_typed_endpoints": "原12条上限候选；同节点/精确街名/行政边界等按原类型核查，未引入环岛整体解释",
    "expanded_candidate_search": "相同源边和30米端点，独立扩大至120条候选上限；搜索长度预算保持原值",
    "ring_traversal": "原候选；端点30米实际源区间含对应闭环way，采用待确认的环岛整体语义",
    "ring_contact_node": "原候选；实际到达同ID目标道路/环岛接入节点，仍采用待确认的环岛整体语义",
    "adjusted_terminal_interval": "另建实验候选；同源边延长不超过3米，重验几何/方向/支持静态限制，仍依赖环岛整体语义",
}
AUDITS = {
    "endpoint_descriptor_audit_v1": "endpoint_descriptor_audit",
    "endpoint_offset_diagnostics_v1": "endpoint_offset_diagnostics",
    "targeted_route_search_v1": "targeted_route_search",
    "ring_path_evidence_experiment_v1": "ring_path_evidence_experiment",
    "ring_contact_node_experiment_v1": "ring_contact_node_experiment",
    "endpoint_adjustment_experiment_v1": "endpoint_adjustment_experiment",
    "remaining_endpoint_gap_audit_v1": "remaining_endpoint_gap_audit",
    "junction_structure_experiment_v1": "junction_structure_experiment",
}


def ensure(condition):
    if not condition:
        raise ValueError("Endpoint review evidence is stale or inconsistent")


def validate_tables(tables):
    """Each stage is unique by route, and each passing pair belongs to one candidate."""
    for stage, table in tables.items():
        id_column = "experiment_route_id" if stage == "adjusted_terminal_interval" else "route_id"
        ensure(table[id_column].is_unique and table[id_column].notna().all())
        ensure(table.year.notna().all() and table.count_point_id.notna().all())
        for column in ["qualified", "pair"]:
            ensure(pd.api.types.is_bool_dtype(table[column]) and table[column].notna().all())
        if "baseline_candidate_promoted" in table:
            ensure(not table.baseline_candidate_promoted.any())
    traversal, contact = tables["ring_traversal"].set_index("route_id"), tables["ring_contact_node"].set_index("route_id")
    ensure(set(traversal.index) == set(contact.index))
    contact = contact.loc[traversal.index]
    ensure(traversal[["year", "count_point_id", "qualified"]].equals(contact[["year", "count_point_id", "qualified"]]))
    ensure((~traversal.pair | contact.pair).all())
    if "previous_structure_pair_evidence" in contact:
        ensure(contact.previous_structure_pair_evidence.equals(traversal.pair))
    adjustments = tables["adjusted_terminal_interval"]
    ensure(set(adjustments.original_route_id) <= set(contact.index))
    for row in adjustments.itertuples():
        original = contact.loc[row.original_route_id]
        ensure(row.year == original.year and row.count_point_id == original.count_point_id and original.qualified)
        ensure(not row.formal_candidate_modified and not row.full_turn_legality_verified)


def assemble_review(records, tables, config, context):
    ensure(config["support_stage_priority"] == STAGES and config["endpoint_distance_m"] == 30.)
    ensure(config["baseline_promotions"] == 0 and config["training_exposure_ready"] is False)
    years = config["years"]
    ensure(len(years) == len(set(years)) and set(records.year) == set(years))
    ensure(not records.duplicated(["year", "count_point_id"]).any())
    validate_tables(tables)
    record_keys = set(zip(records.year, records.count_point_id))
    for table in tables.values():
        ensure(set(zip(table.year, table.count_point_id)) <= record_keys)
    rows = []
    for record in records.sort_values(["year", "count_point_id"]).to_dict("records"):
        supports, passing = {}, {}
        for stage in STAGES:
            table = tables[stage]
            group = table.loc[table.year.eq(record["year"]) & table.count_point_id.eq(record["count_point_id"])]
            good = group.loc[group.qualified & group.pair]
            id_column = "experiment_route_id" if stage == "adjusted_terminal_interval" else "route_id"
            supports[stage] = sorted(good[id_column].tolist())
            passing[stage] = len(supports[stage])
        stage = next((name for name in STAGES if supports[name]), None)
        if stage:
            reason = "supported_only_under_recorded_experimental_conditions"
            next_action = ("保留来源证据，待端点语义及人工口径复核；不自动赋交通量" if stage != "adjusted_terminal_interval"
                           else "保留独立调整候选及单元来源增量，待端点移动与环岛整体语义复核")
        elif not record["has_qualified_candidate"]:
            reason, next_action = "geometry_or_direction_checks_incomplete", "先核查几何/方向失败，端点证据不能代替路径合格"
        elif record["count_point_id"] in {"36803", "46211", "56694"}:
            reason, next_action = "descriptor_source_position_disagreement", "核对原始端点描述与固定地图位置差异，保留年度来源，不推断改名或重编号"
        else:
            reason, next_action = "endpoint_definition_or_actual_reach_unresolved", "核对实际接入/边界截取与端点描述定义，不扩大距离自动通过"
        key = record["year"], record["count_point_id"]
        rows.append({"year": record["year"], "count_point_id": record["count_point_id"], "road_name": record["road_name"],
            "start_junction_text": record["start_junction_text"], "end_junction_text": record["end_junction_text"],
            "original_diagnostic_status": record["diagnostic_status"], "first_support_stage": stage,
            "has_candidate_evidence_in_review": stage is not None, "passing_candidate_counts_by_stage": passing,
            "witness_candidate_ids_by_stage": supports, "review_status": reason, "next_action": next_action,
            "contextual_findings": context.get(key, []), "manual_review_completed": False,
            "endpoint_definition_finalized": False, "baseline_candidate_promoted": False, "training_exposure_ready": False})
    summaries = []
    for year in sorted(years):
        selected = [row for row in rows if row["year"] == year]
        ensure(len(selected) == config["expected_review_links_per_year"])
        first = {stage: sum(row["first_support_stage"] == stage for row in selected) for stage in STAGES}
        remaining = len(selected) - sum(first.values())
        unresolved = {}
        for row in selected:
            if row["first_support_stage"] is None:
                unresolved[row["review_status"]] = unresolved.get(row["review_status"], 0) + 1
        summaries.append({"year": year, "review_link_records": len(selected), "first_support_stage_counts": first,
            "records_with_evidence_under_different_experimental_conditions": sum(first.values()),
            "unresolved_records": remaining, "unresolved_status_counts": unresolved})
    return {"area": "London", "stage": "fixed_sample_endpoint_evidence_review", "years": summaries, "links": rows,
        "stage_conditions": POLICIES, "counting_unit": "annual_count_point_link_record", "stage_counts_are_disjoint_by_first_support": True,
        "candidate_counts_must_not_be_summed_across_stages": True, "sample_is_accuracy_estimate": False,
        "baseline_promotions": 0, "formal_candidates_modified": 0, "training_exposure_ready": False,
        "official_endpoint_definition_finalized": False,
        "limitations": ["固定25条短环岛诊断样本，按年度原计数点ID分别列出，不构造跨年等价。",
                        "各阶段使用不同候选集合或端点语义；汇总表示具备条件性证据的记录数，不是统一规则下通过率或道路准确率。",
                        "每条支持均追溯到同一合格候选的双端结果，不拼接不同候选的两端。",
                        "所有结果仍是独立实验，完整通行、历史可得性、人工口径和训练暴露量未完成。"]}


def build_review(root: Path):
    """Validate direct audit sources and reconstruct the review; return a version manifest."""
    config_path = root / "configs/risk/endpoint_evidence_review.json"
    config = read_json(config_path)
    manifest = {"configs/risk/endpoint_evidence_review.json": digest(config_path)}

    def register(path, expected=None):
        value = digest(path)
        if expected is not None:
            ensure(value == expected)
        name = path.relative_to(root).as_posix()
        if name in manifest:
            ensure(manifest[name] == value)
        manifest[name] = value

    folder = root / "data/processed"
    baseline_path = folder / "major_road_routes_v1/audit.json"
    baseline_digest = digest(baseline_path)
    register(baseline_path)
    baseline = read_json(baseline_path)
    route_config = root / "configs/risk/major_road_routes.json"
    register(route_config)
    ensure(baseline["config"] == read_json(route_config))
    audits = {}
    for directory, config_name in AUDITS.items():
        path = folder / directory / "audit.json"
        register(path)
        audit = read_json(path)
        current_config = root / f"configs/risk/{config_name}.json"
        register(current_config)
        ensure(audit["config"] == read_json(current_config) and audit.get("baseline_promotions", 0) == 0)
        ensure(set(audit["config"]["years"]) == set(config["years"]))
        if "baseline_audit_sha256" in audit:
            ensure(audit["baseline_audit_sha256"] == baseline_digest)
        for name, expected in audit.get("output_sha256", {}).items():
            register(path.parent / name, expected)
        for name, expected in audit.get("input_sha256", {}).items():
            if isinstance(expected, str) and "/" in name.replace("\\", "/"):
                register(root / name.replace("\\", "/"), expected)
        audits[directory] = audit
    ensure(audits["endpoint_offset_diagnostics_v1"]["typed_endpoint_audit_sha256"] == digest(folder / "endpoint_descriptor_audit_v1/audit.json"))
    search_audit = audits["targeted_route_search_v1"]
    ensure(search_audit["endpoint_offset_audit_sha256"] == digest(folder / "endpoint_offset_diagnostics_v1/audit.json"))
    short_path = folder / "short_roundabout_experiment_v1/audit.json"
    register(short_path, search_audit["experiment_audit_sha256"])
    ensure(read_json(short_path)["baseline_audit_sha256"] == baseline_digest)

    def parquet(directory, name):
        path = folder / directory / name
        register(path)
        return pd.read_parquet(path)

    records, original = [], []
    for year in config["years"]:
        record = parquet("endpoint_offset_diagnostics_v1", f"link_offset_diagnosis_{year}.parquet")
        ensure(record.year.eq(year).all())
        records.append(record)
        table = parquet("endpoint_descriptor_audit_v1", f"experimental_route_descriptor_evidence_{year}.parquet")
        original.append(table.rename(columns={"geometry_and_static_checks_no_conflict": "qualified", "both_descriptor_evidence_found": "pair"}))
    search = parquet("targeted_route_search_v1", "targeted_route_findings.parquet")
    search = search.loc[search.path_limit.eq(search_audit["config"]["comparison_path_limits"][-1])]
    traversal = parquet("ring_path_evidence_experiment_v1", "unchanged_route_comparison.parquet")
    contact = parquet("ring_contact_node_experiment_v1", "unchanged_route_comparison.parquet")
    adjusted = parquet("endpoint_adjustment_experiment_v1", "adjusted_experimental_routes.parquet")
    tables = {"original_typed_endpoints": pd.concat(original, ignore_index=True),
        "expanded_candidate_search": search.rename(columns={"qualified_candidate": "qualified", "pair_evidence_at_30m": "pair"}),
        "ring_traversal": traversal.rename(columns={"qualified_candidate": "qualified", "experimental_pair_evidence": "pair"}),
        "ring_contact_node": contact.rename(columns={"qualified_candidate": "qualified", "contact_augmented_pair_evidence": "pair"}),
        "adjusted_terminal_interval": adjusted.rename(columns={"qualified_candidate": "qualified", "structure_experiment_pair_evidence": "pair"})}
    context = {}
    source_path = folder / "remaining_endpoint_gap_audit_v1/global_exact_source_distances.csv"
    register(source_path)
    global_distances = pd.read_csv(source_path, dtype={"count_point_id": str})
    for (year, cp, feature), group in global_distances.groupby(["year", "count_point_id", "feature"]):
        context.setdefault((int(year), cp), []).append({"kind": "nearest_exact_original_way_geometry", "feature": feature,
            "distance_m": float(group.official_to_original_way_m.min()), "is_endpoint_junction_proof": False})
    local_path = folder / "remaining_endpoint_gap_audit_v1/local_endpoint_context.csv"
    register(local_path)
    local = pd.read_csv(local_path, dtype={"count_point_id": str})
    for (year, cp, kind), group in local.groupby(["year", "count_point_id", "kind"]):
        context.setdefault((int(year), cp), []).append({"kind": kind, "official_distance_m": float(group.official_to_feature_m.min()),
            "minimum_actual_endpoint_distance_m": float(group.actual_to_feature_m.min()), "is_endpoint_junction_proof": False})
    review = assemble_review(pd.concat(records, ignore_index=True), tables, config, context)
    review["baseline_evidence_version"] = baseline_digest
    return review, manifest


def endpoint_review_quality(root):
    folder = root / "data/processed/endpoint_evidence_review_v1"
    audit = read_json(folder / "audit.json")
    ensure(audit["config"] == read_json(root / "configs/risk/endpoint_evidence_review.json"))
    ensure(audit["baseline_promotions"] == 0 and audit["formal_candidates_modified"] == 0)
    ensure(set(audit["output_sha256"]) == {"review.json", "team_review.csv"})
    for name, expected in audit["output_sha256"].items():
        ensure(digest(folder / name) == expected)
    review, current_manifest = build_review(root)
    ensure(current_manifest == audit["input_sha256"])
    ensure(review == read_json(folder / "review.json"))
    ensure(len(review["links"]) == audit["annual_link_records"])
    review["evidence_version"] = digest(folder / "audit.json")
    return review
