"""Replay the original OSM tags behind direction-incompatible A402/A2043 candidates."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from collections import Counter
from pathlib import Path

import geopandas as gpd
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/processed"
OUT = DATA / "direction_conflict_source_audit_v1"
CASES = {"37103": "A402", "38364": "A2043"}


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


def way_direction_class(tags: dict[str, str]) -> str:
    value = tags.get("oneway", "").strip().lower()
    if value in {"yes", "1", "true"}:
        return "explicit_oneway_forward"
    if value == "-1":
        return "explicit_oneway_reverse"
    if value in {"no", "0", "false"}:
        return "explicit_bidirectional"
    if tags.get("junction") in {"roundabout", "circular"}:
        return "implicit_oneway_roundabout"
    if tags.get("highway") in {"motorway", "motorway_link"}:
        return "implicit_oneway_motorway"
    return "no_explicit_oneway_tag"


def main() -> None:
    manifest = json.loads((ROOT / "docs/osm_snapshot_manifest.json").read_text(encoding="utf-8"))
    pbf = ROOT / manifest["file"]
    pbf_hash = sha256(pbf)
    if pbf_hash != manifest["sha256"]:
        raise ValueError("Fixed OSM PBF checksum differs from manifest")

    builder = load_script("09_build_road_units")
    turn_audit = load_script("31_audit_experimental_turn_restrictions")
    edge_path = DATA / "osm_20250101/road_edges.parquet"
    if sha256(edge_path) != json.loads((DATA / "route_source_evidence_v1/audit.json").read_text(encoding="utf-8"))["osm_edges_sha256"]:
        raise ValueError("Road edge graph differs from the source-evidence audit")
    directed = builder.directed_road_sources(gpd.read_parquet(edge_path))
    physical = directed.drop_duplicates("physical_edge_id").reset_index(drop=True)
    direction_flags = load_script("26_diagnose_major_road_routes").direction_evidence(directed, physical)

    intervals_by_year: dict[tuple[int, str], pd.DataFrame] = {}
    source_way_ids: set[int] = set()
    candidate_inputs: dict[str, str] = {}
    for year in [2024, 2025]:
        route_path = DATA / f"short_roundabout_experiment_v1/experimental_routes_{year}.parquet"
        interval_path = DATA / f"short_roundabout_experiment_v1/experimental_source_intervals_{year}.parquet"
        candidate_inputs[str(year)] = {"routes": sha256(route_path), "source_intervals": sha256(interval_path)}
        routes = gpd.read_parquet(route_path)
        intervals = pd.read_parquet(interval_path)
        for cp in CASES:
            selected = routes.loc[routes.count_point_id.astype(str).eq(cp)]
            if len(selected) != 12:
                raise ValueError(f"Unexpected candidate count for {year}/{cp}")
            pieces = intervals.loc[intervals.route_id.isin(selected.route_id)]
            intervals_by_year[(year, cp)] = pieces
            for edge_id in pieces.physical_edge_id.unique():
                edge = physical.loc[physical.physical_edge_id.eq(edge_id)]
                if len(edge) != 1:
                    raise ValueError(f"Physical edge not uniquely found: {edge_id}")
                source_way_ids.update(int(value) for value in builder.tag_values(edge.iloc[0].osmid))

    original = turn_audit.OriginalWaysAndRestrictions(source_way_ids)
    original.apply_buffer(pbf.read_bytes(), "pbf", locations=False)
    missing = source_way_ids - set(original.ways)
    if missing:
        raise ValueError(f"Original OSM ways missing from fixed PBF: {sorted(missing)[:10]}")
    way_data = original.ways

    detailed_rows, summary_rows = [], []
    edge_lookup = physical.set_index("physical_edge_id")
    for (year, cp), parts in intervals_by_year.items():
        class_counts: Counter[str] = Counter()
        route_classes: dict[str, set[str]] = {}
        for part in parts.itertuples(index=False):
            direction = direction_flags[part.physical_edge_id]
            follows_geometry = part.to_m > part.from_m
            supports_source = direction["forward" if follows_geometry else "reverse"]
            supports_reverse = direction["reverse" if follows_geometry else "forward"]
            status = "both_directions" if supports_source and supports_reverse else (
                "source_order_only" if supports_source else "reverse_order_only" if supports_reverse else "neither_order")
            class_counts[status] += 1
            route_classes.setdefault(part.route_id, set()).add(status)
            edge = edge_lookup.loc[part.physical_edge_id]
            way_ids = [int(value) for value in builder.tag_values(edge.osmid)]
            if not way_ids:
                raise ValueError(f"Candidate edge has no original OSM way id: {part.physical_edge_id}")
            for way_id in way_ids:
                tags = way_data[way_id]["tags"]
                row = {
                    "year": year, "count_point_id": cp, "route_id": part.route_id,
                    "sequence": int(part.sequence), "physical_edge_id": part.physical_edge_id,
                    "from_m": float(part.from_m), "to_m": float(part.to_m),
                    "interval_direction_status": status, "way_id": way_id,
                    "oneway_tag": tags.get("oneway"), "junction_tag": tags.get("junction"),
                    "highway_tag": tags.get("highway"), "ref_tag": tags.get("ref"),
                    "name_tag": tags.get("name"), "direction_class": way_direction_class(tags),
                    "raw_way_node_count": len(way_data[way_id]["node_refs"]),
                }
                detailed_rows.append(row)
        for route_id, statuses in route_classes.items():
            if "source_order_only" in statuses and "reverse_order_only" in statuses:
                disposition = "contains_edges_forcing_both_opposite_orders"
            elif "neither_order" in statuses:
                disposition = "contains_direction_unknown_or_unrepresented_edge"
            else:
                disposition = "single_order_or_bidirectional_only"
            summary_rows.append({
                "year": year, "count_point_id": cp, "route_id": route_id,
                "route_direction_interval_statuses_json": json.dumps(sorted(statuses)),
                "route_direction_conflict_pattern": disposition,
            })
        summary_rows.append({
            "year": year, "count_point_id": cp, "route_id": "__LINK_SUMMARY__",
            "route_direction_interval_statuses_json": json.dumps(dict(class_counts), sort_keys=True),
            "route_direction_conflict_pattern": "link-level directional interval counts",
        })

    OUT.mkdir(parents=True, exist_ok=True)
    details = pd.DataFrame(detailed_rows)
    summaries = pd.DataFrame(summary_rows)
    way_summaries = (details.loc[details.interval_direction_status.ne("both_directions")]
                     .groupby(["year", "count_point_id", "way_id", "oneway_tag", "junction_tag", "highway_tag",
                               "ref_tag", "name_tag", "direction_class", "interval_direction_status"], dropna=False)
                     .agg(candidate_count=("route_id", "nunique"), interval_count=("sequence", "size"))
                     .reset_index())
    details.to_parquet(OUT / "original_way_direction_details.parquet", index=False)
    details.to_csv(OUT / "original_way_direction_details.csv", index=False, encoding="utf-8-sig")
    summaries.to_csv(OUT / "candidate_direction_summary.csv", index=False, encoding="utf-8-sig")
    way_summaries.to_csv(OUT / "oneway_source_way_summary.csv", index=False, encoding="utf-8-sig")
    check = pd.read_parquet(OUT / "original_way_direction_details.parquet")
    if len(check) != len(details) or set(check.way_id.astype(int)) != source_way_ids:
        raise ValueError("Raw way direction detail readback failed")

    audit = {
        "pbf_sha256": pbf_hash, "road_edges_sha256": sha256(edge_path),
        "candidate_audit_sha256": sha256(DATA / "short_roundabout_experiment_v1/audit.json"),
        "candidate_input_sha256": candidate_inputs,
        "source_way_count": len(source_way_ids), "source_ways_found": len(way_data),
        "source_way_detail_rows": len(details), "candidate_summary_rows": len(summaries),
        "oneway_source_way_summary_rows": len(way_summaries),
        "missing_source_ways": 0, "baseline_promotions": 0,
        "official_rule_changes": 0, "full_turn_legality_verified": False,
        "source_way_tags_unmodified": True,
        "outputs_sha256": {name: sha256(OUT / name) for name in [
            "original_way_direction_details.parquet", "original_way_direction_details.csv",
            "candidate_direction_summary.csv", "oneway_source_way_summary.csv"]},
    }
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"source ways={len(source_way_ids)}, detailed original way rows={len(details)}")
    print(summaries.loc[summaries.route_id.eq("__LINK_SUMMARY__")].to_string(index=False))
    print(way_summaries.groupby(["year", "count_point_id", "direction_class", "interval_direction_status"], dropna=False)
          .agg(ways=("way_id", "nunique"), intervals=("interval_count", "sum")).to_string())
    print(f"DIRECTION SOURCE WAY AUDIT COMPLETED: {OUT}")


if __name__ == "__main__":
    main()
