import base64
import hashlib
import importlib.util
from pathlib import Path

import pytest


def test_official_byte_ranges_and_md5_guard_final_file(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("external", root / "scripts/12_download_external_sources.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    payload = b'"id","value"\n' + b'1,123\n' * 200000
    md5 = base64.b64encode(hashlib.md5(payload).digest()).decode()

    class Response:
        status_code = 206

        def __init__(self, content, headers):
            self.content, self.headers = content, headers

        def raise_for_status(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    class Session:
        def __init__(self, expected_md5):
            self.expected_md5 = expected_md5

        def get(self, url, **kwargs):
            return Response(payload[:1], {"Content-Range": f"bytes 0-0/{len(payload)}",
                                           "Content-Length": "1", "x-goog-generation": "1234",
                                           "x-goog-hash": f"md5={self.expected_md5}"})

    def get_range(url, **kwargs):
        assert kwargs["params"]["generation"] == "1234"
        start, end = map(int, kwargs["headers"]["Range"].removeprefix("bytes=").split("-"))
        return Response(payload[start:end + 1], {})

    monkeypatch.setattr(module.requests, "get", get_range)
    source = {"name": "example", "file": "data/raw/example.csv", "url": "https://example.invalid/file"}
    result = module.fetch_source(source, root=tmp_path, session=Session(md5))
    assert (tmp_path / source["file"]).read_bytes() == payload
    assert result["sha256"] == hashlib.sha256(payload).hexdigest()
    wrong = {**source, "name": "bad", "file": "data/raw/bad.csv"}
    with pytest.raises(ValueError, match="MD5"):
        module.fetch_source(wrong, root=tmp_path, session=Session(base64.b64encode(b"0" * 16).decode()))
    assert not (tmp_path / wrong["file"]).exists()
