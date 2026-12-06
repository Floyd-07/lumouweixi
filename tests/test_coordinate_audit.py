"""验证损坏坐标不会静默丢行，投影单位、经纬度交叉检查和输出读回正确。"""

import importlib.util
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from pyproj import Transformer


def test_coordinate_audit_preserves_invalid_rows_and_flags_mismatch(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "coordinate_audit", root / "scripts" / "04_check_coordinates.py"
    )
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    source = tmp_path / "input.parquet"
    output = tmp_path / "points.parquet"
    gpkg = tmp_path / "points.gpkg"
    report = tmp_path / "report.json"
    lon, lat = Transformer.from_crs(27700, 4326, always_xy=True).transform(530000, 180000)
    data = pd.DataFrame({
        "collision_index": ["valid", "bad_grid", "mismatch"],
        "collision_year": ["2025"] * 3,
        "date": ["01/01/2025"] * 3,
        "time": ["12:00"] * 3,
        "collision_severity": ["3"] * 3,
        "local_authority_ons_district": ["E09000001"] * 3,
        "time_parse_failed": [False] * 3,
        "time_needs_review": [False] * 3,
        "location_easting_osgr": ["530000", "not_a_number", "530000"],
        "location_northing_osgr": ["180000", "180000", "180000"],
        "longitude": [str(lon), str(lon), str(lon + 0.01)],
        "latitude": [str(lat)] * 3,
    })
    data.to_parquet(source, index=False)
    source_before = source.read_bytes()
    for attr, value in {
        "ROOT": tmp_path, "INPUT": source, "OUTPUT_DIR": tmp_path,
        "PARQUET_OUTPUT": output, "GPKG_OUTPUT": gpkg,
        "REPORT_JSON": report, "REPORT_MD": tmp_path / "audit.md",
    }.items():
        monkeypatch.setattr(audit, attr, value)
    audit.main()

    actual = gpd.read_parquet(output)
    assert list(actual["collision_index"]) == ["valid", "bad_grid", "mismatch"]
    assert actual.crs.to_epsg() == 27700
    assert actual.geometry.iloc[0].x == 530000
    assert actual.geometry.iloc[0].y == 180000
    assert actual.geometry.isna().tolist() == [False, True, False]
    assert actual["coordinate_invalid"].tolist() == [False, True, False]
    assert actual["coordinate_inconsistent"].tolist() == [False, False, True]
    assert len(gpd.read_file(gpkg)) == 3
    result = json.loads(report.read_text(encoding="utf-8"))
    assert result["grid_invalid_rows"] == 1
    assert result["projection_inconsistency_rows"] == 1
    assert source.read_bytes() == source_before
