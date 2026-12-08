"""独立调整两条小缺口候选并重验全路径，正式候选/交通量不变。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from itertools import pairwise
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import MultiLineString, Point
from shapely.ops import substring

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/endpoint_adjustment_experiment_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def adjust_terminal(parts, hypothesis, max_adjustment):
    result = parts.copy().sort_values("sequence").reset_index(drop=True)
    index, column = (0, "from_m") if hypothesis["source_endpoint"] == "source_first" else (len(result) - 1, "to_m")
    row = result.iloc[index]
    origin, target = float(row[column]), float(hypothesis["hypothetical_terminal_measure_m"])
    if row.physical_edge_id != hypothesis["physical_edge_id"] or abs(origin - hypothesis["original_terminal_measure_m"]) > .000001:
        raise ValueError("Adjustment does not refer to the actual terminal source interval")
    sign = 1 if row.to_m > row.from_m else -1
    outward = sign * (-1 if column == "from_m" else 1)
    gap = (target - origin) * outward
    if not .000001 < gap <= max_adjustment or target < 0 or target > hypothesis["source_edge_length_m"] + .000001:
        raise ValueError("Adjustment must extend the same terminal edge within the configured scope")
    result.loc[index, column] = target
    if not result.physical_edge_id.equals(parts.sort_values("sequence").reset_index(drop=True).physical_edge_id):
        raise ValueError("Adjustment introduced or removed a source edge")
    return result, {"physical_edge_id": row.physical_edge_id, "from_m": origin, "to_m": target, "length_m": gap}


def single_edge_unit_intervals(geometry, unit_rows, allocations, tolerance=.001):
    """Recover only verified one-physical-edge segment paths; do not infer from intersections."""
    if len(set(allocations.source_path_id)) != 1 or allocations.absorbed_into_intersection.any():
        raise ValueError("This local allocator supports only nonabsorbed single-edge paths")
    result = []
    for allocation in allocations.itertuples():
        unit = unit_rows.loc[allocation.unit_id]
        if unit.unit_type != "segment" or unit.geometry.geom_type != "LineString":
            raise ValueError("Unit has no unique linear source position")
        a, b = geometry.project(Point(unit.geometry.coords[0])), geometry.project(Point(unit.geometry.coords[-1]))
        lo, hi = sorted([a, b])
        if abs(hi - lo - allocation.allocated_length_m) > tolerance or abs(hi - lo - unit.length_m) > tolerance:
            raise ValueError("Recovered source measures disagree with registered unit lengths")
        if substring(geometry, lo, hi).hausdorff_distance(unit.geometry) > tolerance:
            raise ValueError("Recovered source interval differs from unit geometry")
        result.append({"unit_id": allocation.unit_id, "source_from_m": lo, "source_to_m": hi,
                       "registered_edge_allocation_m": float(allocation.allocated_length_m)})
    result.sort(key=lambda r: r["source_from_m"])
    if not result or abs(result[0]["source_from_m"]) > tolerance or abs(result[-1]["source_to_m"] - geometry.length) > tolerance:
        raise ValueError("Unit source intervals do not cover the complete physical edge")
    if any(abs(a["source_to_m"] - b["source_from_m"]) > tolerance for a, b in pairwise(result)):
        raise ValueError("Unit source intervals overlap or have gaps")
    return result


def interval_overlap(a, b, lo, hi):
    return max(0., min(max(a, b), hi) - max(min(a, b), lo))


def boundary_evidence(official_distance, window, boundary, numerical_tolerance):
    exact = window.intersects(boundary)
    gap = window.distance(boundary)
    return {"official_to_boundary_m": official_distance, "window_to_boundary_m": gap, "exact_intersects": bool(exact),
            "numerical_contact_only": bool(not exact and gap <= numerical_tolerance),
            "evidence": bool(official_distance <= 30. and (exact or gap <= numerical_tolerance))}


def main():
    config = json.loads((ROOT / "configs/risk/endpoint_adjustment_experiment.json").read_text(encoding="utf-8"))
    if config["endpoint_distance_m"] != 30. or not config["change_only_existing_terminal_source_interval"] or config["baseline_promotions"] != 0:
        raise ValueError("Review endpoint-adjustment experiment conditions")
    router, builder = load_script("24_reconstruct_major_road_routes"), load_script("09_build_road_units")
    turns, via = load_script("31_audit_experimental_turn_restrictions"), load_script("33_audit_via_way_and_endpoint_witnesses")
    semantic, offsets = load_script("35_audit_endpoint_descriptor_semantics"), load_script("37_diagnose_endpoint_offsets")
    structure = load_script("42_experiment_junction_structure_evidence")
    contacts = load_script("50_experiment_actual_ring_contact_nodes")
    pair = load_script("48_experiment_ring_path_endpoint_evidence").pair_flags
    route_config_path = ROOT / "configs/risk/major_road_routes.json"
    route_config = json.loads(route_config_path.read_text(encoding="utf-8"))
    source_folder = ROOT / "data/processed/remaining_endpoint_gap_audit_v1"
    prior_path = source_folder / "audit.json"
    prior = json.loads(prior_path.read_text(encoding="utf-8"))
    for name, digest in prior["output_sha256"].items():
        if router.file_sha256(source_folder / name) != digest:
            raise ValueError("Adjustment hypotheses changed")
    for path, digest in prior["input_sha256"].items():
        if router.file_sha256(ROOT / path.replace("\\", "/")) != digest:
            raise ValueError("Hypothesis inputs changed")
    baseline_path = ROOT / "data/processed/major_road_routes_v1/audit.json"
    baseline_sha = router.file_sha256(baseline_path)
    if baseline_sha != prior["baseline_audit_sha256"]:
        raise ValueError("Baseline changed")
    raw_path = ROOT / "data/processed/experimental_turn_audit_v1/original_experimental_way_restrictions.json"
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    supplement_path = ROOT / "data/processed/via_way_endpoint_audit_v1/via_way_member_evidence.json"
    supplement = json.loads(supplement_path.read_text(encoding="utf-8"))
    via_audit_path = ROOT / "data/processed/via_way_endpoint_audit_v1/audit.json"
    via_audit = json.loads(via_audit_path.read_text(encoding="utf-8"))
    if router.file_sha256(raw_path) != via_audit["previous_raw_evidence_sha256"]:
        raise ValueError("Original way/restriction evidence version changed")
    short_audit_path = ROOT / "data/processed/short_roundabout_experiment_v1/audit.json"
    if route_config != json.loads(short_audit_path.read_text(encoding="utf-8"))["baseline_route_config"]:
        raise ValueError("Original geometry policy changed")
    if raw["pbf_sha256"] != prior["pbf_sha256"] or supplement["pbf_sha256"] != prior["pbf_sha256"]:
        raise ValueError("Raw static-turn sources refer to different snapshots")
    ways = {w["way_id"]: w for w in raw["ways"] + supplement["additional_ways"]}
    relations = raw["restrictions"]
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    xy = {r["node_id"]: projection.transform(r["longitude"], r["latitude"]) for r in raw["node_locations_wgs84"]}
    edge_path = ROOT / "data/processed/osm_20250101/road_edges.parquet"
    directed = builder.directed_road_sources(gpd.read_parquet(edge_path))
    physical = directed.drop_duplicates("physical_edge_id").set_index("physical_edge_id")
    direction_module = load_script("26_diagnose_major_road_routes")
    directions = direction_module.direction_evidence(directed, physical.reset_index())
    original_route_path = ROOT / "data/processed/ring_contact_node_experiment_v1/unchanged_route_comparison.parquet"
    original_routes = gpd.read_parquet(original_route_path).set_index("route_id")
    hypotheses = json.loads((source_folder / "same_edge_continuation_hypotheses.json").read_text(encoding="utf-8"))
    if {(r["year"], r["count_point_id"]) for r in hypotheses} != {(y, cp) for y in config["years"] for cp in config["count_point_ids"]}:
        raise ValueError("Unexpected adjustment hypothesis scope")
    triage_folder = ROOT / "data/processed/missing_descriptor_triage_v1"
    triage_raw_path = triage_folder / "raw_local_sources.json"
    triage = json.loads(triage_raw_path.read_text(encoding="utf-8"))
    rings = {r["component_id"]: r for r in triage["rings"]}
    ring_layers_path = triage_folder / "nearby_explicit_rings.parquet"
    ring_layers = gpd.read_parquet(ring_layers_path).set_index("component_id")
    node_xy = {r["node_id"]: (r["x"], r["y"]) for r in triage["nodes"]}
    witnesses = {(r["year"], r["count_point_id"], r["source_endpoint"], r["expected_label"]): r["witnesses"] for r in triage["endpoint_witnesses"]}
    clues = {}
    for clue in triage["ring_reference_clues"]:
        clues.setdefault((clue["year"], clue["count_point_id"], clue["source_endpoint"], clue["expected_label"]), []).append(clue)
    descriptor_path = triage_folder / "endpoint_descriptor_triage.parquet"
    descriptors = {(r.year, r.count_point_id, r.source_endpoint, r.expected_label): r for r in pd.read_parquet(descriptor_path).itertuples()}
    boundary_path = ROOT / "data/processed/london_lad_dec2024_bfe.parquet"
    boundary = shapely.union_all(gpd.read_parquet(boundary_path).geometry.boundary.array)
    lineage_path = ROOT / "data/processed/road_units_v1/source_edge_allocation.parquet"
    unit_path = ROOT / "data/processed/road_units_v1/road_units.parquet"
    lineage, units = pd.read_parquet(lineage_path), gpd.read_parquet(unit_path).set_index("unit_id")
    unit_audit_path = ROOT / "data/processed/road_units_v1/audit.json"
    unit_config_path = ROOT / "configs/risk/road_units.json"
    if json.loads(unit_audit_path.read_text(encoding="utf-8"))["config"] != json.loads(unit_config_path.read_text(encoding="utf-8")):
        raise ValueError("Road-unit source allocation policy changed")
    input_paths = [prior_path, source_folder / "same_edge_continuation_hypotheses.json", raw_path, supplement_path, edge_path, original_route_path,
                   triage_raw_path, ring_layers_path, descriptor_path, boundary_path, lineage_path, unit_path, baseline_path, route_config_path,
                   via_audit_path, short_audit_path, unit_audit_path, unit_config_path]
    intervals_by_year, endpoints_by_year, points_by_year = {}, {}, {}
    for year in config["years"]:
        paths = [ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet",
                 ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet", ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet"]
        intervals_by_year[year] = pd.read_parquet(paths[0])
        endpoints_by_year[year] = gpd.read_parquet(paths[1])
        points_by_year[year] = gpd.read_parquet(paths[2]).set_index("count_point_id")
        input_paths.extend(paths)
    selected_ids = set()
    for hypothesis in hypotheses:
        frame = intervals_by_year[hypothesis["year"]]
        selected_ids.update(frame.loc[frame.route_id.eq(hypothesis["route_id"])].physical_edge_id)
    traces = {r.physical_edge_id: turns.physical_trace(r, [int(v) for v in builder.tag_values(r.osmid)], ways, xy, .1)
              for r in physical.loc[list(selected_ids)].reset_index().itertuples(index=False)}
    if not all(r["resolved"] for r in traces.values()):
        raise ValueError("Full adjusted-candidate raw traces unresolved")
    raw_traces = {key: r["segments"] for key, r in traces.items()}
    routes_out, interval_rows, endpoint_rows, details, allocation_rows = [], [], [], [], []
    for hypothesis in hypotheses:
        year, cp = hypothesis["year"], hypothesis["count_point_id"]
        original = original_routes.loc[hypothesis["route_id"]]
        frame = intervals_by_year[year]
        original_parts = frame.loc[frame.route_id.eq(hypothesis["route_id"])].sort_values("sequence")
        adjusted, extension = adjust_terminal(original_parts, hypothesis, config["maximum_adjustment_m"])
        pieces = [substring(physical.loc[r.physical_edge_id, "geometry"], r.from_m, r.to_m) for r in adjusted.itertuples()]
        if any(a.coords[-1] != b.coords[0] and Point(a.coords[-1]).distance(Point(b.coords[0])) > .1 for a, b in pairwise(pieces)):
            raise ValueError("Adjusted geometry is not continuous")
        geometry = MultiLineString(pieces)
        length = sum(abs(r.to_m - r.from_m) for r in adjusted.itertuples())
        if abs(geometry.length - length) > .001 or abs(length - original.length_m - extension["length_m"]) > .001:
            raise ValueError("Adjusted length does not conserve source intervals")
        signature = json.dumps([[r.physical_edge_id, round(r.from_m, 6), round(r.to_m, 6)] for r in adjusted.itertuples()], separators=(",", ":"))
        experiment_id = "adjusted_" + hashlib.sha256((hypothesis["route_id"] + signature).encode()).hexdigest()[:24]
        old_segments, old_reasons = turns.trace_intervals(original_parts, traces, .00001)
        segments, reasons = turns.trace_intervals(adjusted, traces, .00001)
        forward = via.check_order(segments, relations, ways, reasons, turns.evaluate_relation)
        reverse_segments = [{"a": s["b"], "b": s["a"], "way_id": s["way_id"]} for s in reversed(segments)]
        reverse = via.check_order(reverse_segments, relations, ways, reasons, turns.evaluate_relation)
        direction = direction_module.inspect_route_direction(adjusted, directions)
        statuses = []
        if direction["all_edges_support_source_order"] and not direction["self_loop_direction_unknown"]:
            statuses.append(forward["status"])
        if direction["all_edges_support_reverse_order"] and not direction["self_loop_direction_unknown"]:
            statuses.append(reverse["status"])
        static_ok = not reasons and "no_conflict_in_supported_static_checks" in statuses
        point = points_by_year[year].loc[cp]
        endpoint_frame = endpoints_by_year[year]
        endpoints = endpoint_frame.loc[endpoint_frame.count_point_id.eq(cp)].set_index("source_endpoint")
        snaps = {"source_first": endpoints.loc["source_first"].geometry.distance(Point(pieces[0].coords[0])),
                 "source_last": endpoints.loc["source_last"].geometry.distance(Point(pieces[-1].coords[-1]))}
        geometric = (max(snaps.values()) <= 30. and geometry.distance(point.geometry) <= route_config["count_point_accept_distance_m"]
                     and abs(length - original.reported_length_m) <= max(route_config["length_review_absolute_tolerance_m"], original.reported_length_m * route_config["length_review_relative_tolerance"]))
        reached, total = via.reached_node_measures(adjusted, raw_traces, .00001)
        if abs(total - length) > .001:
            raise ValueError("Raw-node route measure differs from adjusted geometry")
        strict, structural = {}, {}
        for side in ["source_first", "source_last"]:
            official = endpoints.loc[side].geometry
            window = semantic.path_endpoint_window(geometry, side, 30.)
            for label in ["named_start", "named_end"]:
                key = year, cp, side, label
                descriptor = descriptors[key]
                found_nodes = offsets.node_evidence_within(witnesses[key], reached, length, side, 30.)
                numeric_boundary = None
                if descriptor.descriptor_kind == "local_authority_boundary":
                    numeric_boundary = boundary_evidence(official.distance(boundary), window, boundary, config["numerical_geometry_tolerance_m"])
                    exact = numeric_boundary["evidence"]
                else:
                    exact = bool(found_nodes)
                ring_support, contacts_found = [], []
                for clue in clues.get(key, []):
                    ring = rings[clue["component_id"]]
                    distance = official.distance(ring_layers.loc[clue["component_id"], "geometry"])
                    overlap = structure.source_window_overlap(adjusted, raw_traces, set(ring["way_ids"]), side, 30.)
                    contact_ids = {n for ref in clue["target_references"] for n in ring["road_contacts"].get(ref, [])}
                    found = contacts.contact_witnesses(contact_ids, node_xy, official, reached, length, side)
                    if ring["closed_raw_cycle"] and distance <= 30. and (overlap > .00001 or found):
                        ring_support.append(clue["component_id"])
                        contacts_found.extend(found)
                strict[(side, label)], structural[(side, label)] = bool(exact), bool(exact or ring_support)
                endpoint_rows.append({"experiment_route_id": experiment_id, "original_route_id": hypothesis["route_id"], "year": year,
                    "count_point_id": cp, "source_endpoint": side, "expected_label": label, "descriptor_kind": descriptor.descriptor_kind,
                    "original_text": descriptor.original_text, "strict_evidence": bool(exact), "structure_experiment_evidence": bool(exact or ring_support),
                    "raw_node_witnesses_json": json.dumps(found_nodes), "ring_component_ids_json": json.dumps(ring_support),
                    "raw_contact_witnesses_json": json.dumps(contacts_found), "boundary_check_json": json.dumps(numeric_boundary),
                    "endpoint_definition_finalized": False})
        changed_edge = extension["physical_edge_id"]
        allocations = lineage.loc[lineage.physical_edge_id.eq(changed_edge)]
        if set(lineage.loc[lineage.source_path_id.isin(allocations.source_path_id)].physical_edge_id) != {changed_edge}:
            raise ValueError("Cannot recover exact unit intervals for a multi-source path in this local experiment")
        source_units = single_edge_unit_intervals(physical.loc[changed_edge, "geometry"], units, allocations)
        old_part = original_parts.loc[original_parts.physical_edge_id.eq(changed_edge)]
        new_part = adjusted.loc[adjusted.physical_edge_id.eq(changed_edge)]
        if len(old_part) != 1 or len(new_part) != 1:
            raise ValueError("Repeated changed source edge needs distinct interval accounting")
        allocation_total = 0.
        for unit in source_units:
            lo, hi = unit["source_from_m"], unit["source_to_m"]
            old_length = interval_overlap(old_part.iloc[0].from_m, old_part.iloc[0].to_m, lo, hi)
            new_length = interval_overlap(new_part.iloc[0].from_m, new_part.iloc[0].to_m, lo, hi)
            delta = new_length - old_length
            allocation_total += delta
            allocation_rows.append({"experiment_route_id": experiment_id, "year": year, "count_point_id": cp,
                "physical_edge_id": changed_edge, **unit, "original_candidate_source_length_m": old_length,
                "adjusted_candidate_source_length_m": new_length, "additional_source_length_m": delta, "traffic_volume_assigned": False})
        if abs(allocation_total - extension["length_m"]) > .001:
            raise ValueError("Additional unit source lengths do not conserve adjustment length")
        details.append({"experiment_route_id": experiment_id, "original_route_id": hypothesis["route_id"], "hypothesis": hypothesis,
            "original_raw_segments": old_segments, "adjusted_raw_segments": segments, "original_raw_trace_reasons": old_reasons,
            "adjusted_raw_trace_reasons": reasons, "forward": forward, "reverse": reverse,
            "raw_turn_sequence_unchanged": old_segments == segments, "extension": extension})
        routes_out.append({"experiment_route_id": experiment_id, "original_route_id": hypothesis["route_id"], "year": year,
            "count_point_id": cp, "geometry": geometry, "source_intervals_signature": signature, "original_length_m": original.length_m,
            "adjusted_length_m": length, "added_length_m": extension["length_m"], "reported_length_m": original.reported_length_m,
            "first_endpoint_distance_m": snaps["source_first"], "last_endpoint_distance_m": snaps["source_last"],
            "count_point_distance_m": geometry.distance(point.geometry), "geometric_checks_pass": bool(geometric), **direction,
            "supported_static_checks_no_conflict": bool(static_ok), "qualified_candidate": bool(geometric and static_ok),
            "strict_pair_evidence": pair(strict), "structure_experiment_pair_evidence": pair(structural),
            "qualified_structure_pair": bool(geometric and static_ok and pair(structural)),
            "raw_turn_sequence_unchanged": old_segments == segments, "raw_trace_resolved": not reasons,
            "formal_candidate_modified": False, "independent_experimental_interval_adjusted": True,
            "full_turn_legality_verified": False, "baseline_candidate_promoted": False, "training_exposure_ready": False})
        interval_rows.extend({"experiment_route_id": experiment_id, "year": year, "count_point_id": cp, "sequence": r.sequence,
                              "physical_edge_id": r.physical_edge_id, "from_m": r.from_m, "to_m": r.to_m} for r in adjusted.itertuples())
    OUT.mkdir(parents=True, exist_ok=True)
    gpd.GeoDataFrame(routes_out, geometry="geometry", crs=27700).to_parquet(OUT / "adjusted_experimental_routes.parquet", index=False)
    pd.DataFrame(interval_rows).to_parquet(OUT / "adjusted_experimental_intervals.parquet", index=False)
    pd.DataFrame(endpoint_rows).to_parquet(OUT / "adjusted_endpoint_evidence.parquet", index=False)
    pd.DataFrame(allocation_rows).to_csv(OUT / "additional_unit_source_lengths.csv", index=False, encoding="utf-8-sig")
    (OUT / "full_route_static_findings.json").write_text(json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "validated_physical_traces.json").write_text(json.dumps(traces, ensure_ascii=False, indent=2), encoding="utf-8")
    if router.file_sha256(baseline_path) != baseline_sha:
        raise ValueError("Baseline unexpectedly changed")
    names = ["adjusted_experimental_routes.parquet", "adjusted_experimental_intervals.parquet", "adjusted_endpoint_evidence.parquet",
             "additional_unit_source_lengths.csv", "full_route_static_findings.json", "validated_physical_traces.json"]
    audit = {"config": config, "baseline_audit_sha256": baseline_sha, "pbf_sha256": prior["pbf_sha256"],
        "input_sha256": {str(p.relative_to(ROOT)): router.file_sha256(p) for p in input_paths},
        "output_sha256": {name: router.file_sha256(OUT / name) for name in names}, "adjusted_experimental_candidates": len(routes_out),
        "physical_traces_revalidated": len(traces), "endpoint_checks": len(endpoint_rows), "baseline_unchanged": True,
        "formal_candidates_modified": 0, "baseline_promotions": 0,
        "results": [{k: v for k, v in row.items() if k != "geometry"} for row in routes_out]}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"candidates": len(routes_out), "traces": len(traces), "results": audit["results"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
