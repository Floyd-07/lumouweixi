"""缓存少量官方天气接口响应；核查逐变量覆盖及共同预测起点约束。"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]


def utc_time(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset().total_seconds() != 0:
        raise ValueError("An explicit UTC timestamp is required")
    return parsed


def inspect_hourly(payload, variables):
    if payload.get("utc_offset_seconds") != 0:
        raise ValueError("Weather response must use UTC")
    hourly = payload.get("hourly", {})
    times = hourly.get("time", [])
    parsed = [utc_time(value + "Z" if len(value) == 16 else value) for value in times]
    if len(set(parsed)) != len(parsed) or parsed != sorted(parsed):
        raise ValueError("Weather timestamps are duplicated or unordered")
    stats = {}
    for variable in variables:
        values = hourly.get(variable)
        finite = [] if values is None else [
            index for index, value in enumerate(values)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        ]
        aligned = isinstance(values, list) and len(values) == len(times)
        stats[variable] = {
            "present": values is not None, "length_matches_time": aligned,
            "finite_count": len(finite),
            "missing_or_nonfinite_count": len(times) - len(finite) if aligned else None,
            "first_finite_utc": parsed[finite[0]].isoformat() if aligned and finite else None,
            "last_finite_utc": parsed[finite[-1]].isoformat() if aligned and finite else None,
            "complete": bool(times) and aligned and len(finite) == len(times),
        }
    return {"time_count": len(times), "variables": stats,
            "all_requested_variables_complete": bool(variables) and all(s["complete"] for s in stats.values())}


def check_common_origin(payload, variables, *, kind, run, available_at, origin, start, end):
    """Fail closed: initialization alone is not evidence of publication time."""
    summary = inspect_hourly(payload, variables)
    origin, start, end = map(utc_time, [origin, start, end])
    reasons = []
    if not variables:
        reasons.append("no_requested_variables")
    if not origin < start <= end or any(t.minute or t.second or t.microsecond for t in [start, end]):
        reasons.append("target_window_not_strictly_after_origin")
    if kind != "single_run":
        reasons.append("not_one_common_model_run")
    if run is None or available_at is None:
        reasons.append("verified_run_availability_missing")
    else:
        run, available_at = map(utc_time, [run, available_at])
        if not run <= available_at <= origin:
            reasons.append("run_not_available_at_origin")
    hourly = payload.get("hourly", {})
    timestamps = [utc_time(t + "Z" if len(t) == 16 else t) for t in hourly.get("time", [])]
    selected = [i for i, t in enumerate(timestamps) if start <= t <= end]
    expected = []
    if start <= end:
        expected = [start + timedelta(hours=i) for i in range(int((end - start).total_seconds() // 3600) + 1)]
    if not selected or [timestamps[i] for i in selected] != expected:
        reasons.append("target_window_incomplete")
    for variable, stats in summary["variables"].items():
        values = hourly.get(variable, [])
        if not stats["length_matches_time"] or any(
            not isinstance(values[i], (int, float)) or isinstance(values[i], bool)
            or not math.isfinite(values[i]) for i in selected
        ):
            reasons.append(f"target_variable_incomplete:{variable}")
    return {"eligible": not reasons, "reasons": reasons}


def probe_specs(config):
    common = {**config["location"], "timezone": "UTC"}
    variables = config["variables"]
    for date in config["single_run_dates"]:
        yield {"id": f"single_ecmwf_{date}", "kind": "single_run",
               "endpoint": "https://single-runs-api.open-meteo.com/v1/forecast",
               "params": {**common, "models": "ecmwf_ifs", "run": date + "T00:00",
                          "forecast_days": 2, "hourly": ",".join(variables)}, "variables": variables}
    for date in config["gfs_probe_dates"]:
        for kind, host, suffix in [
            ("stitched_history", "historical-forecast-api", ""),
            ("fixed_lead", "previous-runs-api", "_previous_day1"),
        ]:
            requested = [v + suffix for v in variables]
            yield {"id": f"{kind}_gfs_{date}", "kind": kind,
                   "endpoint": f"https://{host}.open-meteo.com/v1/forecast",
                   "params": {**common, "models": "gfs_global", "start_date": date,
                              "end_date": date, "hourly": ",".join(requested)}, "variables": requested}


def fetch_probe(spec, raw):
    target = raw / (spec["id"] + ".json")
    metadata_path = raw / (spec["id"] + ".metadata.json")
    cached = target.exists() and metadata_path.exists()
    if cached:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        body = target.read_bytes()
        if hashlib.sha256(body).hexdigest() != metadata["sha256"]:
            raise ValueError("Cached weather bytes changed")
        if metadata["request"] != spec:
            raise ValueError("Cached weather request changed")
        cached = metadata["status_code"] in {200, 400}
    if not cached:
        with requests.get(spec["endpoint"], params=spec["params"], timeout=(10, 30)) as response:
            body = response.content
            # Error JSON is retained too; status 200 is not a coverage certificate.
            response.json()
            metadata = {"request": spec, "request_url": response.url,
                        "retrieved_at_utc": datetime.now(UTC).isoformat(),
                        "status_code": response.status_code, "bytes": len(body),
                        "sha256": hashlib.sha256(body).hexdigest(),
                        "file": target.relative_to(ROOT).as_posix()}
        target.write_bytes(body)
        metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    payload = json.loads(body)
    result = {**metadata, "model_input_usable": False, "available_at_verified": False}
    if metadata["status_code"] != 200 or payload.get("error"):
        result["provider_error"] = payload.get("reason", "HTTP error")
        if metadata["status_code"] != 400:
            result["error"] = result["provider_error"]
    else:
        result["coverage"] = inspect_hourly(payload, spec["variables"])
    return result


def main():
    config = json.loads((ROOT / "configs/risk/weather_audit.json").read_text(encoding="utf-8"))
    raw = ROOT / "data/raw/weather/probes"
    raw.mkdir(parents=True, exist_ok=True)
    results = []
    for spec in probe_specs(config):
        print(f"[天气覆盖] {spec['id']}", flush=True)
        try:
            result = fetch_probe(spec, raw)
        except (requests.RequestException, ValueError) as error:
            result = {"request": spec, "error": str(error), "model_input_usable": False}
        results.append(result)
        print(json.dumps({"id": spec["id"], "status": result.get("status_code"),
                          "coverage": result.get("coverage"), "error": result.get("error", result.get("provider_error"))}), flush=True)
    audit = {"config": config, "probes": results, "model_input_enabled": False,
             "coverage_is_sampled_not_exhaustive": True,
             "license": "Check provider terms and CC BY 4.0 attribution; free service is non-commercial, rate limited.",
             "unresolved": ["verified model publication/availability time", "full spatial/year coverage", "final prediction window"]}
    (ROOT / "docs/weather_availability_manifest.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 历史天气预报可得性审计", "", "本轮只抽查伦敦中心点，不能据此宣称全年或全伦敦完整覆盖。原始JSON、请求参数、UTC获取时间和SHA256分别保留。", "",
             "| 接口样例 | HTTP | 小时数 | 温度有效数 | 降水有效数 | 风速有效数 |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for result in results:
        variables = result["request"]["variables"]
        coverage = result.get("coverage", {})
        counts = [str(coverage.get("variables", {}).get(v, {}).get("finite_count", "—")) for v in variables]
        lines.append(f"| {result['request']['id']} | {result.get('status_code', '网络失败')} | {coverage.get('time_count', '—')} | {' | '.join(counts)} |")
    lines += ["", "## 使用约束", "",
              "- HTTP 400的具体返回原因保留在机器清单中，不与网络故障混为一谈。有效数不足时不补零；官方所称的起始月份不等于从该月1日就完整。",
              "- Historical Forecast 是不同批次前几小时拼接的连续历史序列，不代表在共同预测起点可知的未来天气。",
              "- Previous Runs 的 previous_day1 等是各有效时刻的固定提前量，不能直接当成某一批次的完整未来窗口。",
              "- Single Runs 保留指定初始化批次。官方说明ECMWF IFS从2024年3月起归档，其他模型从2026年4月2日起；具体变量仍需实测。",
              "- 初始化时间不等于发布时间。未核验 available_at 和延迟口径前，所有抽查记录均禁止接入预测特征。",
              "- HTTP 200但所有值为null仍然是无数据；变量缺失、长度错位、时区不符、未来批次均不能通过检查。",
              "- 不以事故表中事后记录的天气替代当时可获得的预报。2016–2020天气预报仍未取得。",
              "- 来源条款：免费API用于非商业用途，限制低于每日10,000次、每小时5,000次、每分钟600次；数据需按CC BY 4.0署名。当前仅作学术原型抽查，未购买服务。",
              "", "来源：", ""]
    lines += [f"- {url}" for url in config["documentation"]]
    lines += ["", "复现：`.venv/Scripts/python.exe scripts/20_audit_weather_availability.py`。已缓存且哈希一致的响应会复用；网络失败保留在清单中，可重跑。", ""]
    (ROOT / "docs/weather_availability_audit.md").write_text("\n".join(lines), encoding="utf-8")
    if any("error" in result for result in results):
        raise SystemExit("WEATHER AUDIT INCOMPLETE: network/schema failures recorded; rerun required")
    print("WEATHER AVAILABILITY AUDIT COMPLETED (not model-ready)")


if __name__ == "__main__":
    main()
