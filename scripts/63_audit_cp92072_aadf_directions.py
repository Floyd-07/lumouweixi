"""Inspect official directional AADF rows for the unadopted CP92072 candidates."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
from pyproj import Geod

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/aadf"
OUT = ROOT / "data/processed/cp92072_aadf_direction_audit_v1"
CP = "92072"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    metadata_path = RAW / "dft_countpoints_region_id_6.csv"
    annual_path = RAW / "dft_aadf_region_id_6.csv"
    directional_path = RAW / "dft_aadfbydirection_region_id_6.csv"
    source_manifest = json.loads((ROOT / "docs/external_sources_manifest.json").read_text(encoding="utf-8"))
    manifest_by_path = {row["file"]: row for row in source_manifest["files"]}
    for path in [metadata_path, annual_path, directional_path]:
        expected = manifest_by_path[str(path.relative_to(ROOT)).replace("\\", "/")]["sha256"]
        if sha256(path) != expected:
            raise ValueError(f"Official source bytes changed: {path.name}")

    metadata = pd.read_csv(metadata_path, dtype="string", keep_default_na=False)
    metadata = metadata.loc[metadata.count_point_id.eq(CP)]
    annual = pd.read_csv(annual_path, dtype="string", keep_default_na=False)
    annual = annual.loc[annual.count_point_id.eq(CP)].copy()
    directional = pd.read_csv(directional_path, dtype="string", keep_default_na=False)
    directional = directional.loc[directional.count_point_id.eq(CP)].copy()
    if len(metadata) != 1 or set(annual.year) != set(directional.year):
        raise ValueError("Count point identity or annual/directional year coverage mismatch")

    flow_col = "all_motor_vehicles"
    annual[flow_col] = pd.to_numeric(annual[flow_col], errors="raise")
    directional[flow_col] = pd.to_numeric(directional[flow_col], errors="raise")
    directional_counts = directional.groupby("year").direction_of_travel.agg(list)
    if any(sorted(values) != ["N", "S"] for values in directional_counts):
        raise ValueError("Expected one northbound and one southbound row for each year")
    grouped = directional.pivot(index="year", columns="direction_of_travel", values=flow_col)
    annual_flows = annual.set_index("year")[flow_col]
    results = pd.DataFrame({"annual_all_motor_vehicles": annual_flows,
                            "northbound_all_motor_vehicles": grouped["N"],
                            "southbound_all_motor_vehicles": grouped["S"]})
    results["direction_sum"] = results.northbound_all_motor_vehicles + results.southbound_all_motor_vehicles
    results["difference_from_annual"] = results.direction_sum - results.annual_all_motor_vehicles
    results["within_two_vehicles_rounding"] = results.difference_from_annual.abs().le(2)
    methods = annual.set_index("year")[["estimation_method", "estimation_method_detailed"]]
    results = results.join(methods).reset_index().rename(columns={"index": "year"})
    results["count_point_id"] = CP
    results["direction_rows"] = "N,S"
    results["orientation_to_DfT_start_end_coordinate_order"] = "not established by source metadata"
    results["reverse_only_candidate_adopted"] = False

    meta = metadata.iloc[0]
    start_lat, start_lon = 51.5111, 0.0686
    end_lat, end_lon = 51.5204, 0.0588
    azimuth, _, distance_m = Geod(ellps="WGS84").inv(start_lon, start_lat, end_lon, end_lat)
    audit = {
        "count_point_id": CP, "road_name": meta.road_name,
        "years_with_annual_and_directional_rows": sorted(results.year.astype(int).tolist()),
        "direction_categories": sorted(directional.direction_of_travel.unique().tolist()),
        "one_n_and_one_s_row_per_year": True,
        "all_direction_sums_within_two_vehicles": bool(results.within_two_vehicles_rounding.all()),
        "exact_sum_year_count": int(results.difference_from_annual.eq(0).sum()),
        "one_vehicle_difference_years": results.loc[results.difference_from_annual.abs().eq(1), "year"].astype(int).tolist(),
        "directions_identify_DfT_start_or_end_endpoint": False,
        "start_end_coordinate_geodesic_distance_m": distance_m,
        "bearing_from_start_coordinate_to_end_coordinate_degrees": azimuth % 360,
        "no_traffic_value_assigned_to_candidate_routes": True,
        "candidate_formal_promotions": 0,
        "input_sha256": {str(path.relative_to(ROOT)): sha256(path)
                         for path in [metadata_path, annual_path, directional_path,
                                      ROOT / "docs/external_sources_manifest.json",
                                      ROOT / "data/processed/cp92072_expanded_search_v1/audit.json"]},
    }
    OUT.mkdir(parents=True, exist_ok=True)
    results.to_csv(OUT / "annual_directional_flows.csv", index=False, encoding="utf-8-sig")
    reread = pd.read_csv(OUT / "annual_directional_flows.csv")
    if len(reread) != len(results) or not reread.within_two_vehicles_rounding.all():
        raise ValueError("Annual flow reconciliation readback failed")
    audit["rows"] = len(reread)
    audit["output_sha256"] = sha256(OUT / "annual_directional_flows.csv")
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(results.to_string(index=False))
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    print(f"CP92072 AADF DIRECTION AUDIT COMPLETED: {OUT}")


if __name__ == "__main__":
    main()
