"""顺序下载并审计官方边界和交通量。网络失败立即停止，保留已完成原件。"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    steps = ["12_download_external_sources.py", "13_download_london_boundary.py",
             "14_audit_official_boundary.py", "15_audit_aadf_coverage.py"]
    for step in steps:
        print(f"[官方外部数据流程] {step}", flush=True)
        subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / step)], cwd=ROOT, check=True)
    print("EXTERNAL DATA AUDIT PIPELINE COMPLETED")


if __name__ == "__main__":
    main()
