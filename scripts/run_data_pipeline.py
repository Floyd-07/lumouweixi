"""按依赖顺序重建当前一年的数据产物；任何一步失败立即停止。"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STEPS = [
    "01_check_data.py",
    "02_filter_london.py",
    "03_check_event_time.py",
    "04_check_coordinates.py",
]


def main() -> None:
    for index, step in enumerate(STEPS, 1):
        print(f"\n[{index}/{len(STEPS)}] {step}", flush=True)
        subprocess.run(
            [sys.executable, "-X", "utf8", str(ROOT / "scripts" / step)],
            cwd=ROOT,
            check=True,
        )
    print("\nDATA PIPELINE COMPLETED")


if __name__ == "__main__":
    main()
