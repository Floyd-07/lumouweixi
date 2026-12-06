"""从已验证的道路图开始，顺序重建单元、事故匹配及复核包。"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    for step in ["09_build_road_units.py", "10_match_accidents_to_units.py", "11_review_unit_matching.py"]:
        print(f"\n[道路单元流程] {step}", flush=True)
        subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / step)],
                       cwd=ROOT, check=True)
    print("ROAD UNIT PIPELINE COMPLETED")


if __name__ == "__main__":
    main()
