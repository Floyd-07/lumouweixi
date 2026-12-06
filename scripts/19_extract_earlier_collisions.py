"""下载官方全历史事故原件，分块提取2016–2020年度派生CSV，保留完整来源。"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
URL = "https://data.dft.gov.uk/road-accidents-safety-data/dft-road-casualty-statistics-collision-1979-latest-published-year.csv"
SOURCE_PAGE = "https://www.gov.uk/government/statistical-data-sets/road-safety-open-data"
YEARS = list(range(2016, 2021))


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def extract_years(reading, extracted, years, *, first_year=1979, last_year=2025, chunksize=100000):
    """Validate the full stream before publishing any yearly derived files."""
    extracted.mkdir(parents=True, exist_ok=True)
    targets = {year: extracted / f"collisions_{year}.csv.part" for year in years}
    counts = dict.fromkeys(years, 0)
    london_counts = dict.fromkeys(years, 0)
    identifiers = {year: set() for year in years}
    archive_counts = {}
    required = {"collision_year", "collision_index", "local_authority_ons_district"}
    for index, chunk in enumerate(pd.read_csv(reading, dtype="string", keep_default_na=False,
                                             encoding="utf-8-sig", chunksize=chunksize), 1):
        if not required <= set(chunk.columns):
            raise ValueError("Unexpected full archive columns")
        numeric_year = pd.to_numeric(chunk.collision_year, errors="raise")
        if (numeric_year.lt(first_year) | numeric_year.gt(last_year) | numeric_year.mod(1).ne(0)).any():
            raise ValueError("Unexpected year outside official final archive range")
        if chunk.collision_index.str.strip().eq("").any() or chunk.isna().any().any():
            raise ValueError("Blank identifier or malformed/truncated CSV row")
        for value, count in numeric_year.value_counts().items():
            archive_counts[int(value)] = archive_counts.get(int(value), 0) + int(count)
        for year in years:
            subset = chunk.loc[numeric_year.eq(year)]
            if subset.empty:
                continue
            current_ids = set(subset.collision_index)
            if len(current_ids) != len(subset) or current_ids & identifiers[year]:
                raise ValueError(f"Duplicate collision identifier in extraction year {year}")
            identifiers[year].update(current_ids)
            subset.to_csv(targets[year], index=False, mode="w" if counts[year] == 0 else "a",
                          header=counts[year] == 0, encoding="utf-8")
            counts[year] += len(subset)
            london_counts[year] += int(subset.local_authority_ons_district.str.startswith("E09").sum())
        if index % 10 == 0:
            print(f"[完整事故档案] 已解析 {index * chunksize:,} 行", flush=True)
    if set(archive_counts) != set(range(first_year, last_year + 1)):
        raise ValueError("Full archive is missing years; possible incomplete source")
    if any(count == 0 for count in counts.values()):
        raise ValueError("A required extraction year is missing")
    # Check all prior outputs before publishing any of the recomputed years.
    for year, partial in targets.items():
        destination = extracted / f"collisions_{year}.csv"
        if destination.exists() and sha256(destination) != sha256(partial):
            raise RuntimeError("Prior extraction differs from recomputed content; review before overwrite")
    return targets, counts, london_counts, archive_counts


def main():
    raw = ROOT / "data/raw/stats19"
    archive = raw / URL.rsplit("/", 1)[-1]
    manifest_path = ROOT / "docs/collision_full_archive_manifest.json"
    raw.mkdir(parents=True, exist_ok=True)
    if archive.exists():
        if not manifest_path.exists():
            raise RuntimeError("Archive exists without registered checksum; review before reuse")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if sha256(archive) != manifest["sha256"]:
            raise ValueError("Full archive differs from registered checksum")
    else:
        partial = archive.with_name(archive.name + ".part")
        print("[完整事故档案] 下载官方原件（约1.5GB），保留原始字节", flush=True)
        with requests.get(URL, stream=True, timeout=(15, 60)) as response:
            response.raise_for_status()
            expected = response.headers.get("Content-Length")
            received, last_progress = 0, time.monotonic()
            with partial.open("wb") as stream:
                for chunk in response.iter_content(256 * 1024):
                    stream.write(chunk)
                    received += len(chunk)
                    if time.monotonic() - last_progress >= 10:
                        print(f"[完整事故档案] 已下载 {received / 1e6:.1f} MB / {int(expected) / 1e6 if expected else 0:.1f} MB", flush=True)
                        last_progress = time.monotonic()
            if expected and received != int(expected):
                raise ValueError("Full archive Content-Length mismatch")
            headers = dict(response.headers)
        header = pd.read_csv(partial, nrows=0).columns
        if not {"collision_year", "collision_index", "local_authority_ons_district"} <= set(header):
            raise ValueError("Unexpected full archive columns")
        # Inspect the complete CSV below before promoting to a raw original.
        manifest = {"url": URL, "source_page": SOURCE_PAGE, "file": archive.relative_to(ROOT).as_posix(),
                    "bytes": received, "sha256": sha256(partial),
                    "downloaded_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
                    "http_headers": {key: headers.get(key) for key in ["Content-Length", "Content-Type", "Last-Modified", "ETag"]},
                    "license": "Open Government Licence v3.0, except where otherwise stated by DfT"}
    reading = archive if archive.exists() else archive.with_name(archive.name + ".part")
    extracted = ROOT / "data/processed/collision_archive_extracts"
    print("[完整事故档案] 分块核对年份并提取2016–2020", flush=True)
    targets, counts, london_counts, archive_counts = extract_years(reading, extracted, YEARS)
    manifest["archive_rows_by_year"] = {str(year): archive_counts[year] for year in sorted(archive_counts)}
    manifest["archive_total_rows"] = sum(archive_counts.values())
    manifest["full_csv_parse_verified"] = True
    if reading != archive:
        reading.replace(archive)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    result = []
    for year, partial in targets.items():
        destination = extracted / f"collisions_{year}.csv"
        if destination.exists():
            if sha256(destination) != sha256(partial):
                raise RuntimeError("Prior extraction differs from recomputed content; review before overwrite")
        else:
            partial.replace(destination)
        result.append({"year": year, "file": destination.relative_to(ROOT).as_posix(),
                       "sha256": sha256(destination), "rows": counts[year], "london_rows": london_counts[year],
                       "source_archive_sha256": manifest["sha256"], "is_official_original": False,
                       "transformation": "Select collision_year; serialize pandas strings to UTF-8 CSV without row index"})
    (ROOT / "docs/collision_earlier_extracts_manifest.json").write_text(
        json.dumps({"source_archive": manifest["file"], "extracts": result}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    print("EARLIER COLLISION EXTRACTION COMPLETED")


if __name__ == "__main__":
    status = ROOT / "reports/collision-archive-status.json"
    status.parent.mkdir(parents=True, exist_ok=True)
    try:
        main()
    except (requests.RequestException, OSError, ValueError, RuntimeError) as error:
        partial = ROOT / "data/raw/stats19" / (URL.rsplit("/", 1)[-1] + ".part")
        status.write_text(json.dumps({
            "completed": False, "checked_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
            "url": URL, "error": str(error),
            "partial_bytes": partial.stat().st_size if partial.exists() else 0,
            "partial_is_usable": False,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        raise
    else:
        status.write_text(json.dumps({"completed": True, "url": URL,
                                      "checked_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()}, indent=2), encoding="utf-8")
