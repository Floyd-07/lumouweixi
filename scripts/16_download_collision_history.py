"""下载官方页面列出的年度事故原件；逐年核验后登记，保留已有2025原件。"""

from __future__ import annotations

import csv
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs/collision_history_manifest.json"


def inspect_csv(path, year):
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"collision_index", "collision_year", "date", "time", "local_authority_ons_district"} <= set(reader.fieldnames or []):
            raise ValueError("Missing expected collision fields; not a valid collision CSV")
        identifiers = set()
        rows = 0
        duplicate_ids = 0
        london = 0
        for row in reader:
            if row["collision_year"] != str(year):
                raise ValueError("Unexpected year in annual collision original")
            if not row["collision_index"].strip():
                raise ValueError("Blank collision identifier")
            duplicate_ids += row["collision_index"] in identifiers
            identifiers.add(row["collision_index"])
            rows += 1
            london += row["local_authority_ons_district"].startswith("E09")
    if not rows or not london:
        raise ValueError("Empty annual file or no London records")
    return {"rows": rows, "london_rows": london, "duplicate_identifiers": duplicate_ids,
            "fields": reader.fieldnames}


def acquire_year(year, config):
    url = config["url_template"].format(year=year)
    destination = ROOT / "data/raw/stats19" / url.rsplit("/", 1)[-1]
    headers = {}
    downloaded = not destination.exists()
    if downloaded:
        partial = destination.with_name(destination.name + ".part")
        error = None
        for attempt in range(1, 4):
            try:
                print(f"[年度事故] {year} 下载 {attempt}/3", flush=True)
                with requests.get(url, stream=True, timeout=(15, 45)) as response:
                    response.raise_for_status()
                    headers = {key: response.headers.get(key) for key in ["Content-Length", "Content-Type", "Last-Modified", "ETag"]}
                    with partial.open("wb") as stream:
                        for chunk in response.iter_content(256 * 1024):
                            stream.write(chunk)
                if headers["Content-Length"] and partial.stat().st_size != int(headers["Content-Length"]):
                    raise ValueError("Annual file download size mismatch")
                details = inspect_csv(partial, year)
                partial.replace(destination)
                break
            except (requests.RequestException, OSError, ValueError) as exc:
                error = exc
        else:
            raise RuntimeError(f"Annual file {year} not acquired") from error
    else:
        details = inspect_csv(destination, year)
    with destination.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    if year == 2025:
        existing = json.loads((ROOT / "reports/stats19-source-manifest.json").read_text(encoding="utf-8"))
        original = next(row for row in existing["files"] if row["file"].endswith(destination.name))
        if sha != original["sha256"]:
            raise ValueError("2025 source differs from original registered checksum")
    return {"year": year, "file": destination.relative_to(ROOT).as_posix(), "url": url,
            "source_page": config["source_page"], "bytes": destination.stat().st_size,
            "sha256": sha, "checked_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
            "acquisition": "downloaded_and_validated" if downloaded else "existing_original_validated",
            "http_headers": headers, "csv_audit": details,
            "license": config["license"], "historical_release_time_verified": False}


def main():
    config = json.loads((ROOT / "configs/risk/collision_history.json").read_text(encoding="utf-8"))
    old = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {"files": []}
    records = {row["year"]: row for row in old["files"]}
    failures = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {pool.submit(acquire_year, year, config): year for year in config["years"]}
        for future in as_completed(futures):
            year = futures[future]
            try:
                record = future.result()
                if year in records and records[year]["sha256"] != record["sha256"]:
                    raise ValueError("Existing registered annual original changed")
                records[year] = records.get(year, record)
                MANIFEST.write_text(json.dumps({"scope": config["use"], "files": [records[y] for y in sorted(records)]},
                                              ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"[年度事故] {year}: {record['csv_audit']['rows']:,}条，伦敦 {record['csv_audit']['london_rows']:,}条", flush=True)
            except (requests.RequestException, RuntimeError, OSError, ValueError) as exc:
                failures.append({"year": year, "error": str(exc)})
                print(f"[年度事故] {year} 暂未完成：{exc}", flush=True)
    if failures:
        (ROOT / "reports/collision-history-download-failures.json").write_text(json.dumps(failures, ensure_ascii=False, indent=2), encoding="utf-8")
        raise SystemExit("Historical downloads incomplete; available originals preserved")
    (ROOT / "reports/collision-history-download-status.json").write_text(
        json.dumps({"status": "complete", "years": sorted(records),
                    "checked_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
                    "previous_failure_logs_are_historical": True}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("COLLISION HISTORY DOWNLOAD COMPLETED")


if __name__ == "__main__":
    main()
