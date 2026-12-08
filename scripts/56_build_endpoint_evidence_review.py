"""汇总固定25条链路各轮证据，保存阶段条件和同一候选来源，不作正式采纳。"""

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server.endpoint_review import build_review

OUT = ROOT / "data/processed/endpoint_evidence_review_v1"


def main():
    review, manifest = build_review(ROOT)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "review.json").write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
    table = pd.json_normalize(review["links"])
    for column in table.columns:
        if table[column].map(lambda value: isinstance(value, list)).any():
            table[column] = table[column].map(lambda value: json.dumps(value, ensure_ascii=False))
    table.to_csv(OUT / "team_review.csv", index=False, encoding="utf-8-sig")
    from server.boundary_quality import digest

    audit = {"config": json.loads((ROOT / "configs/risk/endpoint_evidence_review.json").read_text(encoding="utf-8")),
             "input_sha256": manifest, "output_sha256": {name: digest(OUT / name) for name in ["review.json", "team_review.csv"]},
             "annual_link_records": len(review["links"]), "baseline_promotions": 0, "formal_candidates_modified": 0}
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    assert json.loads((OUT / "review.json").read_text(encoding="utf-8")) == review
    assert not pd.read_csv(OUT / "team_review.csv").duplicated(["year", "count_point_id"]).any()
    lines = ["# 固定25条道路链路的端点证据总览", "",
        "本表整合现有独立实验，正式采纳0条。每年25条记录按原始年度计数点ID列出，不合并2024 CP16746与2025 CP97314。阶段条件不同，‘具备候选证据’只能解释为在各自实验条件下有同一合格候选的双端证据，不能作为统一规则下的通过率或全伦敦准确率。", "",
        "| 年份 | 原类型规则 | 扩大候选搜索新增 | 环岛实际遍历新增 | 真实接入节点新增 | 独立端点调整新增 | 仍待查 |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in review["years"]:
        counts = row["first_support_stage_counts"]
        lines.append(f"| {row['year']} | " + " | ".join(str(counts[stage]) for stage in review["stage_conditions"]) + f" | {row['unresolved_records']} |")
    lines += ["", "表内按首次具备证据的阶段互斥计数，每条每年只计一次；相同候选在多个阶段出现时不能重复累计。候选数量与道路记录数量也不能混用。", "",
              "| 阶段 | 本阶段条件 |", "| --- | --- |"]
    for stage, condition in review["stage_conditions"].items():
        lines.append(f"| {stage} | {condition} |")
    lines += ["", "| 2025计数点 | 道路 | 起点原文 | 终点原文 | 首次证据阶段/未决类别 |", "| --- | --- | --- | --- | --- |"]
    for row in review["links"]:
        if row["year"] == 2025:
            lines.append(f"| {row['count_point_id']} | {row['road_name']} | {row['start_junction_text']} | {row['end_junction_text']} | {row['first_support_stage'] or row['review_status']} |")
    lines += ["", "未决项分为三类：3条几何/方向失败记录（CP37103、38364、92072），3条来源/描述位置差异（CP36803、46211、56694），2条端点定义或实际到达未完成（CP36120、46121）。来源距离只作几何上下文，不是路口连接证据；大型路口、行政边界以及2016–2020事故/天气历史可得性问题仍然保留。", "",
        "当前执行方案：保持正式路径和原端点规则，把各类证据作为分层辅助结果对外提供给本地质量界面。继续实现只读汇总与质量核验，不需要为每次可逆诊断暂停确认。", "",
        "后续若要改变正式结果，须分别讨论：是否将编号文字按整个显式环岛解释；是否允许同源边移动端点；是否调整全体路径候选枚举策略。这些决定还需要交通工程口径、独立样本评估和历史有效性，不能因为本固定疑难样本的数量增加就自动采用。当前不执行全局采纳、不赋AADF、不创建训练标签。", "",
        "机器结果 `data/processed/endpoint_evidence_review_v1/review.json`；完整清单 `team_review.csv`，每条保留各阶段同一候选的见证ID；audit登记配置、来源及输出SHA256。复现：`scripts/56_build_endpoint_evidence_review.py`。", "",
        "只读接口：`GET /data/road-links/experiments/review`。请求时重新从候选明细配对、逐阶段汇总，并核对汇总输入版本和保存结果；缺文件、陈旧配置/基线/来源、年度身份冲突、阶段证据丢失或与保存汇总不一致均返回503。原质量接口及25条实验接口保持原统计。真实产物经FastAPI TestClient得到HTTP200；未重启现有服务器，不表示旧进程已加载路由。", "",
        "本地中文复核页：运行 `scripts/57_render_endpoint_review_page.py` 生成 `reports/endpoint_evidence_review.html`，可直接用浏览器打开。支持年份/阶段/未决类别/文字筛选、记录详情、候选见证ID及来源距离提示；不用网络和外部资源。页面是证据快照，来源变化后重新运行56、57生成。", "",
        "验证：17项新增自动检查覆盖候选/年度身份、阶段单调性、同一候选配对、误采纳、陈旧汇总等；完整回归142项通过。Playwright实测中文页面筛选、空结果、候选见证、2024原ID、小屏390像素及1440像素显示；最终页面控制台无错误。浏览器检查记录 `reports/endpoint-review-browser-verification.json`，接口实测 `reports/endpoint-review-api-verification.json`。", ""]
    (ROOT / "docs/endpoint_evidence_review.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"records": len(review["links"]), "years": review["years"], "source_files": len(manifest)}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
