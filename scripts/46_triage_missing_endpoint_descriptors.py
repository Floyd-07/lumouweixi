"""对13条证据缺口链路补查全部局部原始节点，输出同节点证据与显式环岛线索。"""

from __future__ import annotations

import importlib.util
import json
import math
from collections import defaultdict
from pathlib import Path

import geopandas as gpd
import osmium
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import LineString, Point

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/missing_descriptor_triage_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def endpoint_status(has_near_node, has_wide_node, has_ring, kind):
    if kind == "local_authority_boundary":
        return "administrative_boundary_source_separate_from_node_evidence"
    if has_near_node:
        return "exact_raw_node_evidence_within_30m_path_reach_not_assumed"
    if has_wide_node:
        return "exact_raw_node_evidence_only_outside_30m"
    if has_ring:
        return "explicit_ring_connects_references_but_no_same_node_witness"
    if kind == "street_name":
        return "exact_original_street_name_not_found_no_rename_inferred"
    return "exact_raw_node_and_explicit_ring_evidence_not_found_in_scope"


def street_name_gap(group):
    named = group.loc[group.descriptor_kind.eq("street_name")]
    return bool(not named.empty and named.groupby("expected_label").raw_node_witness_count.sum().eq(0).any())


def tile_index(endpoints, radius):
    padded = gpd.GeoSeries(endpoints.geometry.buffer(radius + 2), crs=27700).to_crs(4326)
    tiles = defaultdict(list)
    for index, geometry in enumerate(padded):
        x1, y1, x2, y2 = geometry.bounds
        for x in range(math.floor(x1 * 1000), math.floor(x2 * 1000) + 1):
            for y in range(math.floor(y1 * 1000), math.floor(y2 * 1000) + 1):
                tiles[(x, y)].append(index)
    return tiles


def collect_nodes(buffer, endpoints, radius, projection):
    tiles = tile_index(endpoints, radius)
    centers = endpoints.geometry.tolist()
    found, scanned = {}, 0
    for node in osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.NODE):
        scanned += 1
        if not node.location.valid():
            continue
        lon, lat = node.location.lon, node.location.lat
        indexes = tiles.get((math.floor(lon * 1000), math.floor(lat * 1000)))
        if not indexes:
            continue
        x, y = projection.transform(lon, lat)
        if any((x - centers[i].x) ** 2 + (y - centers[i].y) ** 2 <= radius ** 2 for i in indexes):
            found[int(node.id)] = {"node_id": int(node.id), "longitude": lon, "latitude": lat,
                                   "x": x, "y": y, "tags": dict(node.tags)}
    return found, scanned


def ring_contacts(ring, ways, ref_parser):
    nodes = {key for way in ring for key in way["node_refs"]}
    contacts = defaultdict(set)
    for way in ways.values():
        shared = set(way["node_refs"]) & nodes
        if shared:
            for ref in ref_parser(way["tags"].get("ref")):
                contacts[ref].update(shared)
    return {key: sorted(value) for key, value in sorted(contacts.items())}


def main():
    config = json.loads((ROOT / "configs/risk/missing_descriptor_triage.json").read_text(encoding="utf-8"))
    if config["endpoint_distance_m"] != 30. or config["raw_node_search_radius_m"] != 250. or config["baseline_promotions"] != 0:
        raise ValueError("Review this diagnostic scope before changing evidence rules")
    source, router = load_script("35_audit_endpoint_descriptor_semantics"), load_script("24_reconstruct_major_road_routes")
    feasibility = load_script("40_audit_unresolved_endpoint_feasibility")
    structure = load_script("42_experiment_junction_structure_evidence")
    ref_parser = load_script("18_audit_aadf_road_corridors").road_refs
    offsets_folder = ROOT / "data/processed/endpoint_offset_diagnostics_v1"
    offset_audit_path = offsets_folder / "audit.json"
    offset_audit = json.loads(offset_audit_path.read_text(encoding="utf-8"))
    typed_path = ROOT / "data/processed/endpoint_descriptor_audit_v1/audit.json"
    typed = json.loads(typed_path.read_text(encoding="utf-8"))
    if router.file_sha256(typed_path) != offset_audit["typed_endpoint_audit_sha256"]:
        raise ValueError("Typed evidence changed")
    baseline_path = ROOT / "data/processed/major_road_routes_v1/audit.json"
    baseline_sha = router.file_sha256(baseline_path)
    short = json.loads((ROOT / "data/processed/short_roundabout_experiment_v1/audit.json").read_text(encoding="utf-8"))
    if baseline_sha != short["baseline_audit_sha256"]:
        raise ValueError("Baseline changed")
    manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    pbf = ROOT / manifest["file"]
    if router.file_sha256(pbf) != offset_audit["pbf_sha256"]:
        raise ValueError("Original PBF changed")
    tables, inputs, selected = {}, {}, []
    for year in config["years"]:
        diagnosis_path = offsets_folder / f"link_offset_diagnosis_{year}.parquet"
        diagnosis = pd.read_parquet(diagnosis_path)
        team = diagnosis.loc[diagnosis.diagnostic_status.eq(config["source_diagnosis"])]
        if len(team) != config["expected_links_per_year"] or not team.count_point_id.is_unique:
            raise ValueError("Review links changed since triage scope was defined")
        endpoint_path = ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"
        point_path = ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet"
        for path, key in [(endpoint_path, "endpoints"), (point_path, "annual_points")]:
            if router.file_sha256(path) != typed["input_sha256"][str(year)][key]:
                raise ValueError("Official source changed")
        endpoints = gpd.read_parquet(endpoint_path)
        endpoints = endpoints.loc[endpoints.count_point_id.isin(team.count_point_id)]
        points = gpd.read_parquet(point_path).set_index("count_point_id")
        old_witness_path = offsets_folder / f"raw_node_descriptor_witnesses_{year}.json"
        old_witnesses = {(r["count_point_id"], r["source_endpoint"], r["expected_label"]): r["witnesses"] for r in json.loads(old_witness_path.read_text(encoding="utf-8"))}
        tables[year] = team, endpoints, points, old_witnesses
        selected.append(endpoints)
        for path in [diagnosis_path, endpoint_path, point_path, old_witness_path]:
            inputs[str(path.relative_to(ROOT))] = router.file_sha256(path)
    endpoints = gpd.GeoDataFrame(pd.concat(selected, ignore_index=True), geometry="geometry", crs=27700)
    buffer = pbf.read_bytes()
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    print("[13条缺口] 扫描全部原始节点，补查简化前道路编号/街名与环岛结构", flush=True)
    raw_nodes, scanned = collect_nodes(buffer, endpoints, 250., projection)
    if scanned != manifest["pbf_contents"]["nodes"]:
        raise ValueError("Original-node scan incomplete")
    local_node_ids = set(raw_nodes)
    ways, components = feasibility.collect_ways(buffer, local_node_ids)
    ring_node_ids = {key for component in components for wid in component for key in ways[wid]["node_refs"]}
    # Complete incident road evidence around all members, including nodes outside local circles.
    if ring_node_ids:
        processor = osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.WAY).with_filter(osmium.filter.KeyFilter("highway"))
        for way in processor:
            ids = [int(n.ref) for n in way.nodes]
            if not ring_node_ids.isdisjoint(ids):
                ways[int(way.id)] = {"way_id": int(way.id), "node_refs": ids, "tags": dict(way.tags)}
    missing = ring_node_ids - set(raw_nodes)
    if missing:
        for node in osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.NODE).with_filter(osmium.filter.IdFilter(missing)):
            x, y = projection.transform(node.location.lon, node.location.lat)
            raw_nodes[int(node.id)] = {"node_id": int(node.id), "longitude": node.location.lon, "latitude": node.location.lat,
                                       "x": x, "y": y, "tags": dict(node.tags)}
    if not ring_node_ids <= set(raw_nodes):
        raise ValueError("Raw ring nodes missing")
    rings, ring_layers = [], []
    for index, component in enumerate(components):
        ring = [ways[key] for key in component]
        geometry = shapely.union_all([LineString([(raw_nodes[key]["x"], raw_nodes[key]["y"]) for key in way["node_refs"]]) for way in ring])
        record = {"component_id": index, "way_ids": component, "closed_raw_cycle": structure.closed_cycle(ring),
                  "original_names": sorted({way["tags"].get("name", "") for way in ring}), "road_contacts": ring_contacts(ring, ways, ref_parser)}
        rings.append(record)
        ring_layers.append({"component_id": index, "closed_raw_cycle": record["closed_raw_cycle"], "geometry": geometry})
    boundary_path = ROOT / "data/processed/london_lad_dec2024_bfe.parquet"
    if router.file_sha256(boundary_path) != typed["boundary_parquet_sha256"]:
        raise ValueError("Boundary changed")
    boundary = shapely.union_all(gpd.read_parquet(boundary_path).geometry.boundary.array)
    node_frame = gpd.GeoDataFrame([{"node_id": key, "geometry": Point(row["x"], row["y"])} for key, row in raw_nodes.items()], geometry="geometry", crs=27700)
    simplified_ids = set(gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_nodes.parquet").index)
    rows, witness_details, ring_clues, names = [], [], [], []
    for year, (_team, eps, points, old) in tables.items():
        for endpoint in eps.itertuples():
            point = points.loc[endpoint.count_point_id]
            indexes = node_frame.sindex.query(endpoint.geometry, predicate="dwithin", distance=250.)
            node_ids = set(node_frame.iloc[indexes].node_id)
            for label, text in [("named_start", point.start_junction_road_name), ("named_end", point.end_junction_road_name)]:
                info = source.descriptor(text, point.road_name)
                witnesses = source.raw_node_witnesses(info, ref_parser(point.road_name), node_ids, ways, {key: raw_nodes[key]["tags"] for key in node_ids})
                for w in witnesses:
                    node = raw_nodes[w["osm_node_id"]]
                    w["official_endpoint_distance_m"] = endpoint.geometry.distance(Point(node["x"], node["y"]))
                    w["retained_in_simplified_graph"] = w["osm_node_id"] in simplified_ids
                old_ids = {w["osm_node_id"] for w in old[(endpoint.count_point_id, endpoint.source_endpoint, label)]}
                new_ids = {w["osm_node_id"] for w in witnesses}
                if not old_ids <= new_ids:
                    raise ValueError("Original same-node evidence lost in complete raw scan")
                key = {"year": year, "count_point_id": endpoint.count_point_id, "source_endpoint": endpoint.source_endpoint, "expected_label": label}
                clue_count = 0
                if info["kind"] == "road_reference":
                    targets, crosses = ref_parser(point.road_name), set(info["road_refs"]) - ref_parser(point.road_name)
                    for ring, layer in zip(rings, ring_layers):
                        target = sorted(targets & set(ring["road_contacts"]))
                        cross = sorted(crosses & set(ring["road_contacts"]))
                        distance = endpoint.geometry.distance(layer["geometry"])
                        if ring["closed_raw_cycle"] and target and cross and distance <= 250.:
                            clue_count += 1
                            ring_clues.append({**key, "component_id": ring["component_id"], "official_to_ring_m": distance,
                                "target_references": target, "cross_references": cross, "road_contacts": ring["road_contacts"],
                                "actual_route_source_overlap_checked": False, "descriptor_semantics_finalized": False})
                if info["kind"] == "street_name":
                    by_node = defaultdict(list)
                    for way in ways.values():
                        for node_id in set(way["node_refs"]) & node_ids:
                            by_node[node_id].append(way)
                    for node_id, incident in by_node.items():
                        if not any(ref_parser(point.road_name) & ref_parser(w["tags"].get("ref")) for w in incident):
                            continue
                        for way in incident:
                            if ref_parser(point.road_name) & ref_parser(way["tags"].get("ref")):
                                continue
                            for field in ["name", "official_name", "alt_name", "name:en"]:
                                if way["tags"].get(field):
                                    names.append({**key, "expected_name": text, "node_id": node_id, "way_id": way["way_id"], "field": field,
                                                  "original_name": way["tags"][field], "name_equivalence_assumed": False})
                near = any(w["official_endpoint_distance_m"] <= 30. for w in witnesses)
                distance = min((w["official_endpoint_distance_m"] for w in witnesses), default=None)
                rows.append({**key, "road_name": point.road_name, "original_text": text, "descriptor_kind": info["kind"],
                    "raw_node_witness_count": len(witnesses), "nearest_raw_witness_m": distance, "raw_node_evidence_within_30m": near,
                    "additional_raw_witness_nodes": len(new_ids - old_ids), "closed_ring_reference_clues": clue_count,
                    "official_to_boundary_m": endpoint.geometry.distance(boundary) if info["kind"] == "local_authority_boundary" else None,
                    "status": endpoint_status(near, bool(witnesses), bool(clue_count), info["kind"]), "actual_path_reach_checked": False,
                    "baseline_candidate_promoted": False})
                witness_details.append({**key, "witnesses": witnesses})
        print(f"[13条缺口] {year}: 原始同节点证据和显式闭环线索已分类", flush=True)
    table = pd.DataFrame(rows)
    summaries = []
    for (year, cp), group in table.groupby(["year", "count_point_id"]):
        flags = {(r.source_endpoint, r.expected_label): bool(r.raw_node_evidence_within_30m or (pd.notna(r.official_to_boundary_m) and r.official_to_boundary_m <= 30.)) for r in group.itertuples()}
        summaries.append({"year": int(year), "count_point_id": cp, "road_name": group.road_name.iloc[0],
            "same_node_or_boundary_pair_necessary_condition_30m": feasibility.pair_necessary_condition(flags),
            "additional_raw_witness_nodes": int(group.additional_raw_witness_nodes.sum()),
            "has_closed_ring_reference_clue": bool(group.closed_ring_reference_clues.gt(0).any()),
            "has_exact_street_name_gap": street_name_gap(group),
            "baseline_candidate_promoted": False})
    OUT.mkdir(parents=True, exist_ok=True)
    table.to_parquet(OUT / "endpoint_descriptor_triage.parquet", index=False)
    table.to_csv(OUT / "endpoint_descriptor_triage.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(summaries).to_csv(OUT / "link_review.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(names).to_csv(OUT / "nearby_original_names.csv", index=False, encoding="utf-8-sig")
    gpd.GeoDataFrame(ring_layers, geometry="geometry", crs=27700).to_parquet(OUT / "nearby_explicit_rings.parquet", index=False)
    (OUT / "raw_local_sources.json").write_text(json.dumps({"pbf_sha256": manifest["sha256"], "raw_nodes_scanned": scanned,
        "local_node_ids": sorted(local_node_ids), "nodes": list(raw_nodes.values()), "ways": list(ways.values()), "rings": rings,
        "endpoint_witnesses": witness_details, "ring_reference_clues": ring_clues}, ensure_ascii=False, indent=2), encoding="utf-8")
    for path in [offset_audit_path, typed_path, baseline_path, boundary_path, ROOT / "data/processed/osm_20250101/road_nodes.parquet"]:
        inputs[str(path.relative_to(ROOT))] = router.file_sha256(path)
    if router.file_sha256(baseline_path) != baseline_sha:
        raise ValueError("Baseline unexpectedly changed")
    outputs = ["endpoint_descriptor_triage.parquet", "endpoint_descriptor_triage.csv", "link_review.csv", "nearby_original_names.csv", "nearby_explicit_rings.parquet", "raw_local_sources.json"]
    audit = {"config": config, "baseline_audit_sha256": baseline_sha, "pbf_sha256": manifest["sha256"], "input_sha256": inputs,
        "output_sha256": {name: router.file_sha256(OUT / name) for name in outputs}, "raw_nodes_scanned": scanned,
        "local_raw_nodes": len(local_node_ids), "raw_nodes_including_rings": len(raw_nodes), "original_highway_ways": len(ways),
        "explicit_ring_components": len(rings), "endpoint_descriptor_checks": len(rows), "ring_reference_clues": len(ring_clues),
        "link_review": summaries, "baseline_promotions": 0, "baseline_unchanged": True, "actual_candidates_modified": 0}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"checks": len(rows), "raw_nodes": len(raw_nodes), "ways": len(ways), "rings": len(rings), "links": summaries}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
