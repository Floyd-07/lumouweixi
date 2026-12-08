"""剩余五条链路的同源边截取假设、全原件精确街名/编号与局部位置证据。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import osmium
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import LineString, Point
from shapely.ops import substring

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/remaining_endpoint_gap_audit_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def matches_exact_way(tags, reference, name, fields, refs, normalize):
    return (reference in refs(tags.get("ref")), any(normalize(value) == normalize(name)
            for field in fields for value in tags.get(field, "").split(";") if value.strip()))


def outside_node_measures(segments, witness_ids, from_m, to_m, side):
    origin = from_m if side == "source_first" else to_m
    direction = (1 if to_m > from_m else -1) * (-1 if side == "source_first" else 1)
    candidates = {}
    for segment in segments:
        for node, measure in [(segment["a"], segment["lo"]), (segment["b"], segment["hi"])]:
            gap = (measure - origin) * direction
            if node in witness_ids and gap > .00001:
                candidates[(node, measure)] = {"node_id": node, "measure_m": measure, "along_source_gap_m": gap}
    return sorted(candidates.values(), key=lambda row: (row["along_source_gap_m"], row["node_id"]))


def acquire_exact_sources(buffer, config, refs, normalize, projection):
    selected = {}
    scanned = 0
    for way in osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.WAY):
        scanned += 1
        if not way.tags.get("highway"):
            continue
        tags = dict(way.tags)
        reference, name = matches_exact_way(tags, config["exact_global_road_reference"], config["exact_global_street_name"], config["name_fields"], refs, normalize)
        if reference or name:
            selected[int(way.id)] = {"way_id": int(way.id), "tags": tags, "node_refs": [int(n.ref) for n in way.nodes],
                                      "exact_reference_match": reference, "exact_name_match": name}
    requested = {node for way in selected.values() for node in way["node_refs"]}
    coordinates = {}
    for node in osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.NODE).with_filter(osmium.filter.IdFilter(requested)):
        if node.location.valid():
            x, y = projection.transform(node.location.lon, node.location.lat)
            coordinates[int(node.id)] = {"node_id": int(node.id), "longitude": node.location.lon, "latitude": node.location.lat,
                                          "x": x, "y": y, "tags": dict(node.tags)}
    if requested != set(coordinates):
        raise ValueError("Global exact-match original nodes incomplete")
    incident = {}
    for way in osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.WAY).with_filter(osmium.filter.KeyFilter("highway")):
        node_ids = [int(n.ref) for n in way.nodes]
        if not requested.isdisjoint(node_ids):
            incident[int(way.id)] = {"way_id": int(way.id), "tags": dict(way.tags), "node_refs": node_ids}
    return {"ways_scanned": scanned, "selected_ways": list(selected.values()), "nodes": list(coordinates.values()),
            "all_incident_highway_ways": list(incident.values())}


def main():
    config = json.loads((ROOT / "configs/risk/remaining_endpoint_gap_audit.json").read_text(encoding="utf-8"))
    if config["endpoint_distance_m"] != 30. or config["baseline_promotions"] != 0 or config["actual_candidates_modified"] != 0:
        raise ValueError("Diagnostic scope cannot silently alter endpoint policy")
    router, builder = load_script("24_reconstruct_major_road_routes"), load_script("09_build_road_units")
    semantic = load_script("35_audit_endpoint_descriptor_semantics")
    refs = load_script("18_audit_aadf_road_corridors").road_refs
    boundary_module = load_script("44_audit_boundary_endpoint_gaps")
    prior_folder = ROOT / "data/processed/ring_contact_node_experiment_v1"
    prior_path = prior_folder / "audit.json"
    prior = json.loads(prior_path.read_text(encoding="utf-8"))
    for path, digest in prior["input_sha256"].items():
        if router.file_sha256(ROOT / path.replace("\\", "/")) != digest:
            raise ValueError("Registered candidate inputs changed")
    for name, digest in prior["output_sha256"].items():
        if router.file_sha256(prior_folder / name) != digest:
            raise ValueError("Previous contact evidence changed")
    baseline_path = ROOT / "data/processed/major_road_routes_v1/audit.json"
    baseline_sha = router.file_sha256(baseline_path)
    if baseline_sha != prior["baseline_audit_sha256"]:
        raise ValueError("Baseline changed")
    manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    pbf = ROOT / manifest["file"]
    if router.file_sha256(pbf) != manifest["sha256"]:
        raise ValueError("Fixed original PBF changed")
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    print("[剩余端点] 扫描全原件精确B353/Maylands Way，并保留关联原始节点", flush=True)
    raw = acquire_exact_sources(pbf.read_bytes(), config, refs, semantic.normalize_name, projection)
    if raw["ways_scanned"] != manifest["pbf_contents"]["ways"]:
        raise ValueError("Global exact-match way scan incomplete")
    nodes = {n["node_id"]: n for n in raw["nodes"]}
    global_layers = []
    for way in raw["selected_ways"]:
        global_layers.append({"way_id": way["way_id"], "exact_name_match": way["exact_name_match"], "exact_reference_match": way["exact_reference_match"],
            "geometry": LineString([(nodes[key]["x"], nodes[key]["y"]) for key in way["node_refs"]]), "name": way["tags"].get("name", ""), "ref": way["tags"].get("ref", "")})
    global_frame = gpd.GeoDataFrame(global_layers, geometry="geometry", crs=27700)
    incident = raw["all_incident_highway_ways"]
    exact_node_contacts = {kind: sorted({node for way in raw["selected_ways"] if way[field] for node in way["node_refs"]}
                               & {node for way in incident if target in refs(way["tags"].get("ref")) for node in way["node_refs"]})
                           for kind, field, target in [("Maylands_Way_A12", "exact_name_match", "A12"), ("B353_A316", "exact_reference_match", "A316")]}
    raw.update({"pbf_sha256": manifest["sha256"], "same_node_target_contacts": exact_node_contacts})
    trace_path = ROOT / "data/processed/experimental_turn_audit_v1/physical_raw_trace_audit.parquet"
    traces = {r.physical_edge_id: json.loads(r.segments_json) for r in pd.read_parquet(trace_path).itertuples()}
    edge_path = ROOT / "data/processed/osm_20250101/road_edges.parquet"
    source_audit = json.loads((ROOT / "data/processed/route_source_evidence_v1/audit.json").read_text(encoding="utf-8"))
    if router.file_sha256(edge_path) != source_audit["osm_edges_sha256"]:
        raise ValueError("Physical source changed")
    directed = builder.directed_road_sources(gpd.read_parquet(edge_path))
    physical = directed.drop_duplicates("physical_edge_id").set_index("physical_edge_id")
    direction_module = load_script("26_diagnose_major_road_routes")
    directions = direction_module.direction_evidence(directed, physical.reset_index())
    boundary_path = ROOT / "data/processed/london_lad_dec2024_bfe.parquet"
    districts = gpd.read_parquet(boundary_path)
    boundary = shapely.union_all(districts.geometry.boundary.array)
    code = next(c for c in districts.columns if c.lower().startswith("lad") and c.lower().endswith("cd"))

    def district_signature(point):
        return sorted(districts.loc[districts.geometry.contains(point), code].astype(str))

    triage_raw_path = ROOT / "data/processed/missing_descriptor_triage_v1/raw_local_sources.json"
    triage_raw = json.loads(triage_raw_path.read_text(encoding="utf-8"))
    old_witnesses = {(r["year"], r["count_point_id"], r["source_endpoint"], r["expected_label"]): r["witnesses"] for r in triage_raw["endpoint_witnesses"]}
    all_routes = gpd.read_parquet(prior_folder / "unchanged_route_comparison.parquet")
    global_distances, local_rows, hypotheses, inputs, layers = [], [], [], {}, []
    for year in config["years"]:
        endpoint_path = ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"
        interval_path = ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet"
        endpoints, intervals = gpd.read_parquet(endpoint_path), pd.read_parquet(interval_path)
        qualified = all_routes.loc[all_routes.year.eq(year) & all_routes.count_point_id.isin(config["count_point_ids"]) & all_routes.qualified_candidate]
        for cp, side, field, feature in [("46211", "source_last", "exact_name_match", "Maylands Way"), ("56694", "source_first", "exact_reference_match", "B353")]:
            official = endpoints.loc[endpoints.count_point_id.eq(cp) & endpoints.source_endpoint.eq(side)].geometry.iloc[0]
            selected = global_frame.loc[global_frame[field]]
            for row in selected.itertuples():
                global_distances.append({"year": year, "count_point_id": cp, "source_endpoint": side, "feature": feature, "way_id": row.way_id,
                    "official_to_original_way_m": official.distance(row.geometry), "exact_name_match": row.exact_name_match, "exact_reference_match": row.exact_reference_match,
                    "baseline_candidate_promoted": False})
        for route in qualified.itertuples():
            cp = route.count_point_id
            side = "source_first" if cp in {"56694", "58197"} else "source_last"
            official = endpoints.loc[endpoints.count_point_id.eq(cp) & endpoints.source_endpoint.eq(side)].geometry.iloc[0]
            parts = intervals.loc[intervals.route_id.eq(route.route_id)].sort_values("sequence")
            terminal = parts.iloc[0 if side == "source_first" else -1]
            row = physical.loc[terminal.physical_edge_id]
            measure = terminal.from_m if side == "source_first" else terminal.to_m
            actual = row.geometry.interpolate(measure)
            actual_route_end = Point(next(iter(route.geometry.geoms)).coords[0]) if side == "source_first" else Point(list(route.geometry.geoms)[-1].coords[-1])
            if actual.distance(actual_route_end) > .001:
                raise ValueError("Source edge orientation differs from actual candidate endpoint")
            if cp == "17732":
                witnesses = old_witnesses[(year, cp, side, "named_end")]
                valid_ids = {w["osm_node_id"] for w in witnesses if w["official_endpoint_distance_m"] <= 30.}
                candidates = outside_node_measures(traces[terminal.physical_edge_id], valid_ids, terminal.from_m, terminal.to_m, side)
                if candidates:
                    target = candidates[0]
                    hypotheses.append(make_hypothesis(route, terminal, row.geometry, side, target["measure_m"], official, actual, directions, "same_source_edge_to_exact_cross_reference_node", node_id=target["node_id"]))
            elif cp == "58197":
                window = semantic.path_endpoint_window(route.geometry, side, 30.)
                local_rows.append({"year": year, "count_point_id": cp, "route_id": route.route_id, "kind": "administrative_boundary",
                    "source_endpoint": side, "official_to_feature_m": official.distance(boundary), "actual_to_feature_m": actual.distance(boundary),
                    "actual_window_to_feature_m": window.distance(boundary), "actual_crossing": window.intersects(boundary), "baseline_candidate_promoted": False})
                result = boundary_module.same_edge_continuation(row.geometry, terminal.from_m, terminal.to_m, side, boundary, district_signature)
                if result["crossings"]:
                    crossing = result["crossings"][0]
                    hypotheses.append(make_hypothesis(route, terminal, row.geometry, side, crossing["measure_m"], official, actual, directions,
                        "same_source_edge_to_actual_district_transition", before_district_ids=crossing["before_district_ids"], after_district_ids=crossing["after_district_ids"]))
            elif cp == "36803":
                road_subset = physical.loc[physical.ref.map(lambda value: "A205" in refs(value))]
                if road_subset.empty:
                    raise ValueError("No A205 physical geometry for contextual distance")
                distances = road_subset.geometry.distance(official)
                nearest = road_subset.loc[distances.idxmin()]
                local_rows.append({"year": year, "count_point_id": cp, "route_id": route.route_id, "kind": "nearest_A205_physical_geometry_only",
                    "source_endpoint": side, "physical_edge_id": distances.idxmin(), "original_osmids_json": json.dumps(builder.tag_values(nearest.osmid)),
                    "official_to_feature_m": official.distance(nearest.geometry), "actual_to_feature_m": actual.distance(nearest.geometry),
                    "geometry_only_not_junction_evidence": True, "baseline_candidate_promoted": False})
            if year == 2025 and cp in {"17732", "58197"}:
                layers.extend([{"route_id": route.route_id, "count_point_id": cp, "kind": "unchanged_candidate", "geometry": route.geometry},
                    {"route_id": route.route_id, "count_point_id": cp, "kind": "complete_terminal_source_edge", "geometry": row.geometry},
                    {"route_id": route.route_id, "count_point_id": cp, "kind": "actual_endpoint", "geometry": actual},
                    {"route_id": route.route_id, "count_point_id": cp, "kind": "official_endpoint", "geometry": official}])
        inputs[str(endpoint_path.relative_to(ROOT))] = router.file_sha256(endpoint_path)
        inputs[str(interval_path.relative_to(ROOT))] = router.file_sha256(interval_path)
    for hypothesis in hypotheses:
        if hypothesis["year"] == 2025:
            geometry = physical.loc[hypothesis["physical_edge_id"], "geometry"]
            layers.append({"route_id": hypothesis["route_id"], "count_point_id": hypothesis["count_point_id"], "kind": "same_edge_continuation_hypothesis",
                "geometry": substring(geometry, hypothesis["original_terminal_measure_m"], hypothesis["hypothetical_terminal_measure_m"])})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "global_exact_original_sources.json").write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    global_frame.to_parquet(OUT / "global_exact_way_geometries.parquet", index=False)
    pd.DataFrame(global_distances).to_csv(OUT / "global_exact_source_distances.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(local_rows).to_csv(OUT / "local_endpoint_context.csv", index=False, encoding="utf-8-sig")
    (OUT / "same_edge_continuation_hypotheses.json").write_text(json.dumps(hypotheses, ensure_ascii=False, indent=2), encoding="utf-8")
    pd.DataFrame(hypotheses).to_csv(OUT / "same_edge_continuation_hypotheses.csv", index=False, encoding="utf-8-sig")
    gpd.GeoDataFrame(layers, geometry="geometry", crs=27700).to_parquet(OUT / "continuation_geometry_comparison_2025.parquet", index=False)
    for path in [prior_path, prior_folder / "unchanged_route_comparison.parquet", triage_raw_path, trace_path, edge_path, baseline_path, boundary_path]:
        inputs[str(path.relative_to(ROOT))] = router.file_sha256(path)
    output_names = ["global_exact_original_sources.json", "global_exact_way_geometries.parquet", "global_exact_source_distances.csv", "local_endpoint_context.csv",
                    "same_edge_continuation_hypotheses.json", "same_edge_continuation_hypotheses.csv", "continuation_geometry_comparison_2025.parquet"]
    if router.file_sha256(baseline_path) != baseline_sha:
        raise ValueError("Baseline unexpectedly changed")
    audit = {"config": config, "baseline_audit_sha256": baseline_sha, "pbf_sha256": manifest["sha256"], "input_sha256": inputs,
        "output_sha256": {name: router.file_sha256(OUT / name) for name in output_names}, "global_ways_scanned": raw["ways_scanned"],
        "global_exact_reference_way_count": int(global_frame.exact_reference_match.sum()), "global_exact_name_way_count": int(global_frame.exact_name_match.sum()),
        "same_node_target_contacts": exact_node_contacts, "hypotheses": hypotheses, "baseline_unchanged": True, "baseline_promotions": 0, "actual_candidates_modified": 0}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"global_reference_ways": audit["global_exact_reference_way_count"], "global_name_ways": audit["global_exact_name_way_count"],
        "target_contacts": exact_node_contacts, "hypotheses": hypotheses}, ensure_ascii=False), flush=True)


def make_hypothesis(route, part, geometry, side, target_measure, official, actual, directions, kind, **extra):
    origin = part.from_m if side == "source_first" else part.to_m
    extension = substring(geometry, origin, target_measure)
    gap = abs(target_measure - origin)
    if extension.geom_type != "LineString" or abs(extension.length - gap) > .001:
        raise ValueError("Source extension geometry does not conserve length")
    along = part.to_m > part.from_m
    order_supported = directions[part.physical_edge_id]["forward" if along else "reverse"]
    target = geometry.interpolate(target_measure)
    return {"year": int(route.year), "count_point_id": route.count_point_id, "route_id": route.route_id, "source_endpoint": side,
        "kind": kind, "physical_edge_id": part.physical_edge_id, "original_from_m": float(part.from_m), "original_to_m": float(part.to_m),
        "original_terminal_measure_m": float(origin), "hypothetical_terminal_measure_m": float(target_measure),
        "source_edge_length_m": geometry.length, "along_source_gap_m": gap, "endpoint_to_target_straight_distance_m": actual.distance(target),
        "official_endpoint_to_target_m": official.distance(target), "original_length_m": route.length_m,
        "hypothetical_length_m": route.length_m + gap, "hypothetical_length_within_original_tolerance": bool(abs(route.length_m + gap - route.reported_length_m) <= max(50., .2 * route.reported_length_m)),
        "source_order_direction_supported": bool(order_supported), "actual_candidate_modified": False, "new_road_edges_needed": 0,
        "baseline_candidate_promoted": False, "hypothetical_pair_validated": False, "full_turn_legality_verified": False, **extra}


if __name__ == "__main__":
    main()
