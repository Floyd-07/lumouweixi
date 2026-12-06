"""下载固定日期 OSM 原件，校验官方 MD5，记录 SHA256 和失败原因。"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import osmium
import requests

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs" / "risk" / "osm_snapshot.json"


def digest(path: Path, algorithm: str) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


class PbfCounter(osmium.SimpleHandler):
    def __init__(self) -> None:
        super().__init__()
        self.nodes = 0
        self.ways = 0
        self.relations = 0

    def node(self, _node) -> None:
        self.nodes += 1

    def way(self, _way) -> None:
        self.ways += 1

    def relation(self, _relation) -> None:
        self.relations += 1


def inspect_pbf(path: Path, expected_min_bytes: int) -> dict:
    if path.stat().st_size < expected_min_bytes:
        raise ValueError(
            f"PBF 文件小于合理下限：{path.stat().st_size} < {expected_min_bytes} bytes"
        )
    counter = PbfCounter()
    # libosmium 的部分 Windows wheel 无法通过窄字符接口打开中文路径。
    # 小于区域原件大小的读取缓冲仅用于结构校验，避免修改原始文件名。
    if str(path).isascii():
        counter.apply_file(str(path), locations=False)
        reader_source = str(path)
    else:
        buffer = path.read_bytes()
        counter.apply_buffer(buffer, "pbf", locations=False)
        reader_source = osmium.io.FileBuffer(buffer, "pbf")
    with osmium.io.Reader(reader_source) as reader:
        header = reader.header()
        header_values = {
            key: header.get(key)
            for key in ["osmosis_replication_timestamp", "generator", "osmosis_replication_base_url"]
            if header.get(key)
        }
    if counter.nodes == 0 or counter.ways == 0:
        raise ValueError("PBF 结构可读，但没有节点或道路要素")
    contents = {
        "nodes": counter.nodes,
        "ways": counter.ways,
        "relations": counter.relations,
    }
    if header_values:
        contents["header"] = header_values
    return contents


def main() -> None:
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    dest = ROOT / "data" / "raw" / "osm" / config["filename"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".part")
    report_dir = ROOT / "reports"
    report_dir.mkdir(exist_ok=True)
    report_file = report_dir / "osm-download-status.json"
    manifest_file = ROOT / "docs" / "osm_snapshot_manifest.json"
    if dest.exists() and manifest_file.exists():
        old = json.loads(manifest_file.read_text(encoding="utf-8"))
        if old.get("source_url") == config["url"] and old.get("sha256") == digest(dest, "sha256"):
            print(f"已校验本地固定快照，跳过重复下载：{dest}")
            return
        raise RuntimeError("已有文件与清单不一致，请检查；不会覆盖现有原件")

    timeout = (config["connect_timeout_seconds"], config["read_timeout_seconds"])
    failures = []
    with requests.Session() as session:
        session.headers["User-Agent"] = "LuMouRisk-data-audit/0.1"
        for attempt in range(1, config["attempts"] + 1):
            try:
                md5_expected = None
                checksum_warning = None
                try:
                    print(
                        f"[OSM {attempt}/{config['attempts']}] 获取固定快照校验和",
                        flush=True,
                    )
                    check = session.get(config["checksum_url"], timeout=timeout)
                    check.raise_for_status()
                    match = re.match(r"\s*([0-9a-fA-F]{32})\s", check.text)
                    if not match:
                        raise ValueError("源站未返回可识别的 MD5 清单")
                    md5_expected = match.group(1).lower()
                except (requests.RequestException, ValueError) as exc:
                    checksum_warning = str(exc)
                    print(
                        "未取得独立 MD5；将使用下载大小、PBF结构和本地 SHA256验证："
                        f"{exc}",
                        flush=True,
                    )
                if dest.exists():
                    if md5_expected and digest(dest, "md5") != md5_expected:
                        raise FileExistsError("现有原件与源站 MD5 不一致，不会覆盖")
                    acquisition = "pre_existing_file_registered"
                else:
                    print(f"下载：{config['url']}", flush=True)
                    with session.get(config["url"], stream=True, timeout=timeout) as response:
                        response.raise_for_status()
                        expected_size = response.headers.get("Content-Length")
                        with partial.open("wb") as stream:
                            for chunk in response.iter_content(1024 * 1024):
                                stream.write(chunk)
                    if expected_size and partial.stat().st_size != int(expected_size):
                        raise ValueError("下载大小与响应头不符")
                    if md5_expected and digest(partial, "md5") != md5_expected:
                        raise ValueError("下载文件 MD5 校验失败")
                    partial.replace(dest)
                    acquisition = "downloaded_by_script"
                pbf_contents = inspect_pbf(dest, config["expected_min_bytes"])
                record = {
                    "status": "downloaded_and_verified",
                    "checked_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
                    "source_page": config["source_page"],
                    "source_url": config["url"],
                    "checksum_url": config["checksum_url"],
                    "snapshot_label": config["snapshot_label"],
                    "file": dest.relative_to(ROOT).as_posix(),
                    "bytes": dest.stat().st_size,
                    "acquisition": acquisition,
                    "md5_source": md5_expected,
                    "md5_local": digest(dest, "md5"),
                    "sha256": digest(dest, "sha256"),
                    "pbf_contents": pbf_contents,
                    "checksum_warning": checksum_warning,
                    "license": config["license"],
                    "license_url": config["license_url"],
                    "use": config["use"],
                }
                payload = json.dumps(record, ensure_ascii=False, indent=2)
                manifest_file.write_text(payload, encoding="utf-8")
                report_file.write_text(payload, encoding="utf-8")
                print(f"OSM DOWNLOAD COMPLETED：{dest}")
                return
            except (requests.RequestException, OSError, ValueError) as exc:
                if isinstance(exc, FileExistsError):
                    raise
                failures.append({"attempt": attempt, "error": str(exc)})
                print(f"本次未完成：{exc}", flush=True)

    report_file.write_text(
        json.dumps(
            {"status": "network_or_source_failure", "url": config["url"],
             "checked_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
             "attempts": failures, "raw_snapshot_available": dest.exists()},
            ensure_ascii=False, indent=2,
        ),
        encoding="utf-8",
    )
    raise SystemExit(f"固定道路快照暂未下载成功，详见 {report_file}；可用相同命令重试。")


if __name__ == "__main__":
    main()
