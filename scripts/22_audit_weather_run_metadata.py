"""记录真实可得时间证据；归档创建时间及当前延迟不回填成历史发布时间。"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]


def parse_utc(value):
    result = datetime.fromisoformat(value)
    if result.tzinfo is None or result.utcoffset() != timedelta(0):
        raise ValueError("Metadata timestamps require explicit UTC")
    return result


def inspect_metadata(payload, source, retrieved_at, buffer_seconds=600):
    retrieved = parse_utc(retrieved_at)
    result = {"source_kind": source["kind"], "historical_publication_time_verified": False,
              "usable_to_backdate_historical_features": False}
    if source["kind"] == "rolling_latest":
        run = datetime.fromtimestamp(payload["last_run_initialisation_time"], UTC)
        available = datetime.fromtimestamp(payload["last_run_availability_time"], UTC)
        modified = datetime.fromtimestamp(payload["last_run_modification_time"], UTC)
        if not run <= modified <= available <= retrieved:
            raise ValueError("Rolling metadata timestamps are inconsistent")
        result.update({"run_utc": run.isoformat(), "provider_reported_rolling_available_at": available.isoformat(),
                       "reported_delay_hours_this_run": (available - run).total_seconds() / 3600,
                       "rolling_buffered_availability": (available + timedelta(seconds=buffer_seconds)).isoformat(),
                       "proof_scope": "Current rolling distribution only; not historical single-run publication"})
    else:
        run = parse_utc(payload["reference_time"])
        created = parse_utc(payload["created_at"])
        if not run <= created <= retrieved:
            raise ValueError("Single-run archive timestamps are inconsistent")
        if "run_utc" in source and run != parse_utc(source["run_utc"]):
            raise ValueError("Metadata run differs from requested run")
        result.update({"run_utc": run.isoformat(), "archive_created_at": created.isoformat(),
                       "archive_creation_gap_days": (created - run).total_seconds() / 86400,
                       "proof_scope": "Archive metadata observed now; created_at is not original forecast publication",
                       "native_variable_count": len(payload.get("variables", [])),
                       "native_valid_time_count": len(payload.get("valid_times", []))})
    result["metadata_known_to_this_project_at_utc"] = retrieved.isoformat()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Collect new metadata into a new timestamped directory; preserve prior evidence")
    args = parser.parse_args()
    config = json.loads((ROOT / "configs/risk/weather_run_metadata.json").read_text(encoding="utf-8"))
    manifest_path = ROOT / "docs/weather_run_metadata_manifest.json"
    if manifest_path.exists() and not args.refresh:
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
        if previous["config"] != config:
            raise ValueError("Metadata configuration changed; use --refresh for new evidence")
        records = previous["records"]
    else:
        folder = ROOT / "data/raw/weather/run_metadata" / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        folder.mkdir(parents=True, exist_ok=False)
        records = []
        for source in config["sources"]:
            print(f"[预报时间证据] {source['name']}", flush=True)
            response = requests.get(source["url"], timeout=(15, 30))
            response.raise_for_status()
            response.json()
            body = response.content
            path = folder / (source["name"] + ".json")
            path.write_bytes(body)
            record = {"source": source, "file": path.relative_to(ROOT).as_posix(),
                      "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(),
                      "retrieved_at_utc": datetime.now(UTC).isoformat(), "status_code": response.status_code,
                      "http_headers": {key: response.headers.get(key) for key in ["Last-Modified", "ETag", "Date"]}}
            path.with_suffix(".provenance.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
            records.append(record)
    for record in records:
        body = (ROOT / record["file"]).read_bytes()
        if hashlib.sha256(body).hexdigest() != record["sha256"]:
            raise ValueError("Cached metadata hash changed")
        record["inspection"] = inspect_metadata(json.loads(body), record["source"], record["retrieved_at_utc"],
                                                config["provider_replication_buffer_seconds"])
        print(json.dumps({"name": record["source"]["name"], **record["inspection"]}, ensure_ascii=False), flush=True)
    manifest = {"config": config, "records": records, "historical_latency_policy_verified": False,
                "model_input_enabled": False}
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 天气预报批次时间证据", "", "逐批次核验初始化、归档创建、当前滚动接口可得时间；没有把这些时间混用。原始JSON、获取时间、响应头和SHA256均保留。", "",
             "| 元数据 | 初始化UTC | 当前接口可得/归档创建UTC | 证据含义 |", "| --- | --- | --- | --- |"]
    for record in records:
        inspection = record["inspection"]
        timestamp = inspection.get("provider_reported_rolling_available_at", inspection.get("archive_created_at"))
        meaning = "当前滚动接口可得时间，不是历史单批次证据" if record["source"]["kind"] == "rolling_latest" else "归档创建时间，不是原始预报发布时间"
        lines.append(f"| {record['source']['name']} | {inspection['run_utc']} | {timestamp} | {meaning} |")
    lines += ["", "## 结论与实现边界", "",
              "1. 最新元数据提供last_run_availability_time，官方要求额外等待10分钟以减小多服务器同步差异；last_run_modification_time只是下载转换完成时间。",
              "2. 历史Single Runs元数据中的created_at可能远晚于初始化时间，表示归档文件创建，不能据此推断当年何时已发布。HTTP Last-Modified也不能代替历史发布时间。",
              "3. 当前某一批次的延迟实测值不能推广为2024/2025全年固定延迟，更不能套用到2016–2020；历史延迟策略仍未核验。",
              "4. 暂不开放历史天气特征。若后续从现在开始做前瞻验证，应在预测起点前保存指定批次的完整响应及实际获取时间；不能仅保存latest元数据或请求参数。",
              "5. 降水首小时缺失有官方存储机制解释：后向累积/平均变量在逐批次分发中不含首时间步，因此不能自行补零。",
              "", "复现：`.venv/Scripts/python.exe scripts/22_audit_weather_run_metadata.py`默认校验缓存；加`--refresh`采集新证据并保留旧目录。此脚本未创建定时采集任务。", "", "来源：", ""]
    lines += [f"- {url}" for url in config["documentation"]]
    lines.append("")
    (ROOT / "docs/weather_run_metadata_audit.md").write_text("\n".join(lines), encoding="utf-8")
    print("WEATHER RUN METADATA AUDIT COMPLETED (historical availability unresolved)")


if __name__ == "__main__":
    main()
