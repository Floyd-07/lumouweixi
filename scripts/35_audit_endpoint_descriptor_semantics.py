"""区分行政区边界、明确坐标、街名与道路/路口编号，保留原始端点描述的含义。"""

from __future__ import annotations

import importlib.util
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

import geopandas as gpd
import osmium
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import Point

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/endpoint_descriptor_audit_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def normalize_name(value):
    text = unicodedata.normalize("NFKC", str(value)).casefold().replace("’", "'").replace("‘", "'")
    return " ".join(text.split())


def descriptor(value, road_name):
    text = str(value).strip()
    normalized = normalize_name(text)
    if normalized in {"", "nan", "none", "null", "<na>", "-1"}:
        return {"kind": "missing", "text": text}
    if normalized in {"la boundary", "local authority boundary", "borough boundary"}:
        return {"kind": "local_authority_boundary", "text": text}
    match = re.fullmatch(r"lat(?:itude)?\s*:?\s*(-?\d+(?:\.\d+)?)\s*[,;]?\s*lon(?:g|gitude)?\s*:?\s*(-?\d+(?:\.\d+)?)", normalized)
    if match:
        latitude, longitude = map(float, match.groups())
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            return {"kind": "invalid_explicit_coordinates", "text": text}
        return {"kind": "explicit_coordinates", "text": text, "latitude": latitude, "longitude": longitude}
    junction = re.fullmatch(r"(M\d+|A\d+\(M\))\s+J(?:UNCTION)?\s*(\d+[A-Z]?)", text.upper())
    if junction:
        return {"kind": "motorway_junction", "text": text, "motorway_ref": junction.group(1), "junction_ref": junction.group(2)}
    if re.fullmatch(r"\d+[A-Za-z]?", text):
        refs = load_script("18_audit_aadf_road_corridors").road_refs(road_name)
        motorway = sorted(ref for ref in refs if ref.startswith("M") or ref.endswith("(M)"))
        return {"kind": "numeric_junction_with_motorway_context" if len(motorway) == 1 else "numeric_junction_context_unresolved",
                "text": text, "motorway_ref": motorway[0] if len(motorway) == 1 else None, "junction_ref": text.upper()}
    refs = load_script("18_audit_aadf_road_corridors").road_refs(text)
    if refs:
        return {"kind": "road_reference", "text": text, "road_refs": sorted(refs)}
    if re.match(r"^(?:lat(?:itude)?|lon(?:g|gitude)?)\s*[:=]", normalized):
        return {"kind": "unparsed_coordinate_text", "text": text}
    return {"kind": "street_name", "text": text, "normalized_name": normalized}


def raw_node_witnesses(info, target_refs, node_ids, ways, node_tags):
    refs = load_script("18_audit_aadf_road_corridors").road_refs
    by_node = defaultdict(list)
    for way in ways.values():
        for node_id in set(way["node_refs"]) & set(node_ids):
            by_node[node_id].append(way)
    matches = []
    for node_id in sorted(node_ids):
        incident = by_node[node_id]
        all_refs = {ref for way in incident for ref in refs(way["tags"].get("ref"))}
        if info["kind"] in {"motorway_junction", "numeric_junction_with_motorway_context"}:
            tags = node_tags.get(node_id, {})
            if (tags.get("highway") == "motorway_junction" and str(tags.get("ref", "")).upper() == info["junction_ref"]
                    and info["motorway_ref"] in all_refs):
                matches.append({"osm_node_id": node_id, "evidence_type": "raw_motorway_junction_node", "source_way_ids_json": json.dumps(sorted(w["way_id"] for w in incident))})
        elif not target_refs & all_refs:
            continue
        elif info["kind"] == "street_name":
            named = []
            for way in incident:
                if refs(way["tags"].get("ref")) & target_refs:
                    continue  # A target road's own name is not evidence of a distinct crossing road.
                names = [name for field in ["name", "official_name", "alt_name", "name:en"]
                         for name in way["tags"].get(field, "").split(";") if name.strip()]
                if any(normalize_name(name) == info["normalized_name"] for name in names):
                    named.append(way["way_id"])
            if named:
                matches.append({"osm_node_id": node_id, "evidence_type": "exact_raw_street_name_at_target_road_node", "source_way_ids_json": json.dumps(sorted(named))})
        elif info["kind"] == "road_reference":
            cross = set(info["road_refs"]) - target_refs
            if cross & all_refs:
                matches.append({"osm_node_id": node_id, "evidence_type": "raw_cross_road_reference_at_target_road_node", "source_way_ids_json": json.dumps(sorted(w["way_id"] for w in incident if refs(w["tags"].get("ref")) & cross))})
    return matches


def path_endpoint_window(geometry, side, distance):
    # Candidate MultiLineString parts are ordered and oriented; trim by actual accumulated length.
    from shapely.ops import substring
    parts = list(geometry.geoms) if geometry.geom_type == "MultiLineString" else [geometry]
    if side == "source_last":
        parts = [shapely.reverse(part) for part in reversed(parts)]
    retained, remaining = [], distance
    for part in parts:
        if remaining <= 0:
            break
        retained.append(substring(part, 0, min(part.length, remaining)))
        remaining -= part.length
    return shapely.union_all(retained)


def main():
    config = json.loads((ROOT / "configs/risk/endpoint_descriptor_audit.json").read_text(encoding="utf-8"))
    router, builder = load_script("24_reconstruct_major_road_routes"), load_script("09_build_road_units")
    previous = ROOT / "data/processed/via_way_endpoint_audit_v1"
    previous_audit = json.loads((previous / "audit.json").read_text(encoding="utf-8"))
    source_audit = json.loads((ROOT / "data/processed/route_source_evidence_v1/audit.json").read_text(encoding="utf-8"))
    edge_path = ROOT / "data/processed/osm_20250101/road_edges.parquet"
    if router.file_sha256(edge_path) != source_audit["osm_edges_sha256"]:
        raise ValueError("OSM source changed")
    physical = builder.physical_roads(gpd.read_parquet(edge_path))
    nodes = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_nodes.parquet")
    districts_path = ROOT / "data/processed/london_lad_dec2024_bfe.parquet"
    districts = gpd.read_parquet(districts_path)
    if districts.crs.to_epsg() != 27700:
        raise ValueError("Administrative boundaries must use metre CRS")
    boundary = shapely.union_all(districts.geometry.boundary.array)
    target_nodes, endpoint_tables, point_tables, focused_tables, input_hashes = set(), {}, {}, {}, {}
    for year in config["years"]:
        points_path = ROOT / f"data/processed/major_roads_v1/annual_point_link_audit_{year}.parquet"
        endpoints_path = ROOT / f"data/processed/major_roads_v1/official_link_endpoints_{year}.parquet"
        if router.file_sha256(points_path) != source_audit["input_sha256"][str(year)]["annual_points"] or router.file_sha256(endpoints_path) != source_audit["input_sha256"][str(year)]["official_endpoints"]:
            raise ValueError("Official point or endpoint evidence changed")
        teams_path = previous / f"team_link_review_{year}.parquet"
        focused = pd.read_parquet(teams_path)
        points, endpoints = gpd.read_parquet(points_path), gpd.read_parquet(endpoints_path)
        selected = endpoints.loc[endpoints.count_point_id.isin(focused.count_point_id)].copy()
        _pi, ni = nodes.sindex.query(selected.geometry, predicate="dwithin", distance=config["endpoint_distance_m"])
        target_nodes.update(int(nodes.index[index]) for index in ni)
        endpoint_tables[year], point_tables[year], focused_tables[year] = selected, points, focused
        input_hashes[str(year)] = {"annual_points": router.file_sha256(points_path), "endpoints": router.file_sha256(endpoints_path), "team_review": router.file_sha256(teams_path)}
    incident_edges = physical.loc[physical.u.isin(target_nodes) | physical.v.isin(target_nodes)]
    way_ids = {int(value) for row in incident_edges.itertuples() for value in builder.tag_values(row.osmid)}
    manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    pbf_path = ROOT / manifest["file"]
    if router.file_sha256(pbf_path) != manifest["sha256"] or manifest["sha256"] != previous_audit["pbf_sha256"]:
        raise ValueError("Original PBF provenance mismatch")
    buffer = pbf_path.read_bytes()
    print(f"[端点含义] 原始way {len(way_ids)}个，附近真实节点{len(target_nodes)}个", flush=True)
    ways = load_script("33_audit_via_way_and_endpoint_witnesses").read_member_ways(buffer, way_ids)
    node_tags = {}
    processor = osmium.FileProcessor(osmium.io.FileBuffer(buffer, "pbf"), entities=osmium.osm.NODE)
    processor.with_filter(osmium.filter.IdFilter(target_nodes))
    for node in processor:
        node_tags[int(node.id)] = dict(node.tags)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "raw_endpoint_way_node_tags.json").write_text(json.dumps({
        "pbf_sha256": manifest["sha256"], "requested_way_ids": sorted(way_ids), "ways": [ways[key] for key in sorted(ways)],
        "requested_node_ids": sorted(target_nodes), "node_tags": [{"node_id": key, "tags": value} for key, value in sorted(node_tags.items())]},
        ensure_ascii=False, indent=2), encoding="utf-8")
    projection = Transformer.from_crs(4326, 27700, always_xy=True)
    refiner = load_script("33_audit_via_way_and_endpoint_witnesses")
    summaries = []
    parse_refs = load_script("18_audit_aadf_road_corridors").road_refs
    for year in config["years"]:
        points = point_tables[year]
        classified = []
        for point in points.loc[points.official_id_link_found].itertuples():
            for label, text in [("named_start", point.start_junction_road_name), ("named_end", point.end_junction_road_name)]:
                classified.append({"count_point_id": point.count_point_id, "year": year, "expected_label": label,
                                   **descriptor(text, point.road_name)})
        # Heterogeneous descriptors are retained verbatim as JSON plus a stable class column.
        classes = pd.DataFrame({"count_point_id": row["count_point_id"], "year": year, "expected_label": row["expected_label"],
                                "kind": row["kind"], "original_text": row["text"], "parsed_json": json.dumps(row, ensure_ascii=False)} for row in classified)
        classes.to_parquet(OUT / f"all_major_link_descriptor_classes_{year}.parquet", index=False)
        selected = endpoint_tables[year]
        points_lookup = points.set_index("count_point_id")
        nearby = {}
        for row in selected.itertuples():
            indexes = nodes.sindex.query(row.geometry, predicate="dwithin", distance=config["endpoint_distance_m"])
            nearby[(row.count_point_id, row.source_endpoint)] = {int(nodes.index[index]) for index in indexes}
        evidence_rows, node_rows = [], []
        for row in selected.itertuples():
            point = points_lookup.loc[row.count_point_id]
            for label, text in [("named_start", point.start_junction_road_name), ("named_end", point.end_junction_road_name)]:
                info = descriptor(text, point.road_name)
                evidence = {"count_point_id": row.count_point_id, "year": year, "source_endpoint": row.source_endpoint,
                            "expected_label": label, "descriptor_kind": info["kind"], "original_text": str(text),
                            "evidence_found": False, "endpoint_finalized": False, "boundary_temporally_validated": False}
                if info["kind"] == "local_authority_boundary":
                    distance = float(row.geometry.distance(boundary))
                    evidence.update({"evidence_distance_m": distance, "evidence_found": distance <= config["endpoint_distance_m"],
                                     "evidence_type": "official_dec2024_district_boundary"})
                elif info["kind"] == "explicit_coordinates":
                    coordinate = Point(*projection.transform(info["longitude"], info["latitude"]))
                    distance = float(row.geometry.distance(coordinate))
                    evidence.update({"evidence_distance_m": distance, "evidence_found": distance <= config["endpoint_distance_m"],
                                     "evidence_type": "explicit_coordinate_in_original_dft_text", "stated_latitude": info["latitude"], "stated_longitude": info["longitude"]})
                else:
                    matches = raw_node_witnesses(info, parse_refs(point.road_name), nearby[(row.count_point_id, row.source_endpoint)], ways, node_tags)
                    evidence.update({"evidence_found": bool(matches), "witness_count": len(matches), "evidence_type": "original_tags_at_same_osm_node"})
                    for match in matches:
                        node_rows.append({"count_point_id": row.count_point_id, "year": year, "source_endpoint": row.source_endpoint,
                                          "expected_label": label, "descriptor_kind": info["kind"], **match})
                evidence_rows.append(evidence)
        evidence = pd.DataFrame(evidence_rows)
        witnesses = pd.DataFrame(node_rows, columns=["count_point_id", "year", "source_endpoint", "expected_label", "descriptor_kind",
                                                    "osm_node_id", "evidence_type", "source_way_ids_json"])
        evidence.to_parquet(OUT / f"focused_endpoint_descriptor_evidence_{year}.parquet", index=False)
        evidence.to_csv(OUT / f"focused_endpoint_descriptor_evidence_{year}.csv", index=False, encoding="utf-8-sig")
        witnesses.to_parquet(OUT / f"original_tag_witness_nodes_{year}.parquet", index=False)
        route_path = ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_routes_{year}.parquet"
        if router.file_sha256(route_path) != previous_audit["input_sha256"][str(year)]["routes"]:
            raise ValueError("Experimental candidates changed")
        routes = gpd.read_parquet(route_path)
        refined = pd.read_parquet(previous / f"route_refined_findings_{year}.parquet")
        route_intervals = pd.read_parquet(ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet")
        interval_path = ROOT / f"data/processed/short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet"
        trace_path = ROOT / "data/processed/experimental_turn_audit_v1/physical_raw_trace_audit.parquet"
        if router.file_sha256(interval_path) != previous_audit["input_sha256"][str(year)]["intervals"] or router.file_sha256(trace_path) != previous_audit["physical_trace_sha256"]:
            raise ValueError("Raw source intervals or node traces changed")
        input_hashes[str(year)].update({"experimental_routes": router.file_sha256(route_path),
                                       "experimental_intervals": router.file_sha256(interval_path),
                                       "refined_findings": router.file_sha256(previous / f"route_refined_findings_{year}.parquet")})
        trace_frame = pd.read_parquet(trace_path)
        traces = {r.physical_edge_id: json.loads(r.segments_json) for r in trace_frame.itertuples()}
        witness_by_link = {key: group for key, group in witnesses.groupby("count_point_id")}
        interval_by_route = {key: group for key, group in route_intervals.groupby("route_id")}
        route_by_id = routes.set_index("route_id")
        evidence_by_key = {(r.count_point_id, r.source_endpoint, r.expected_label): r for r in evidence.itertuples()}
        descriptor_rows = {row.count_point_id: row for row in points.itertuples()}
        route_rows = []
        for row in refined.itertuples():
            route, point = route_by_id.loc[row.route_id], descriptor_rows[row.count_point_id]
            reached, total_length = refiner.reached_node_measures(interval_by_route[row.route_id], traces, .00001)
            found = {}
            for side in ["source_first", "source_last"]:
                window = path_endpoint_window(route.geometry, side, config["endpoint_distance_m"])
                for label, text in [("named_start", point.start_junction_road_name), ("named_end", point.end_junction_road_name)]:
                    item = evidence_by_key[(row.count_point_id, side, label)]
                    if not item.evidence_found:
                        found[(side, label)] = False
                    elif item.descriptor_kind == "local_authority_boundary":
                        found[(side, label)] = window.intersects(boundary)
                    elif item.descriptor_kind == "explicit_coordinates":
                        # Positional agreement only; no junction identity inferred from coordinate text.
                        stated = Point(*projection.transform(item.stated_longitude, item.stated_latitude))
                        actual = shapely.get_point(next(iter(route.geometry.geoms)), 0) if side == "source_first" else shapely.get_point(list(route.geometry.geoms)[-1], -1)
                        found[(side, label)] = actual.distance(stated) <= config["endpoint_distance_m"]
                    else:
                        local = witness_by_link.get(row.count_point_id, witnesses.iloc[:0])
                        target = local.loc[local.source_endpoint.eq(side) & local.expected_label.eq(label)]
                        found[(side, label)] = any(
                            0 <= (position if side == "source_first" else total_length - position) <= config["endpoint_distance_m"] + .00001
                            for node_id in target.osm_node_id for position in reached.get(int(node_id), []))
            direct = found[("source_first", "named_start")] and found[("source_last", "named_end")]
            swapped = found[("source_first", "named_end")] and found[("source_last", "named_start")]
            route_rows.append({"route_id": row.route_id, "count_point_id": row.count_point_id, "year": year,
                               "geometry_and_static_checks_no_conflict": row.candidate_passes_geometric_checks and row.combined_edge_and_static_turn_status == "no_conflict_in_supported_static_checks",
                               "source_order_descriptor_evidence": direct, "swapped_order_descriptor_evidence": swapped,
                               "both_descriptor_evidence_found": direct or swapped, "endpoint_finalized": False,
                               "historical_validity_verified": False, "baseline_candidate_promoted": False})
        route_table = pd.DataFrame(route_rows)
        route_table.to_parquet(OUT / f"experimental_route_descriptor_evidence_{year}.parquet", index=False)
        good = route_table.loc[route_table.geometry_and_static_checks_no_conflict & route_table.both_descriptor_evidence_found]
        link_rows = []
        for point_id, group in route_table.groupby("count_point_id"):
            point = points_lookup.loc[point_id]
            start_kind = descriptor(point.start_junction_road_name, point.road_name)["kind"]
            end_kind = descriptor(point.end_junction_road_name, point.road_name)["kind"]
            qualified = group.geometry_and_static_checks_no_conflict
            paired = qualified & group.both_descriptor_evidence_found
            link_rows.append({"count_point_id": point_id, "year": year, "road_name": point.road_name,
                              "start_junction_text": point.start_junction_road_name, "end_junction_text": point.end_junction_road_name,
                              "start_descriptor_kind": start_kind, "end_descriptor_kind": end_kind,
                              "qualified_candidate_count": int(qualified.sum()), "qualified_candidate_with_both_descriptor_evidence_count": int(paired.sum()),
                              "next_review_reason": "typed_endpoint_evidence_found_manual_review_open" if paired.any() else
                              "geometry_or_direction_evidence_incomplete" if not qualified.any() else "typed_endpoint_evidence_incomplete",
                              "manual_review_completed": False, "historical_validity_verified": False, "baseline_candidate_promoted": False})
        link_table = pd.DataFrame(link_rows)
        link_table.to_parquet(OUT / f"typed_endpoint_team_review_{year}.parquet", index=False)
        link_table.to_csv(OUT / f"typed_endpoint_team_review_{year}.csv", index=False, encoding="utf-8-sig")
        focus_classes = classes.loc[classes.count_point_id.isin(focused_tables[year].count_point_id)]
        summary = {"year": year, "all_major_descriptors": len(classes), "all_major_descriptor_classes": classes.kind.value_counts().to_dict(),
                   "focused_distinct_descriptors": len(focus_classes), "focused_descriptor_classes": focus_classes.kind.value_counts().to_dict(),
                   "boundary_endpoint_pair_checks_with_evidence": int((evidence.descriptor_kind.eq("local_authority_boundary") & evidence.evidence_found).sum()),
                   "exact_street_name_witness_rows": int(witnesses.descriptor_kind.eq("street_name").sum()),
                   "links_with_qualified_candidate_and_both_typed_descriptor_evidence": good.count_point_id.nunique(),
                   "qualified_link_ids": sorted(good.count_point_id.unique().tolist()), "baseline_promotions": 0}
        summaries.append(summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    audit = {"config": config, "pbf_sha256": manifest["sha256"], "previous_refined_audit_sha256": router.file_sha256(previous / "audit.json"),
             "boundary_parquet_sha256": router.file_sha256(districts_path), "input_sha256": input_hashes,
             "physical_node_parquet_sha256": router.file_sha256(ROOT / "data/processed/osm_20250101/road_nodes.parquet"),
             "physical_raw_trace_sha256": router.file_sha256(ROOT / "data/processed/experimental_turn_audit_v1/physical_raw_trace_audit.parquet"),
             "requested_source_ways": len(way_ids), "source_ways_found": len(ways), "requested_nodes": len(target_nodes), "nodes_found": len(node_tags),
             "years": summaries, "baseline_promotions": 0, "historical_validity_verified": False}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(audit)
    print("ENDPOINT DESCRIPTOR SEMANTICS AUDIT COMPLETED (evidence only)")


def write_report(audit):
    lines = ["# 端点描述含义与原始来源核查", "", "官方起终端描述可能是道路编号、街名、行政区边界、明确坐标或高速路口号。先按原文分型，再使用对应证据核查，不把LA Boundary解释成街名缺失。", ""]
    for row in audit["years"]:
        lines += [f"## {row['year']}", "", f"全体主干道路端点描述：`{json.dumps(row['all_major_descriptor_classes'], ensure_ascii=False)}`。",
                  f"25条实验链路的50个原始端点描述：`{json.dumps(row['focused_descriptor_classes'], ensure_ascii=False)}`。",
                  f"同一几何/源边方向/支持静态检查未发现冲突的候选，两端分别有对应类型证据的链路{row['links_with_qualified_candidate_and_both_typed_descriptor_evidence']}条：`{', '.join(row['qualified_link_ids'])}`。这些仍是来源证据，不是正式采纳。", ""]
    lines += ["## 证据规则与限制", "",
              "- 行政区边界：使用ONS 2024年12月伦敦33区BFE边界（含区间内部边界）。官方端点距边界≤30米，候选相应首/尾30米实际路径窗口必须与边界相交；没有穿越则保留未证实。边界年份与事故/路网年份不同，历史有效性未核验。",
              "- 明确坐标：按原文解析WGS84经纬度投影27700，检查官方端点和实际路径首/尾距所述坐标≤30米；只证实位置，不自动认定路口。",
              "- 街名：仅Unicode/大小写/空白/撇号规范化后的完整名称精确相等，允许原始name/official_name/alt_name/name:en；不作模糊匹配、缩写展开或拼写猜测。名称way与目标道路必须在同一个真实原始节点出现，节点还须在候选实际区间且沿路距端点≤30米。",
              "- 数字/高速路口：仅有明确高速道路上下文才检查原始motorway_junction节点及ref；数字本身不当作道路编号。道路编号和混合编号文字仍按精确编号原始节点证据处理，不能凭接近另一个道路认定相交。",
              "所有端点顺序、人工工程复核、完整合法性、历史可得性和暴露量赋值保持未完成。实验候选未加入正式结果；正式距离阈值仍30米。", "",
              "复现：`.venv/Scripts/python.exe scripts/35_audit_endpoint_descriptor_semantics.py`。配置 `configs/risk/endpoint_descriptor_audit.json`；产物 `data/processed/endpoint_descriptor_audit_v1/`，包括全体主干道描述分类、实验端点详细证据、原始way/node标签和逐候选两端检查。",
              "逐链路更新清单：`typed_endpoint_team_review_{year}.csv`；四类来源复核图由 `scripts/36_review_typed_endpoint_evidence.py`生成，位于 `reports/typed_endpoint_review_2025.png`。", ""]
    (ROOT / "docs/endpoint_descriptor_semantics_audit.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
