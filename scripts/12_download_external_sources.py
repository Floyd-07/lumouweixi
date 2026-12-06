"""下载经官方页面确认的交通量文件，保留原件与可复核来源清单。"""

from __future__ import annotations

import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs/external_sources_manifest.json"


def fetch_source(source, root=ROOT, session=None):
    client = session or requests.Session()
    destination = root / source["file"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    headers = {}
    if not destination.exists():
        partial = destination.with_name(destination.name + ".part")
        # GCS原件支持Range。分块下载防止单个大请求长时间停滞，并用官方MD5验证组装。
        with client.get(source["url"], headers={"Range": "bytes=0-0"}, timeout=(15, 30)) as response:
            response.raise_for_status()
            headers = {key: response.headers.get(key) for key in ["Content-Length", "Last-Modified", "Content-Type", "ETag", "x-goog-hash", "x-goog-generation"]}
            if response.status_code != 206:
                raise ValueError("Official download did not honour byte-range request")
            size = int(response.headers["Content-Range"].split("/")[-1])
        headers["Original-Content-Length"] = str(size)
        chunk_dir = root / "reports/download_chunks" / source["name"]
        chunk_dir.mkdir(parents=True, exist_ok=True)
        step = 1024 * 1024
        ranges = [(start, min(start + step - 1, size - 1)) for start in range(0, size, step)]

        def download_chunk(bounds):
            start, end = bounds
            chunk = chunk_dir / f"{headers.get('x-goog-generation')}_{start:012d}.part"
            if chunk.exists() and chunk.stat().st_size == end - start + 1:
                return chunk
            params = {"generation": headers["x-goog-generation"]} if headers.get("x-goog-generation") else None
            error = None
            for _ in range(3):
                try:
                    reply = requests.get(source["url"], params=params,
                                         headers={"Range": f"bytes={start}-{end}"}, timeout=(15, 45))
                    reply.raise_for_status()
                    if reply.status_code != 206 or len(reply.content) != end - start + 1:
                        raise ValueError("Unexpected byte-range payload")
                    chunk.write_bytes(reply.content)
                    return chunk
                except (requests.RequestException, ValueError) as exc:
                    error = exc
            raise RuntimeError(f"Chunk {start}-{end} failed") from error

        with ThreadPoolExecutor(max_workers=4) as pool:
            chunks = list(pool.map(download_chunk, ranges))
        with partial.open("wb") as stream:
            for chunk in chunks:
                stream.write(chunk.read_bytes())
        if partial.stat().st_size != size:
            raise ValueError("Assembled download size mismatch")
        hashes = dict(item.strip().split("=", 1) for item in (headers.get("x-goog-hash") or "").split(",") if "=" in item)
        if "md5" in hashes:
            with partial.open("rb") as stream:
                actual_md5 = base64.b64encode(hashlib.file_digest(stream, "md5").digest()).decode()
            if hashes["md5"] != actual_md5:
                raise ValueError("Official GCS MD5 checksum mismatch")
        with partial.open("rb") as stream:
            prefix = stream.read(256).lstrip()
        if not prefix or prefix.startswith((b"<", b"{")):
            raise ValueError(f"Unexpected CSV payload for {source['name']}")
        partial.replace(destination)
    with destination.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    return {**source, "bytes": destination.stat().st_size, "sha256": sha,
            "checked_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
            "http_headers": headers}


def main():
    sources = json.loads((ROOT / "configs/risk/external_sources.json").read_text(encoding="utf-8"))["sources"]
    old = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {"files": []}
    records = {entry["name"]: entry for entry in old["files"]}
    failures = []
    with requests.Session() as session:
        session.headers["User-Agent"] = "LuMouRisk-official-data-audit/0.1"
        for source in sources:
            try:
                print(f"[外部数据] {source['name']}", flush=True)
                result = fetch_source(source, session=session)
                previous = records.get(source["name"])
                if previous and previous["sha256"] != result["sha256"]:
                    raise ValueError("Existing raw file differs from registered checksum")
                records[source["name"]] = {**previous, **source} if previous else result
                MANIFEST.write_text(json.dumps({"files": list(records.values())}, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"已登记 {result['bytes']:,} bytes", flush=True)
            except (requests.RequestException, OSError, ValueError, RuntimeError) as exc:
                failures.append({"name": source["name"], "error": str(exc)})
                print(f"暂未完成：{exc}", flush=True)
    if failures:
        (ROOT / "reports/external-source-failures.json").write_text(json.dumps(failures, ensure_ascii=False, indent=2), encoding="utf-8")
        raise SystemExit("Some official sources remain unavailable; completed files are preserved.")
    print("EXTERNAL SOURCE DOWNLOADS COMPLETED")


if __name__ == "__main__":
    main()
