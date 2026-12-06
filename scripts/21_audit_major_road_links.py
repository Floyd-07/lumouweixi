"""按精确计数点ID审计官方主干道端点连线；不把直线当成真实道路。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import zipfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/processed/major_roads_v1"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def canonical_ids(values):
    numeric = pd.to_numeric(values, errors="raise")
    if numeric.isna().any() or not np.isfinite(numeric).all() or (numeric <= 0).any() or numeric.mod(1).ne(0).any():
        raise ValueError("Count point IDs must be finite positive integers")
    return numeric.astype("Int64").astype("string")


def inspect_archive(path):
    with zipfile.ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise ValueError("ZIP CRC failed")
        members = [entry.filename for entry in archive.infolist()]
        shapefiles = [name for name in members if name.lower().endswith(".shp")]
        if len(shapefiles) != 1:
            raise ValueError("Expected exactly one shapefile")
        stem = shapefiles[0][:-4]
        if not all(stem + suffix in members for suffix in [".dbf", ".shx", ".prj"]):
            raise ValueError("Incomplete shapefile archive")
    return members


def prepare_links(frame):
    if frame.crs is None or frame.crs.to_epsg() != 27700:
        raise ValueError("Official link CRS must be EPSG:27700")
    if not {"CP_Number", "RoadNumber", "geometry"} <= set(frame.columns):
        raise ValueError("Unexpected official link schema")
    result = frame.copy()
    result["count_point_id"] = canonical_ids(result.CP_Number)
    if result.count_point_id.duplicated().any():
        raise ValueError("Duplicated official link count point ID; manual review required")
    if (result.geometry.isna() | result.geometry.is_empty | ~result.geometry.is_valid |
            result.geom_type.ne("LineString") | result.length.le(0)).any():
        raise ValueError("Invalid official link geometry")
    result["source_vertex_count"] = shapely.get_num_coordinates(result.geometry)
    result["source_is_endpoint_chord"] = result.source_vertex_count.eq(2)
    result["chord_length_m"] = result.length
    result["road_geometry_validated"] = False
    return result


def join_annual_points(points, links, year, config):
    if points.crs is None or points.crs.to_epsg() != 27700:
        raise ValueError("Annual count point CRS must be EPSG:27700")
    points = points.copy()
    points["count_point_id"] = canonical_ids(points.count_point_id)
    if points.count_point_id.duplicated().any():
        raise ValueError("Duplicated annual count point ID")
    if not pd.to_numeric(points.year, errors="raise").eq(year).all():
        raise ValueError("Annual points year mismatch")
    columns = ["count_point_id", "RoadNumber", "geometry", "source_vertex_count", "source_is_endpoint_chord", "chord_length_m"]
    result = points.merge(links[columns].rename(columns={"geometry": "link_geometry"}),
                          on="count_point_id", how="left", validate="one_to_one", indicator="link_join")
    result["official_id_link_found"] = result.link_join.eq("both")
    result = result.drop(columns="link_join")
    refs = load_script("18_audit_aadf_road_corridors").road_refs
    result["road_reference_agrees"] = [bool(refs(a) & refs(b)) for a, b in zip(result.road_name, result.RoadNumber)]
    result["point_to_endpoint_chord_m"] = shapely.distance(result.geometry, result.link_geometry)
    length = pd.to_numeric(result.link_length_km, errors="coerce") * 1000
    valid_length = length.notna() & np.isfinite(length) & length.gt(0)
    result["reported_link_length_m"] = length.where(valid_length)
    result["chord_to_reported_length_ratio"] = result.chord_length_m / result.reported_link_length_m
    result["chord_point_distance_review"] = result.point_to_endpoint_chord_m.gt(config["point_link_review_distance_m"])
    result["chord_length_discrepancy_review"] = (
        result.chord_to_reported_length_ratio.sub(1).abs().gt(config["length_relative_review_threshold"]))
    result["exposure_assignment_finalized"] = False
    result["historical_publication_time_verified"] = False
    return result


def endpoints_for_links(joined):
    rows = []
    for row in joined.loc[joined.official_id_link_found].itertuples(index=False):
        for side, point in [("source_first", shapely.get_point(row.link_geometry, 0)),
                            ("source_last", shapely.get_point(row.link_geometry, -1))]:
            rows.append({"count_point_id": row.count_point_id, "year": int(row.year),
                         "source_endpoint": side, "road_name": row.road_name,
                         "endpoint_named_roads_unordered": json.dumps(
                             [str(row.start_junction_road_name), str(row.end_junction_road_name)]),
                         "endpoint_order_matches_named_junctions_verified": False,
                         "geometry": point})
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=27700)


def compare_years(previous, current):
    columns = ["count_point_id", "RoadNumber", "geometry"]
    joined = previous[columns].merge(current[columns], on="count_point_id", how="outer", suffixes=("_previous", "_current"), indicator=True)
    shared = joined._merge.eq("both")
    joined["endpoint_hausdorff_shift_m"] = shapely.hausdorff_distance(joined.geometry_previous, joined.geometry_current)
    joined["road_reference_changed"] = shared & joined.RoadNumber_previous.ne(joined.RoadNumber_current)
    # >1 cm avoids treating serialization differences as an actual layout change.
    joined["geometry_changed_above_1cm"] = shared & joined.endpoint_hausdorff_shift_m.gt(0.01)
    return pd.DataFrame(joined.drop(columns=["geometry_previous", "geometry_current"]))


def main():
    config = json.loads((ROOT / "configs/risk/major_roads.json").read_text(encoding="utf-8"))
    manifest_path = ROOT / "docs/major_roads_manifest.json"
    old = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {"files": []}
    records = {entry["year"]: entry for entry in old["files"]}
    downloader = load_script("12_download_external_sources")
    OUT.mkdir(parents=True, exist_ok=True)
    summaries, all_links = [], {}
    for source in config["sources"]:
        year = source["year"]
        print(f"[官方道路链路] {year} 来源、ID与端点审计", flush=True)
        destination = ROOT / source["file"]
        if destination.exists() and year in records:
            with destination.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != records[year]["sha256"]:
                    raise ValueError("Official ZIP differs from registered checksum")
            result = records[year]
        else:
            result = downloader.fetch_source(source)
        members = inspect_archive(destination)
        links = prepare_links(gpd.read_file(destination))
        result.update({"zip_members": members, "zip_crc_verified": True,
                       "national_link_count": len(links), "crs_epsg": 27700,
                       "license": "Open Government Licence v3.0, except where otherwise stated"})
        records[year] = result
        manifest_path.write_text(json.dumps({"files": [records[y] for y in sorted(records)]}, ensure_ascii=False, indent=2), encoding="utf-8")
        points = gpd.read_parquet(ROOT / f"data/processed/aadf_audit_v1/count_points_{year}.parquet")
        joined = join_annual_points(points, links, year, config)
        london_links = links.loc[links.count_point_id.isin(joined.count_point_id)].copy()
        london_links["source_year"] = year
        london_links.to_parquet(OUT / f"london_official_endpoint_chords_{year}.parquet", index=False)
        # GeoParquet explicitly preserves both point and chord geometry columns.
        joined["link_geometry"] = gpd.GeoSeries(joined.link_geometry, crs=27700)
        joined.to_parquet(OUT / f"annual_point_link_audit_{year}.parquet", index=False)
        endpoints = endpoints_for_links(joined)
        endpoints.to_parquet(OUT / f"official_link_endpoints_{year}.parquet", index=False)
        review = (~joined.official_id_link_found | ~joined.road_reference_agrees |
                  joined.chord_point_distance_review | joined.chord_length_discrepancy_review)
        pd.DataFrame(joined.loc[review].drop(columns=["geometry", "link_geometry"])).to_csv(
            OUT / f"review_{year}.csv", index=False, encoding="utf-8-sig")
        restored = gpd.read_parquet(OUT / f"annual_point_link_audit_{year}.parquet")
        if len(restored) != len(points) or restored.crs.to_epsg() != 27700 or restored.link_geometry.crs.to_epsg() != 27700:
            raise ValueError("Point/link GeoParquet roundtrip failed")
        major = joined.road_type.eq("Major")
        found = joined.official_id_link_found
        summary = {"year": year, "national_links": len(links), "national_two_vertex_chords": int(links.source_is_endpoint_chord.sum()),
                   "london_annual_points": len(joined), "major_annual_points": int(major.sum()),
                   "minor_annual_points": int((~major).sum()), "official_id_joined": int(found.sum()),
                   "unjoined_major_points": int((major & ~found).sum()),
                   "unjoined_minor_points": int((~major & ~found).sum()),
                   "joined_reference_disagreements": int((found & ~joined.road_reference_agrees).sum()),
                   "point_more_than_30m_from_chord": int(joined.chord_point_distance_review.sum()),
                   "chord_length_diff_more_than_10pct": int(joined.chord_length_discrepancy_review.sum()),
                   "chord_distance_median_m": float(joined.point_to_endpoint_chord_m.median()),
                   "chord_distance_max_m": float(joined.point_to_endpoint_chord_m.max()),
                   "endpoint_rows": len(endpoints), "exposure_assignment_finalized": False}
        summaries.append(summary)
        all_links[year] = london_links
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    years = sorted(all_links)
    change_summary = {}
    if len(years) == 2:
        changes = compare_years(all_links[years[0]], all_links[years[1]])
        changes.to_csv(OUT / "london_links_year_comparison.csv", index=False, encoding="utf-8-sig")
        change_summary = {"shared_ids": int(changes._merge.eq("both").sum()),
                          "only_previous": int(changes._merge.eq("left_only").sum()),
                          "only_current": int(changes._merge.eq("right_only").sum()),
                          "geometry_changed_above_1cm": int(changes.geometry_changed_above_1cm.sum()),
                          "reference_changed": int(changes.road_reference_changed.sum())}
    audit = {"config": config, "years": summaries, "year_comparison": change_summary,
             "geometry_is_real_road_alignment": False, "training_exposure_ready": False}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 官方主干道路链路与计数点审计", "", "来源为DfT官方Supporting downloads中的MRDB年度ZIP。原件不改写，GCS MD5、SHA256、ZIP CRC和GeoParquet读回均已核验。", "",
             "| 年份 | 全国链路 | 伦敦主干道点 | 精确ID对应 | 未对应主干道点 | 未对应次要道路点 | 道路编号不一致 | 点距连线>30m | 长度差>10% |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in summaries:
        lines.append(f"| {row['year']} | {row['national_links']:,} | {row['major_annual_points']:,} | {row['official_id_joined']:,} | {row['unjoined_major_points']} | {row['unjoined_minor_points']} | {row['joined_reference_disagreements']} | {row['point_more_than_30m_from_chord']} | {row['chord_length_diff_more_than_10pct']} |")
    lines += ["", "## 几何含义与限制", "", "本轮两个全国文件中的每条几何都只有两个顶点，是起终点直线连线，不是沿实际道路弯曲的中心线。点距连线或长度比差异是诊断，不直接说明官方计数点位置错误。不得据直线缓冲或最近距离给单元填交通量。",
              "已导出每条伦敦主干道链路的两个端点，作为后续在OSM拓扑中约束路径的来源。几何顶点顺序尚未证实对应表中的start/end路口名称，因此同时保留两路口名称且不擅自一一绑定。",
              "精确ID对应只证明计数点记录与官方链路记录的身份关联，不等于完整路网匹配、方向核验、桥隧层高核验或路口主次道路暴露量设定已经完成。215个次要道路点不在MRDB中，不作零交通量解释。",
              "2024/2025表示数据年份，HTTP Last-Modified是当前对象修改时间；两者均不能自动当作当年预测起点已可获得的发布日期。历史可得性未核验。保留Counted/Estimated，不进行交通量求和或填补。",
              "", f"年度对比：`{json.dumps(change_summary, ensure_ascii=False)}`。对比范围是各年伦敦年度计数点所对应的链路；不能把进出年度计数点集合直接解释成道路新建或拆除。",
              "", "## 复现与后续", "", "运行 `.venv/Scripts/python.exe scripts/21_audit_major_road_links.py`。原件 `data/raw/major_roads/`；产物 `data/processed/major_roads_v1/`；来源清单 `docs/major_roads_manifest.json`。",
              "下一步：使用官方端点、道路编号及计数点位置约束OSM候选路径，检查完整性、路口名称、方向、层高和与官方链路长度的差异，再交由交通工程口径复核。", "",
              "来源：https://roadtraffic.dft.gov.uk/downloads 。许可：Open Government Licence v3.0，除非源文件另有说明。", ""]
    (ROOT / "docs/major_road_links_audit.md").write_text("\n".join(lines), encoding="utf-8")
    print("MAJOR ROAD LINKS AUDIT COMPLETED (not exposure-ready)")


if __name__ == "__main__":
    main()
