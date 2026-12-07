"""同一路径上对照单节点与显式环岛/单条已命名高速出口支路证据，独立存储。"""

from __future__ import annotations

import importlib.util
import json
import re
from itertools import pairwise
from pathlib import Path

import geopandas as gpd
import networkx as nx
import osmium
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import LineString, Point

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/junction_structure_experiment_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def raw_graph(ways):
    graph = nx.Graph()
    for way in ways:
        for a, b in pairwise(way["node_refs"]):
            graph.add_edge(a, b)
    return graph


def closed_cycle(ways):
    graph = raw_graph(ways)
    return bool(len(graph) >= 3 and nx.is_connected(graph) and not nx.number_of_selfloops(graph)
                and all(degree == 2 for _node, degree in graph.degree()))


def source_window_overlap(parts, traces, way_ids, side, window):
    """Count actual clipped source lengths, not a planar intersection with a different road."""
    total = sum(abs(p.to_m - p.from_m) for p in parts.itertuples())
    start, end = (0., min(window, total)) if side == "source_first" else (max(0., total - window), total)
    offset, overlap = 0., 0.
    for part in parts.sort_values("sequence").itertuples():
        lo, hi = sorted([part.from_m, part.to_m])
        for segment in traces[part.physical_edge_id]:
            if len(segment["way_ids"]) != 1 or segment["way_ids"][0] not in way_ids:
                continue
            a, b = max(lo, segment["lo"]), min(hi, segment["hi"])
            if b <= a:
                continue
            left, right = sorted([offset + abs(a - part.from_m), offset + abs(b - part.from_m)])
            overlap += max(0., min(right, end) - max(left, start))
        offset += hi - lo
    return overlap


def actual_contact_nodes(contacts, coordinates, official, reached, length, side, threshold):
    found = []
    for node_id in sorted(contacts):
        distance = official.distance(Point(*coordinates[node_id]))
        if distance > threshold:
            continue
        gaps = [position if side == "source_first" else length - position for position in reached.get(node_id, [])]
        acceptable = [gap for gap in gaps if -.00001 <= gap <= threshold + .00001]
        if acceptable:
            found.append({"osm_node_id": node_id, "official_distance_m": distance, "path_endpoint_distance_m": max(0., min(acceptable))})
    return found


def read_motorway_branch(buffer, reference, seed):
    links = {}
    for way in osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.WAY).with_filter(osmium.filter.KeyFilter("highway")):
        if way.tags.get("highway") == "motorway_link" and way.tags.get("ref") == reference:
            links[int(way.id)] = {"way_id": int(way.id), "node_refs": [int(n.ref) for n in way.nodes], "tags": dict(way.tags)}
    graph = raw_graph(links.values())
    component = nx.node_connected_component(graph, seed)
    selected = {key: w for key, w in links.items() if set(w["node_refs"]) & component}
    incident = {}
    for way in osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.WAY).with_filter(osmium.filter.KeyFilter("highway")):
        ids = [int(n.ref) for n in way.nodes]
        if set(ids) & component:
            incident[int(way.id)] = {"way_id": int(way.id), "node_refs": ids, "tags": dict(way.tags)}
    return selected, incident, component, len(links)


def main():
    config = json.loads((ROOT / "configs/risk/junction_structure_experiment.json").read_text(encoding="utf-8"))
    if config["endpoint_distance_m"] != 30. or config["baseline_promotions"] != 0 or not config["roundabout_requires_closed_raw_cycle"]:
        raise ValueError("Review experiment semantics before changing these settings")
    router, builder = load_script("24_reconstruct_major_road_routes"), load_script("09_build_road_units")
    turns, via = load_script("31_audit_experimental_turn_restrictions"), load_script("33_audit_via_way_and_endpoint_witnesses")
    semantic, offsets = load_script("35_audit_endpoint_descriptor_semantics"), load_script("37_diagnose_endpoint_offsets")
    refs = load_script("18_audit_aadf_road_corridors").road_refs
    baseline = ROOT / "data/processed/major_road_routes_v1/audit.json"
    previous = ROOT / "data/processed/unresolved_endpoint_feasibility_v1"
    prior = json.loads((previous / "audit.json").read_text(encoding="utf-8"))
    pair_condition = load_script("40_audit_unresolved_endpoint_feasibility").pair_necessary_condition
    if router.file_sha256(ROOT / "data/processed/targeted_route_search_v1/audit.json") != prior["targeted_search_audit_sha256"]:
        raise ValueError("Targeted search audit changed")
    baseline_sha = router.file_sha256(baseline)
    if baseline_sha != prior["baseline_audit_sha256"]:
        raise ValueError("Baseline changed")
    raw_path = previous / "raw_local_junction_evidence.json"
    if router.file_sha256(raw_path) != prior["raw_evidence_sha256"]:
        raise ValueError("Previous raw evidence changed")
    local = json.loads(raw_path.read_text(encoding="utf-8"))
    manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    pbf = ROOT / manifest["file"]
    if router.file_sha256(pbf) != prior["pbf_sha256"]:
        raise ValueError("Fixed PBF changed")
    print("[路口结构] 提取全原件中同编号高速连接道，沿真实节点限定单条出口支路", flush=True)
    buffer = pbf.read_bytes()
    branch, incident, branch_nodes, global_link_count = read_motorway_branch(buffer, config["motorway_reference"], config["motorway_junction_node_id"])
    ways = {w["way_id"]: w for w in local["ways"]} | incident | branch
    nodes = {n["node_id"]: n for n in local["nodes"]}
    needed = branch_nodes - set(nodes)
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    if needed:
        for node in osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.NODE).with_filter(osmium.filter.IdFilter(needed)):
            x, y = projection.transform(node.location.lon, node.location.lat)
            nodes[int(node.id)] = {"node_id": int(node.id), "longitude": node.location.lon, "latitude": node.location.lat,
                                   "x": x, "y": y, "tags": dict(node.tags)}
    if not branch_nodes <= set(nodes):
        raise ValueError("Branch node coordinates missing")
    seed = config["motorway_junction_node_id"]
    if nodes[seed]["tags"].get("highway") != "motorway_junction" or nodes[seed]["tags"].get("ref") != config["motorway_junction_ref"]:
        raise ValueError("Motorway junction seed lacks exact original tags")
    if not any(seed in w["node_refs"] and w["tags"].get("highway") == "motorway" and config["motorway_reference"] in refs(w["tags"].get("ref")) for w in incident.values()):
        raise ValueError("Labelled junction is not attached to the expected mainline")
    xy = {key: (n["x"], n["y"]) for key, n in nodes.items()}
    contacts = {key for w in incident.values() if "A4" in refs(w["tags"].get("ref")) for key in set(w["node_refs"]) & branch_nodes}
    directed = nx.DiGraph()
    for way in branch.values():
        if way["tags"].get("oneway") not in {"yes", "1", "true", "-1"}:
            raise ValueError("Branch direction requires explicit source evidence")
        ids = way["node_refs"] if way["tags"]["oneway"] != "-1" else list(reversed(way["node_refs"]))
        for a, b in pairwise(ids):
            directed.add_edge(a, b, length=Point(*xy[a]).distance(Point(*xy[b])), way_id=way["way_id"])
    branch_paths = []
    for contact in sorted(contacts):
        if nx.has_path(directed, seed, contact):
            path = nx.shortest_path(directed, seed, contact, weight="length")
            branch_paths.append({"contact_node_id": contact, "node_ids": path,
                                 "way_ids": [directed[a][b]["way_id"] for a, b in pairwise(path)],
                                 "length_m": sum(directed[a][b]["length"] for a, b in pairwise(path))})
    branch_geometry = shapely.union_all([LineString([xy[key] for key in w["node_refs"]]) for w in branch.values()])
    component_rows, ring_records = [], []
    for index, ids in enumerate(local["roundabout_components"]):
        members = [ways[key] for key in ids]
        if not all(w["tags"].get("junction") in {"roundabout", "circular"} for w in members) or not closed_cycle(members):
            raise ValueError("Explicit roundabout does not form a closed raw-node cycle")
        ring_nodes = set(raw_graph(members))
        touching = [w for w in ways.values() if set(w["node_refs"]) & ring_nodes]
        road_contacts = {ref: sorted({key for w in touching if ref in refs(w["tags"].get("ref")) for key in set(w["node_refs"]) & ring_nodes}) for ref in ["A4", "A316"]}
        geometry = shapely.union_all([LineString([xy[key] for key in w["node_refs"]]) for w in members])
        ring_records.append({"component_id": f"ring_{index}", "way_ids": ids, "node_ids": sorted(ring_nodes), "road_contacts": road_contacts})
        component_rows.append({"component_id": f"ring_{index}", "kind": "explicit_closed_roundabout", "geometry": geometry,
                               "way_ids_json": json.dumps(ids), "contact_nodes_json": json.dumps(road_contacts), "baseline_candidate_promoted": False})
    component_rows.append({"component_id": "M4_J2_single_exit", "kind": "labelled_motorway_exit_branch", "geometry": branch_geometry,
                           "way_ids_json": json.dumps(sorted(branch)), "contact_nodes_json": json.dumps({"A4": sorted(contacts)}), "baseline_candidate_promoted": False})
    targeted = ROOT / "data/processed/targeted_route_search_v1"
    routes_path, interval_path = targeted / "targeted_route_findings.parquet", targeted / "source_intervals.parquet"
    routes = gpd.read_parquet(routes_path).loc[lambda r: r.path_limit.eq(config["route_path_limit"]) & r.count_point_id.isin(config["count_point_ids"])]
    intervals = pd.read_parquet(interval_path)
    targeted_raw_path = targeted / "raw_expanded_route_evidence.json"
    original = json.loads(targeted_raw_path.read_text(encoding="utf-8"))
    original_ways = {w["way_id"]: w for w in original["ways"]}
    original_xy = {r["node_id"]: projection.transform(r["longitude"], r["latitude"]) for r in original["node_locations_wgs84"]}
    edge_path = ROOT / "data/processed/osm_20250101/road_edges.parquet"
    source_audit = json.loads((ROOT / "data/processed/route_source_evidence_v1/audit.json").read_text(encoding="utf-8"))
    if router.file_sha256(edge_path) != source_audit["osm_edges_sha256"]:
        raise ValueError("Original physical edges changed")
    selected_ids = set(intervals.loc[intervals.route_id.isin(routes.route_id)].physical_edge_id)
    physical = builder.physical_roads(gpd.read_parquet(edge_path))
    traces = {r.physical_edge_id: turns.physical_trace(r, [int(key) for key in builder.tag_values(r.osmid)], original_ways, original_xy, .1)
              for r in physical.loc[physical.physical_edge_id.isin(selected_ids)].itertuples()}
    if set(traces) != selected_ids or not all(t["resolved"] for t in traces.values()):
        raise ValueError("Candidate source traces incomplete")
    raw_traces = {key: trace["segments"] for key, trace in traces.items()}
    boundary_path = ROOT / "data/processed/london_lad_dec2024_bfe.parquet"
    boundary = shapely.union_all(gpd.read_parquet(boundary_path).geometry.boundary.array)
    old_witnesses = {(r["year"], r["count_point_id"], r["source_endpoint"], r["expected_label"]): r["witnesses"] for r in local["endpoint_witnesses"]}
    endpoint_cache = {year: gpd.read_parquet(ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet") for year in config["years"]}
    check_table = pd.read_parquet(previous / "raw_endpoint_necessary_conditions.parquet")
    checks = {(r.year, r.count_point_id, r.source_endpoint, r.expected_label): r for r in check_table.itertuples()}
    findings, detail_rows = [], []
    for route in routes.to_dict("records"):
        parts = intervals.loc[intervals.route_id.eq(route["route_id"])].sort_values("sequence")
        reached, length = via.reached_node_measures(parts, raw_traces, .00001)
        if abs(length - route["length_m"]) > .001:
            raise ValueError("Unchanged candidate interval length mismatch")
        strict, alternative = {}, {}
        for side in ["source_first", "source_last"]:
            pair = endpoint_cache[route["year"]]
            endpoint = pair.loc[pair.count_point_id.eq(route["count_point_id"]) & pair.source_endpoint.eq(side)].iloc[0].geometry
            window = semantic.path_endpoint_window(route["geometry"], side, 30.)
            for label in ["named_start", "named_end"]:
                key = route["year"], route["count_point_id"], side, label
                descriptor = checks[key]
                if descriptor.descriptor_kind == "local_authority_boundary":
                    existing = endpoint.distance(boundary) <= 30. and window.intersects(boundary)
                    detail_rows.append({"route_id": route["route_id"], "year": route["year"], "count_point_id": route["count_point_id"],
                        "source_endpoint": side, "expected_label": label, "component_id": "ONS_Dec2024_boundary", "kind": "unchanged_actual_boundary_crossing",
                        "official_to_component_m": endpoint.distance(boundary), "actual_window_to_boundary_m": window.distance(boundary),
                        "structural_evidence_found": bool(existing), "contact_witnesses": []})
                else:
                    existing = bool(offsets.node_evidence_within(old_witnesses[key], reached, length, side, 30.))
                strict[(side, label)] = alternative[(side, label)] = existing
                if re.search(r"\broundabout\b", descriptor.original_text, re.IGNORECASE):
                    for ring, geometry_row in zip(ring_records, component_rows):
                        overlap = source_window_overlap(parts, raw_traces, set(ring["way_ids"]), side, 30.)
                        supported = (bool(ring["road_contacts"]["A4"]) and bool(ring["road_contacts"]["A316"])
                                     and endpoint.distance(geometry_row["geometry"]) <= 30. and overlap > .00001)
                        alternative[(side, label)] |= supported
                        detail_rows.append({"route_id": route["route_id"], "year": route["year"], "count_point_id": route["count_point_id"],
                            "source_endpoint": side, "expected_label": label, "component_id": ring["component_id"], "kind": "closed_roundabout_source_overlap",
                            "official_to_component_m": endpoint.distance(geometry_row["geometry"]), "actual_endpoint_window_source_overlap_m": overlap,
                            "structural_evidence_found": bool(supported), "contact_witnesses": []})
                elif descriptor.original_text == "M4 J2":
                    supported_contacts = {p["contact_node_id"] for p in branch_paths}
                    found = actual_contact_nodes(supported_contacts, xy, endpoint, reached, length, side, 30.)
                    alternative[(side, label)] |= bool(found)
                    detail_rows.append({"route_id": route["route_id"], "year": route["year"], "count_point_id": route["count_point_id"],
                        "source_endpoint": side, "expected_label": label, "component_id": "M4_J2_single_exit", "kind": "labelled_exit_to_actual_A4_contact",
                        "official_to_component_m": endpoint.distance(branch_geometry), "nearest_A4_contact_distance_m": min((endpoint.distance(Point(*xy[node])) for node in supported_contacts), default=None),
                        "actual_endpoint_window_source_overlap_m": None, "structural_evidence_found": bool(found), "contact_witnesses": found})
        if pair_condition(strict) != route["pair_evidence_at_30m"]:
            raise ValueError("Strict endpoint replay differs from previous route")
        findings.append({**route, "strict_pair_evidence": pair_condition(strict), "experimental_structure_pair_evidence": pair_condition(alternative),
                         "qualified_with_structure_pair": bool(route["qualified_candidate"] and pair_condition(alternative)),
                         "strict_endpoint_flags_json": json.dumps({f"{side}/{label}": bool(value) for (side, label), value in strict.items()}),
                         "experimental_endpoint_flags_json": json.dumps({f"{side}/{label}": bool(value) for (side, label), value in alternative.items()}),
                         "endpoint_definition_finalized": False})
    OUT.mkdir(parents=True, exist_ok=True)
    gpd.GeoDataFrame(findings, geometry="geometry", crs=27700).to_parquet(OUT / "unchanged_route_comparison.parquet", index=False)
    gpd.GeoDataFrame(component_rows, geometry="geometry", crs=27700).to_parquet(OUT / "explicit_junction_components.parquet", index=False)
    raw_output = OUT / "junction_raw_source.json"
    raw_output.write_text(json.dumps({"pbf_sha256": prior["pbf_sha256"], "nodes": list(nodes.values()), "ways": list(ways.values()),
        "ring_components": ring_records, "motorway_branch_way_ids": sorted(branch), "motorway_branch_nodes": sorted(branch_nodes),
        "motorway_A4_contact_nodes": sorted(contacts), "motorway_directed_paths": branch_paths,
        "all_PBF_M4_motorway_link_way_count": global_link_count, "motorway_component_scope": "single labelled exit branch; not the entire interchange",
        "branch_path_full_turn_legality_verified": False}, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "route_structure_details.json").write_text(json.dumps(detail_rows, ensure_ascii=False, indent=2), encoding="utf-8")
    summaries = []
    frame = pd.DataFrame(findings).drop(columns="geometry")
    for (year, cp), group in frame.groupby(["year", "count_point_id"]):
        summaries.append({"year": int(year), "count_point_id": cp, "unchanged_candidates": len(group),
            "qualified_candidates": int(group.qualified_candidate.sum()), "strict_qualified_pair": bool((group.qualified_candidate & group.strict_pair_evidence).any()),
            "experimental_qualified_pair": bool(group.qualified_with_structure_pair.any()), "baseline_candidate_promoted": False})
    pd.DataFrame(summaries).to_csv(OUT / "link_comparison.csv", index=False, encoding="utf-8-sig")
    input_hashes = {str(path.relative_to(ROOT)): router.file_sha256(path) for path in [previous / "audit.json", raw_path, previous / "raw_endpoint_necessary_conditions.parquet",
        targeted / "audit.json", routes_path, interval_path, targeted_raw_path, edge_path, boundary_path]}
    for year in config["years"]:
        path = ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"
        if router.file_sha256(path) != prior["input_sha256"][str(year)]["official_endpoints"]:
            raise ValueError("Official endpoints changed")
        input_hashes[str(path.relative_to(ROOT))] = router.file_sha256(path)
    if router.file_sha256(baseline) != baseline_sha:
        raise ValueError("Baseline unexpectedly changed")
    audit = {"config": config, "pbf_sha256": prior["pbf_sha256"], "baseline_audit_sha256": baseline_sha, "input_sha256": input_hashes,
             "raw_output_sha256": router.file_sha256(raw_output), "route_comparisons": len(findings), "resolved_physical_traces": len(traces),
             "link_comparisons": summaries, "baseline_unchanged": True, "baseline_promotions": 0, "endpoint_definition_finalized": False}
    audit["output_sha256"] = {name: router.file_sha256(OUT / name) for name in ["unchanged_route_comparison.parquet", "explicit_junction_components.parquet", "junction_raw_source.json", "route_structure_details.json", "link_comparison.csv"]}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"branch_way_ids": sorted(branch), "branch_A4_contact_nodes": sorted(contacts), "directed_exit_paths": branch_paths, "links": summaries}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
