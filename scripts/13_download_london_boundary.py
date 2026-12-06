"""获取 ONS 2024年12月伦敦33区完整边界，保留响应原件、元数据和哈希。"""

import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import geopandas as gpd
import requests

ROOT = Path(__file__).resolve().parents[1]


def main():
    config = json.loads((ROOT / "configs/risk/london_boundary.json").read_text(encoding="utf-8"))
    target = ROOT / config["file"]
    target.parent.mkdir(parents=True, exist_ok=True)
    query = {
        "where": f"{config['code_field']} LIKE '{config['code_prefix']}%'",
        "outFields": f"{config['code_field']},{config['name_field']}",
        "returnGeometry": "true", "outSR": "4326", "f": "geojson",
        "orderByFields": config["code_field"], "resultRecordCount": 100,
    }
    manifest_path = ROOT / "docs/london_boundary_manifest.json"
    with requests.Session() as session:
        if not target.exists():
            item_url = f"https://www.arcgis.com/sharing/rest/content/items/{config['item_id']}"
            print("[ONS边界] 核对发布者和边界字段", flush=True)
            item = session.get(item_url, params={"f": "json"}, timeout=(15, 45))
            item.raise_for_status()
            item_data = item.json()
            if item_data.get("owner") != "ONSGeography_data":
                raise ValueError("Unexpected boundary publisher")
            layer = session.get(config["layer_url"], params={"f": "json"}, timeout=(15, 45))
            layer.raise_for_status()
            field_names = {field["name"] for field in layer.json().get("fields", [])}
            if config["code_field"] not in field_names or config["name_field"] not in field_names:
                raise ValueError("Boundary layer schema differs from configured fields")
            metadata = {"item": item_data, "layer": layer.json()}
            (target.parent / "ons_lad_dec2024_bfe_metadata.json").write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print("[ONS边界] 下载33个行政区完整几何", flush=True)
            response = session.get(config["layer_url"] + "/query", params=query, timeout=(15, 60))
            response.raise_for_status()
            body = response.json()
            if body.get("type") != "FeatureCollection" or len(body.get("features", [])) != 33:
                raise ValueError(f"Expected 33 London boundary features, got {str(body)[:300]}")
            if body.get("exceededTransferLimit"):
                raise ValueError("Truncated boundary response")
            partial = target.with_name(target.name + ".part")
            partial.write_bytes(response.content)
            partial.replace(target)
            resolved_url = response.url
        else:
            resolved_url = requests.Request("GET", config["layer_url"] + "/query", params=query).prepare().url
    boundaries = gpd.read_file(target)
    if len(boundaries) != config["expected_features"] or not boundaries[config["code_field"]].is_unique:
        raise ValueError("Boundary feature count or codes invalid")
    if not boundaries[config["code_field"]].str.startswith("E09").all():
        raise ValueError("Non-London district in downloaded boundary")
    if not boundaries.geometry.is_valid.all():
        raise ValueError("Official boundary includes invalid geometry; requires explicit repair audit")
    with target.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if manifest_path.exists():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        if old["sha256"] != digest:
            raise ValueError("Boundary original changed from registered checksum")
    projected = boundaries.to_crs(27700)
    output = ROOT / "data/processed/london_lad_dec2024_bfe.parquet"
    projected.to_parquet(output, index=False)
    record = {**config, "query": query, "resolved_url": resolved_url,
              "sha256": digest, "bytes": target.stat().st_size,
              "checked_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
              "features": len(boundaries), "projected_crs": "EPSG:27700",
              "area_km2": float(projected.geometry.area.sum() / 1e6),
              "availability_at_historical_origin_verified": False,
              "scope_note": "Official geographic-vintage boundary for spatial audit; publication availability at forecast origins not yet verified."}
    manifest_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(record, ensure_ascii=False, indent=2), flush=True)
    print("LONDON BOUNDARY DOWNLOAD COMPLETED")


if __name__ == "__main__":
    main()
