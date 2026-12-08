"""生成无外部依赖的中文本地复核页，保留证据版本和阶段条件。"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server.endpoint_review import endpoint_review_quality


def main():
    review = endpoint_review_quality(ROOT)
    template = (ROOT / "server/templates/endpoint_review.html").read_text(encoding="utf-8")
    # Keep original source text in a JSON data element without allowing markup/script injection.
    payload = json.dumps(review, ensure_ascii=False).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    target = ROOT / "reports/endpoint_evidence_review.html"
    target.write_text(template.replace("__REVIEW_DATA__", payload), encoding="utf-8")
    print(f"ENDPOINT REVIEW PAGE COMPLETED: {target}; {len(review['links'])} annual records")


if __name__ == "__main__":
    main()
