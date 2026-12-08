"""生成无外部依赖的中文本地复核页，保留证据版本和阶段条件。"""

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server.boundary_quality import digest
from server.endpoint_review import endpoint_review_quality


def latest_diagnostic_followup():
    folder = ROOT / "data/processed/route_failure_followup_v1"
    audit = json.loads((folder / "audit.json").read_text(encoding="utf-8"))
    for relative, expected in audit["input_sha256"].items():
        if digest(ROOT / relative) != expected:
            raise ValueError(f"Route follow-up is stale: {relative}")
    for name, expected in audit["output_sha256"].items():
        if digest(folder / name) != expected:
            raise ValueError(f"Route follow-up output changed: {name}")
    followup = pd.read_csv(folder / "team_route_failure_followup.csv", dtype={"count_point_id": "string"})
    if len(followup) != 6 or followup.baseline_candidate_promoted.any() or followup.formal_endpoint_or_route_rule_changed.any():
        raise ValueError("Route follow-up identity or non-promotion check failed")
    safe_followup = followup.astype(object).where(pd.notna(followup), None)

    aadf_folder = ROOT / "data/processed/cp92072_aadf_direction_audit_v1"
    aadf_audit = json.loads((aadf_folder / "audit.json").read_text(encoding="utf-8"))
    if digest(aadf_folder / "annual_directional_flows.csv") != aadf_audit["output_sha256"]:
        raise ValueError("AADF direction summary changed")
    for relative, expected in aadf_audit["input_sha256"].items():
        if digest(ROOT / relative) != expected:
            raise ValueError(f"AADF direction summary is stale: {relative}")
    aadf = pd.read_csv(aadf_folder / "annual_directional_flows.csv")
    current = aadf.loc[aadf.year.eq(2025)]
    if len(current) != 1 or not bool(current.iloc[0].within_two_vehicles_rounding):
        raise ValueError("Expected one reconciled 2025 AADF direction row")
    return {
        "audit_sha256": digest(folder / "audit.json"),
        "rows": safe_followup.to_dict(orient="records"),
        "aadf_2025": current.iloc[0].to_dict(),
        "aadf_direction_audit_sha256": digest(aadf_folder / "audit.json"),
        "formal_adoption": False,
    }


def main():
    review = endpoint_review_quality(ROOT)
    review["latest_followup"] = latest_diagnostic_followup()
    template = (ROOT / "server/templates/endpoint_review.html").read_text(encoding="utf-8")
    # Keep original source text in a JSON data element without allowing markup/script injection.
    payload = json.dumps(review, ensure_ascii=False).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    target = ROOT / "reports/endpoint_evidence_review.html"
    target.write_text(template.replace("__REVIEW_DATA__", payload), encoding="utf-8")
    print(f"ENDPOINT REVIEW PAGE COMPLETED: {target}; {len(review['links'])} annual records")


if __name__ == "__main__":
    main()
