"""Check whether CP92072's length failure is caused by the 12-path cap."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import osmium
import pandas as pd
from pyproj import Transformer
from shapely.geometry import Point

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/processed"
OUT = DATA / "cp92072_expanded_search_v1"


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
    config = json.loads((ROOT / "configs/risk/major_road_routes.json").read_text(encoding="utf-8"))
    router, builder = load_script("24_reconstruct_major_road_routes"), load_script("09_build_road_units")
    connector = load_script("29_experiment_short_roundabout_connectors")
    turns = load_script("31_audit_experimental_turn_restrictions")
    via = load_script("33_audit_via_way_and_endpoint_witnesses")
    direction = load_script("26_diagnose_major_road_routes")
    semantic = load_script("35_audit_endpoint_descriptor_semantics")
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    baseline_path = DATA / "major_road_routes_v1/audit.json"
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    experiment_path = DATA / "short_roundabout_experiment_v1/audit.json"
    experiment = json.loads(experiment_path.read_text(encoding="utf-8"))
    if router.file_sha256(baseline_path) != experiment["baseline_audit_sha256"]:
        raise ValueError("Formal route baseline changed")
    if config != experiment["baseline_route_config"]:
        raise ValueError("Route configuration changed from the registered baseline")

    edge_path = DATA / "osm_20250101/road_edges.parquet"
    source_audit = json.loads((DATA / "route_source_evidence_v1/audit.json").read_text(encoding="utf-8"))
    if sha256(edge_path) != source_audit["osm_edges_sha256"]:
        raise ValueError("Fixed road graph differs from source audit")
    directed = builder.directed_road_sources(gpd.read_parquet(edge_path))
    physical = directed.drop_duplicates("physical_edge_id").reset_index(drop=True)
    nodes_path = DATA / "osm_20250101/road_nodes.parquet"
    nodes = gpd.read_parquet(nodes_path)
    graphs, records = router.build_reference_graphs(physical, nodes, config["geometry_node_tolerance_m"])
    flags = direction.direction_evidence(directed, physical)

    rows, interval_rows, search_rows, input_hashes = [], [], [], {}
    signatures_by_limit: dict[tuple[int, int], set[str]] = {}
    for year in [2024, 2025]:
        point_path = DATA / f"major_roads_v1/annual_point_link_audit_{year}.parquet"
        endpoints_path = DATA / f"major_roads_v1/official_link_endpoints_{year}.parquet"
        endpoint_candidates_path = DATA / f"major_road_endpoint_candidates_v1/all_endpoint_road_candidates_{year}.parquet"
        connector_diagnosis_path = DATA / f"major_road_diagnostics_v1/failed_link_diagnosis_{year}.parquet"
        for path in [point_path, endpoints_path, endpoint_candidates_path]:
            if router.file_sha256(path) != baseline["input_sha256"][str(year)][
                "annual_points" if path == point_path else "official_endpoints" if path == endpoints_path else "endpoint_candidates"
            ]:
                raise ValueError(f"Input changed from route baseline: {path.name}")
        input_hashes[str(year)] = {"points": sha256(point_path), "endpoints": sha256(endpoints_path),
                                   "endpoint_candidates": sha256(endpoint_candidates_path),
                                   "connector_diagnosis": sha256(connector_diagnosis_path)}
        point = gpd.read_parquet(point_path).set_index("count_point_id").loc["92072"]
        endpoint_pair = gpd.read_parquet(endpoints_path)
        endpoint_pair = endpoint_pair.loc[endpoint_pair.count_point_id.astype(str).eq("92072")].set_index("source_endpoint")
        candidates = pd.read_parquet(endpoint_candidates_path)
        accepted = candidates.loc[candidates.road_reference_agrees & candidates.distance_m.le(30)]
        start_edges = accepted.loc[accepted.endpoint_id.eq(f"{year}/92072/source_first"), "physical_edge_id"].tolist()
        end_edges = accepted.loc[accepted.endpoint_id.eq(f"{year}/92072/source_last"), "physical_edge_id"].tolist()
        failure = pd.read_parquet(connector_diagnosis_path).set_index("count_point_id").loc["92072"]
        connector_ids = json.loads(failure.missing_reference_edge_ids_json)

        original12 = gpd.read_parquet(DATA / f"short_roundabout_experiment_v1/experimental_routes_{year}.parquet")
        original12 = original12.loc[original12.count_point_id.astype(str).eq("92072")]
        for limit in [12, 120, 500]:
            temp_graphs, temp_records = connector.extend_reference_graph(
                router, graphs, records, physical, nodes, "A117", connector_ids, .1
            )
            routes, searches = router.route_link(
                temp_graphs, temp_records, {"A117"}, endpoint_pair.loc["source_first", "geometry"],
                endpoint_pair.loc["source_last", "geometry"], start_edges, end_edges,
                point.geometry, float(point.reported_link_length_m),
                config | {"max_enumerated_paths_per_reference": limit},
            )
            search_rows.extend({"year": year, "path_limit": limit, **item} for item in searches)
            filtered = []
            for route in routes:
                parts = route.pop("parts")
                missing_length = sum(abs(part["to_m"] - part["from_m"]) for part in parts
                                     if part["physical_edge_id"] in connector_ids)
                if not 0 < missing_length <= 50.000001:
                    continue
                filtered.append(route)
                route_id = "cp92072_" + hashlib.sha256(
                    f"{year}/{limit}/{route['source_intervals_signature']}".encode()
                ).hexdigest()[:24]
                start_descriptor = semantic.descriptor(str(point.start_junction_road_name), "A117")
                end_descriptor = semantic.descriptor(str(point.end_junction_road_name), "A117")
                if start_descriptor.get("kind") != "explicit_coordinates" or end_descriptor.get("kind") != "explicit_coordinates":
                    raise ValueError("Expected both A117 endpoint descriptors to contain explicit coordinates")
                stated_start = Point(*projection.transform(start_descriptor["longitude"], start_descriptor["latitude"]))
                stated_end = Point(*projection.transform(end_descriptor["longitude"], end_descriptor["latitude"]))
                route_parts = list(route["geometry"].geoms)
                actual_start = Point(route_parts[0].coords[0])
                actual_end = Point(route_parts[-1].coords[-1])
                start_coordinate_distance = actual_start.distance(stated_start)
                end_coordinate_distance = actual_end.distance(stated_end)
                rows.append({"route_id": route_id, "year": year, "path_limit": limit, **route,
                             **direction.inspect_route_direction(pd.DataFrame(parts), flags),
                             "missing_reference_length_m": missing_length,
                             "start_coordinate_terminal_distance_m": start_coordinate_distance,
                             "end_coordinate_terminal_distance_m": end_coordinate_distance,
                             "explicit_coordinate_pair_within_30m": start_coordinate_distance <= 30 and end_coordinate_distance <= 30,
                             "baseline_candidate_promoted": False})
                interval_rows.extend({"route_id": route_id, "sequence": sequence, **part}
                                     for sequence, part in enumerate(parts))
            current_signatures = {r["source_intervals_signature"] for r in filtered}
            if limit == 12 and {r["source_intervals_signature"] for r in filtered} != set(original12.source_intervals_signature):
                raise ValueError(f"12-path rerun does not reproduce original candidates for {year}")
            if limit > 12 and not current_signatures >= set(original12.source_intervals_signature):
                raise ValueError(f"Expanded search lost original candidates for {year}")
            if limit > 12:
                previous_limit = max(value for value in [12, 120, 500] if value < limit)
                if not current_signatures >= signatures_by_limit[(year, previous_limit)]:
                    raise ValueError(f"Expanded search lost candidates from previous cap for {year}/{limit}")
            signatures_by_limit[(year, limit)] = current_signatures

    route_table = gpd.GeoDataFrame(rows, geometry="geometry", crs=27700)
    interval_table = pd.DataFrame(interval_rows)
    termination = pd.DataFrame(search_rows)
    selected_edge_ids = set(interval_table.physical_edge_id)
    selected_edges = physical.loc[physical.physical_edge_id.isin(selected_edge_ids)]
    way_ids_by_edge = {row.physical_edge_id: [int(v) for v in builder.tag_values(row.osmid)]
                       for row in selected_edges.itertuples()}
    way_ids = {way_id for values in way_ids_by_edge.values() for way_id in values}
    manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    pbf_path = ROOT / manifest["file"]
    pbf_hash = sha256(pbf_path)
    if pbf_hash != manifest["sha256"]:
        raise ValueError("Fixed OSM PBF checksum differs from manifest")
    pbf_buffer = pbf_path.read_bytes()
    original = turns.OriginalWaysAndRestrictions(way_ids)
    original.apply_buffer(pbf_buffer, "pbf", locations=False)
    member_way_ids = {member["ref"] for relation in original.relations
                      for member in relation["members"] if member["type"] == "w"}
    original.ways.update(via.read_member_ways(pbf_buffer, member_way_ids - set(original.ways)))
    if way_ids - set(original.ways):
        raise ValueError("A route source way is missing from the fixed PBF")
    node_ids = {node_id for way in original.ways.values() for node_id in way["node_refs"]}
    node_xy = {}
    processor = osmium.FileProcessor(osmium.io.FileBuffer(pbf_buffer, "pbf"), entities=osmium.osm.NODE)
    processor.with_filter(osmium.filter.IdFilter(node_ids))
    for node in processor:
        if node.location.valid():
            node_xy[int(node.id)] = (float(node.location.lon), float(node.location.lat))
    xy_projected = {key: projection.transform(lon, lat) for key, (lon, lat) in node_xy.items()}
    traces = {edge.physical_edge_id: turns.physical_trace(
        edge, way_ids_by_edge[edge.physical_edge_id], original.ways, xy_projected, .1
    ) for edge in selected_edges.itertuples()}
    if not all(trace["resolved"] for trace in traces.values()):
        raise ValueError("Could not replay every selected physical edge from original OSM node chains")
    restriction_rows = []
    for route in route_table.itertuples(index=False):
        parts = interval_table.loc[interval_table.route_id.eq(route.route_id)].sort_values("sequence")
        segments, reasons = turns.trace_intervals(parts, traces, 1e-5)
        forward = via.check_order(segments, original.relations, original.ways, reasons, turns.evaluate_relation)
        reverse_segments = [{"a": segment["b"], "b": segment["a"], "way_id": segment["way_id"]}
                            for segment in reversed(segments)]
        reverse = via.check_order(reverse_segments, original.relations, original.ways, reasons, turns.evaluate_relation)
        if route.all_edges_support_source_order and not route.self_loop_direction_unknown:
            compatible = forward["status"]
        elif route.all_edges_support_reverse_order and not route.self_loop_direction_unknown:
            compatible = reverse["status"]
        else:
            compatible = "edge_direction_incompatible_or_unknown"
        no_supported_conflict = compatible == "no_conflict_in_supported_static_checks"
        restriction_rows.append({"route_id": route.route_id, "raw_trace_resolved": True,
                                 "forward_static_turn_status": forward["status"],
                                 "reverse_static_turn_status": reverse["status"],
                                 "direction_compatible_static_status": compatible,
                                 "geometric_and_direction_and_static_no_conflict": bool(
                                     route.candidate_passes_geometric_checks and no_supported_conflict
                                 ),
                                 "full_turn_legality_verified": False})
    route_table = route_table.merge(pd.DataFrame(restriction_rows), on="route_id", validate="one_to_one")
    summaries = []
    for year in [2024, 2025]:
        for limit in [12, 120, 500]:
            group = route_table.loc[route_table.year.eq(year) & route_table.path_limit.eq(limit)]
            end = termination.loc[termination.year.eq(year) & termination.path_limit.eq(limit)]
            summaries.append({
                "year": year, "path_limit": limit, "candidate_count": len(group),
                "geometric_pass_count": int(group.candidate_passes_geometric_checks.sum()),
                "source_order_direction_count": int(group.all_edges_support_source_order.sum()),
                "reverse_order_direction_count": int(group.all_edges_support_reverse_order.sum()),
                "neither_order_count": int(group.osm_edge_direction_status.eq("neither_order").sum()),
                "geometric_and_source_order_count": int((group.candidate_passes_geometric_checks & group.all_edges_support_source_order).sum()),
                "geometric_and_reverse_order_count": int((group.candidate_passes_geometric_checks & group.all_edges_support_reverse_order).sum()),
                "geometric_and_neither_order_count": int((group.candidate_passes_geometric_checks & group.osm_edge_direction_status.eq("neither_order")).sum()),
                "geometric_direction_and_supported_static_no_conflict_count": int(group.geometric_and_direction_and_static_no_conflict.sum()),
                "min_length_error_m": float(group.length_error_m.min()),
                "min_length_relative_error": float(group.length_relative_error.min()),
                "coordinate_pair_within_30m_count": int(group.explicit_coordinate_pair_within_30m.sum()),
                "search_termination": json.dumps(end.reason.tolist()),
                "search_exhausted": bool(end.search_exhausted.all()),
                "baseline_candidate_promoted": False,
            })
    expected = {
        (2024, 12): (12, 0, 0), (2024, 120): (120, 32, 32),
        (2025, 12): (12, 0, 0), (2025, 120): (120, 32, 32),
        (2024, 500): (500, 404, 397), (2025, 500): (500, 404, 397),
    }
    for row in summaries:
        key = row["year"], row["path_limit"]
        observed = (row["candidate_count"], row["geometric_pass_count"], row["geometric_and_neither_order_count"])
        if key in expected and observed != expected[key]:
            raise ValueError(f"Unexpected A117 expanded-search result for {key}: {observed}")
        if key[1] <= 120 and (row["geometric_and_source_order_count"] or row["geometric_and_reverse_order_count"]):
            raise ValueError(f"A117 geometric candidates unexpectedly have supported whole-path direction: {key}")
        if row["coordinate_pair_within_30m_count"] != row["candidate_count"]:
            raise ValueError(f"A117 explicit endpoint coordinates diverge from routed terminals: {key}")
        if key[1] == 500 and row["geometric_direction_and_supported_static_no_conflict_count"] != 7:
            raise ValueError(f"Unexpected static-check outcome for A117 at cap 500: {key}")
        if key[1] == 500 and row["search_exhausted"]:
            raise ValueError("The 500-candidate search should remain marked as truncated")
    summary = pd.DataFrame(summaries)
    OUT.mkdir(parents=True, exist_ok=True)
    route_table.to_parquet(OUT / "expanded_candidates.parquet", index=False)
    interval_table.to_parquet(OUT / "source_intervals.parquet", index=False)
    termination.to_parquet(OUT / "search_termination.parquet", index=False)
    summary.to_csv(OUT / "search_comparison.csv", index=False, encoding="utf-8-sig")
    audit = {
        "count_point_id": "92072", "road_reference": "A117", "years": [2024, 2025],
        "path_limits": [12, 120, 500], "endpoint_snap_distance_m": 30.0,
        "maximum_missing_reference_length_m": 50.0,
        "baseline_audit_sha256": sha256(baseline_path), "experiment_audit_sha256": sha256(experiment_path),
        "road_edges_sha256": sha256(edge_path), "input_sha256": input_hashes,
        "baseline_candidate_promotions": 0, "formal_path_or_endpoint_rule_changes": 0,
        "pbf_sha256": pbf_hash, "source_ways": len(way_ids), "source_restriction_relations": len(original.relations),
        "raw_physical_traces_resolved": len(traces), "full_turn_legality_verified": False,
        "output_sha256": {name: sha256(OUT / name) for name in [
            "expanded_candidates.parquet", "source_intervals.parquet", "search_termination.parquet", "search_comparison.csv"]},
    }
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(summary.to_string(index=False))
    print(f"CP92072 EXPANDED SEARCH COMPLETED: {OUT}")


if __name__ == "__main__":
    main()
