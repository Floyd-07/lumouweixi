"""官方年度事故下载与多年份质量审计；依赖已有道路单元和官方边界。"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    for step in ["16_download_collision_history.py", "17_audit_multiyear_collisions.py"]:
        print(f"[历史数据流程] {step}", flush=True)
        subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / step)], cwd=ROOT, check=True)
    print("HISTORY AUDIT PIPELINE COMPLETED")


if __name__ == "__main__":
    main()
