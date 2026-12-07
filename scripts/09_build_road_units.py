"""拓扑约束的道路单元原型：固定快照、稳定编号、完整几何来源与拓扑邻接。"""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path

import geopandas as gpd
import networkx as nx
import pandas as pd
import shapely
from shapely.geometry import LineString, Point
from shapely.ops import substring

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/road_units_v1"


def stable_id(prefix, value):
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return prefix + hashlib.sha256(text.encode()).hexdigest()[:24]


def tag_values(value):
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return []
    if isinstance(value, (list, tuple)):
        return sorted({v for item in value for v in tag_values(item)})
    text = str(value).strip()
    if text.lower() in {"", "nan", "none", "null", "<na>"}:
        return []
    if text.startswith("["):
        return tag_values(json.loads(text))
    return [text]


def directed_road_sources(edges):
    """Assign the same stable physical identity while retaining every directed source edge."""
    frame = edges.reset_index().copy()
    if frame.crs.to_epsg() != 27700:
        raise ValueError("Road edges must use EPSG:27700")
    normal = shapely.to_wkb(shapely.normalize(frame.geometry.array), hex=True)
    identities = []
    for row, geometry in zip(frame.itertuples(index=False), normal):
        identities.append(stable_id("e_", [sorted([int(row.u), int(row.v)]),
                          tag_values(row.osmid), tag_values(getattr(row, "bridge", None)),
                          tag_values(getattr(row, "tunnel", None)), geometry]))
    frame["physical_edge_id"] = identities
    # Keep provenance and orientation from the deterministically first directed representative.
    frame = frame.sort_values(["physical_edge_id", "u", "v", "key"], kind="stable")
    return frame.reset_index(drop=True)


def physical_roads(edges):
    return directed_road_sources(edges).drop_duplicates("physical_edge_id").reset_index(drop=True)


def build_units(nodes, edges, config, snapshot_sha):
    if nodes.crs.to_epsg() != 27700 or edges.crs.to_epsg() != 27700:
        raise ValueError("Road units require EPSG:27700 metre coordinates")
    roads = physical_roads(edges)
    road_rows = {row.physical_edge_id: row for row in roads.itertuples(index=False)}
    coordinates = {int(n): geometry for n, geometry in nodes.geometry.items()}
    graph = nx.MultiGraph()
    adjacency = defaultdict(list)
    for row in road_rows.values():
        u, v = int(row.u), int(row.v)
        graph.add_edge(u, v, key=row.physical_edge_id)
        adjacency[u].append((row.physical_edge_id, v))
        adjacency[v].append((row.physical_edge_id, u))
    intersections = {int(n) for n in graph if int(nodes.loc[n, "street_count"]) >= 3}
    merge = nx.Graph()
    merge.add_nodes_from(sorted(intersections))
    for row in road_rows.values():
        u, v = int(row.u), int(row.v)
        if u in intersections and v in intersections and u != v:
            threshold = config["intersection_merge_distance_m"]
            if row.geometry.length < threshold and coordinates[u].distance(coordinates[v]) < threshold:
                merge.add_edge(u, v)

    version = stable_id("units_", [snapshot_sha, config])
    cluster_for_node = {}
    records = {}
    cluster_geometries = {}
    cluster_info = []
    radius = config["intersection_radius_m"]
    for component in nx.connected_components(merge):
        members = sorted(component)
        unit_id = stable_id("j_", [version, members])
        member_points = [coordinates[n] for n in members]
        centre = shapely.MultiPoint(member_points).centroid
        geometry = shapely.union_all([point.buffer(radius) for point in member_points])
        span = max((centre.distance(point) for point in member_points), default=0) * 2
        for node in members:
            cluster_for_node[node] = unit_id
        record = {
            "unit_id": unit_id, "unit_type": "intersection", "length_m": 0.0,
            "reference_x": centre.x, "reference_y": centre.y,
            "node_ids_json": json.dumps(members), "source_path_id": None,
            "start_anchor": unit_id, "end_anchor": unit_id,
            "short_unabsorbed": False, "cluster_span_upper_bound_m": span,
            "signal_control_observed": any(
                "traffic_signals" in tag_values(nodes.loc[n].get("highway")) for n in members
            ),
            "absorbed_length_m": 0.0,
        }
        records[unit_id] = record
        cluster_geometries[unit_id] = [geometry]
        cluster_info.append({"unit_id": unit_id, "member_count": len(members),
                             "span_upper_bound_m": span})

    anchors = {node for node in graph if graph.degree(node) != 2 or node in intersections}
    visited = set()
    paths = []

    def walk(start, first_edge):
        current, edge_id = start, first_edge
        sequence, node_sequence, coords = [], [start], []
        while edge_id not in visited:
            visited.add(edge_id)
            row = road_rows[edge_id]
            other = int(row.v) if int(row.u) == current else int(row.u)
            segment_coords = list(row.geometry.coords)
            start_point = coordinates[current]
            if Point(segment_coords[-1]).distance(start_point) < Point(segment_coords[0]).distance(start_point):
                segment_coords.reverse()
            if coords and Point(coords[-1]).distance(Point(segment_coords[0])) > 0.01:
                raise AssertionError("Source road geometries do not meet at a shared endpoint")
            coords.extend(segment_coords if not coords else segment_coords[1:])
            sequence.append(edge_id)
            current = other
            node_sequence.append(current)
            if current in anchors:
                break
            remaining = sorted({item for item, _ in adjacency[current] if item not in visited})
            if not remaining:
                break
            if len(remaining) != 1:
                raise AssertionError("A non-anchor path contains a branching node")
            edge_id = remaining[0]
        path_id = stable_id("p_", [version, sorted(sequence)])
        return {"path_id": path_id, "edge_ids": sequence, "nodes": node_sequence,
                "geometry": LineString(coords), "u": start, "v": current}

    for node in sorted(anchors):
        for edge_id, _ in sorted(adjacency[node]):
            if edge_id not in visited:
                paths.append(walk(node, edge_id))
    # Ring-only components have no anchor. Start them deterministically and retain the loop.
    for edge_id in sorted(road_rows):
        if edge_id not in visited:
            row = road_rows[edge_id]
            paths.append(walk(min(int(row.u), int(row.v)), edge_id))
    if len(visited) != len(roads):
        raise AssertionError("Some physical source edges were lost")

    lineage, links = [], []
    absorbed_anchor_members = defaultdict(set)
    source_total = sum(row.geometry.length for row in road_rows.values())
    zero_paths = 0
    for path in paths:
        geometry, length = path["geometry"], path["geometry"].length
        endpoint_intersections = sorted({cluster_for_node[n] for n in [path["u"], path["v"]]
                                         if n in cluster_for_node})
        source_tags = [road_rows[edge] for edge in path["edge_ids"]]
        highway = sorted({value for row in source_tags for value in tag_values(row.highway)})
        osmid = sorted({value for row in source_tags for value in tag_values(row.osmid)})
        short = length < config["short_segment_threshold_m"]
        absorb = bool(endpoint_intersections) and short
        if length <= 0:
            zero_paths += 1
        pieces = []
        if absorb:
            centre = geometry.interpolate(0.5, normalized=True)
            unit_id = min(endpoint_intersections,
                          key=lambda item: (centre.distance(Point(records[item]["reference_x"],
                                                                   records[item]["reference_y"])), item))
            cluster_geometries[unit_id].append(geometry)
            records[unit_id]["absorbed_length_m"] += length
            for node in [path["u"], path["v"]]:
                absorbed_anchor_members[cluster_for_node.get(node, f"n_{node}")].add(unit_id)
            pieces.append((unit_id, 0.0, length))
            for neighbor in endpoint_intersections:
                if neighbor != unit_id:
                    links.append((unit_id, neighbor))
        else:
            count = max(1, math.ceil(length / config["target_segment_m"])) if length > config["split_above_m"] else 1
            for index in range(count):
                start, end = length * index / count, length * (index + 1) / count
                piece = substring(geometry, start, end) if length > 0 else geometry
                unit_id = stable_id("s_", [path["path_id"], index, count])
                start_anchor = cluster_for_node.get(path["u"], f"n_{path['u']}") if index == 0 else f"{path['path_id']}_split_{index}"
                end_anchor = cluster_for_node.get(path["v"], f"n_{path['v']}") if index == count - 1 else f"{path['path_id']}_split_{index + 1}"
                centre = piece.interpolate(0.5, normalized=True)
                records[unit_id] = {
                    "unit_id": unit_id, "unit_type": "segment", "length_m": piece.length,
                    "reference_x": centre.x, "reference_y": centre.y,
                    "node_ids_json": json.dumps(path["nodes"]),
                    "source_path_id": path["path_id"], "start_anchor": start_anchor,
                    "end_anchor": end_anchor, "short_unabsorbed": short,
                    "cluster_span_upper_bound_m": 0.0,
                    "signal_control_observed": any("traffic_signals" in tag_values(
                        nodes.loc[n].get("highway")) for n in path["nodes"]),
                    "absorbed_length_m": 0.0, "geometry": piece,
                    "highway_tags_json": json.dumps(highway), "osmid_tags_json": json.dumps(osmid),
                }
                pieces.append((unit_id, start, end))
        offset = 0.0
        for edge_id in path["edge_ids"]:
            edge_length = road_rows[edge_id].geometry.length
            for unit_id, start, end in pieces:
                overlap = max(0.0, min(offset + edge_length, end) - max(offset, start))
                if overlap > 0 or (length == 0 and unit_id == pieces[0][0]):
                    lineage.append({"physical_edge_id": edge_id, "unit_id": unit_id,
                                    "source_path_id": path["path_id"], "allocated_length_m": overlap,
                                    "absorbed_into_intersection": absorb})
            offset += edge_length

    for unit_id, geometries in cluster_geometries.items():
        records[unit_id]["geometry"] = shapely.union_all(geometries)
    units = gpd.GeoDataFrame(list(records.values()), geometry="geometry", crs=27700)
    units = units.sort_values("unit_id").reset_index(drop=True)
    anchor_units = defaultdict(set)
    for anchor, ids in absorbed_anchor_members.items():
        anchor_units[anchor].update(ids)
    for row in units.itertuples(index=False):
        anchor_units[row.start_anchor].add(row.unit_id)
        anchor_units[row.end_anchor].add(row.unit_id)
    for anchor, ids in anchor_units.items():
        if anchor in records:
            ids.add(anchor)
        ordered = sorted(ids)
        for i, first in enumerate(ordered):
            for second in ordered[i + 1:]:
                links.append((first, second))
    link_frame = pd.DataFrame(sorted({tuple(sorted(link)) for link in links if link[0] != link[1]}),
                              columns=["unit_id_a", "unit_id_b"])
    lineage_frame = pd.DataFrame(lineage)
    if abs(lineage_frame["allocated_length_m"].sum() - source_total) > max(0.01, source_total * 1e-8):
        raise AssertionError("Source road length was lost or double counted in lineage")
    if not units["unit_id"].is_unique or units.geometry.isna().any() or not units.geometry.is_valid.all():
        raise AssertionError("Invalid road unit identifiers or geometry")
    summary = {
        "version": version, "config": config, "snapshot_sha256": snapshot_sha,
        "physical_edges": len(roads), "topological_paths": len(paths), "units": len(units),
        "intersections": int(units["unit_type"].eq("intersection").sum()),
        "segments": int(units["unit_type"].eq("segment").sum()),
        "absorbed_source_length_m": float(units["absorbed_length_m"].sum()),
        "source_length_m": source_total,
        "allocated_length_m": float(lineage_frame["allocated_length_m"].sum()),
        "short_unabsorbed_segments": int(units["short_unabsorbed"].sum()),
        "zero_length_source_paths": zero_paths,
        "adjacent_pairs": len(link_frame),
        "merged_intersection_clusters": sum(row["member_count"] > 1 for row in cluster_info),
        "cluster_span_over_merge_threshold": sum(row["span_upper_bound_m"] > config["intersection_merge_distance_m"]
                                                  for row in cluster_info),
        "status": config["status"],
        "boundary_clip_completed": False,
        "notes": ["Connectivity-constrained prototype; nearby disconnected overpass nodes are not merged.",
                  "Intersection buffers may overlap other levels; matching retains ambiguity flags.",
                  "Source OSM attributes are authoritative in original GraphML; partial tags on units are not model features yet.",
                  "Short paths not incident to an intersection are retained and flagged.",
                  "Merge clusters are transitive; wide clusters require review."],
    }
    return units, lineage_frame, link_frame, summary


def main():
    config = json.loads((ROOT / "configs/risk/road_units.json").read_text(encoding="utf-8"))
    manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    print("[道路单元] 读取道路图、构建拓扑约束单元", flush=True)
    source = ROOT / "data/processed/osm_20250101"
    units, lineage, adjacency, summary = build_units(gpd.read_parquet(source / "road_nodes.parquet"),
                                                    gpd.read_parquet(source / "road_edges.parquet"),
                                                    config, manifest["sha256"])
    OUT.mkdir(parents=True, exist_ok=True)
    units.to_parquet(OUT / "road_units.parquet", index=False)
    lineage.to_parquet(OUT / "source_edge_allocation.parquet", index=False)
    adjacency.to_parquet(OUT / "adjacency.parquet", index=False)
    (OUT / "audit.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    readback = gpd.read_parquet(OUT / "road_units.parquet")
    if readback["unit_id"].tolist() != units["unit_id"].tolist() or readback.crs.to_epsg() != 27700:
        raise AssertionError("Road unit roundtrip mismatch")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    print("ROAD UNIT PROTOTYPE COMPLETED")


if __name__ == "__main__":
    main()
