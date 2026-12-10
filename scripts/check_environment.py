"""Check installed tools using synthetic examples, not project evaluation data."""

from __future__ import annotations

import asyncio
import importlib
import importlib.metadata
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {
    "pandas": "pandas",
    "numpy": "numpy",
    "matplotlib": "matplotlib",
    "scikit-learn": "sklearn",
    "lightgbm": "lightgbm",
    "geopandas": "geopandas",
    "networkx": "networkx",
    "pyarrow": "pyarrow",
    "openpyxl": "openpyxl",
    "jupyterlab": "jupyterlab",
    "ipykernel": "ipykernel",
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "httpx": "httpx",
    "pytest": "pytest",
    "yaml": "yaml",
}


def main() -> int:
    checks = []

    def check(name, action):
        try:
            result = action()
            checks.append({"name": name, "ok": True, "detail": result})
            print(f"PASS: {name}")
        except Exception as exc:  # noqa: BLE001 - Report failures without skipping other checks.
            checks.append({"name": name, "ok": False, "error": str(exc)})
            print(f"FAIL: {name}: {str(exc)!a}")

    for distribution, module in PACKAGES.items():
        def import_package(dist=distribution, mod=module):
            importlib.import_module(mod)
            return importlib.metadata.version("pyyaml" if dist == "yaml" else dist)
        check(f"import {module}", import_package)

    with tempfile.TemporaryDirectory(prefix="lumou-check-") as temporary:
        work = Path(temporary)

        def data_roundtrip():
            import pandas as pd
            frame = pd.DataFrame({"road_id": ["DEMO_A", "DEMO_B"], "value": [1, 2]})
            target = work / "demo.parquet"
            frame.to_parquet(target, index=False)
            assert pd.read_parquet(target).equals(frame)
            return "Synthetic Parquet write/read passed"

        def model_fit():
            import numpy as np
            from lightgbm import LGBMClassifier
            from sklearn.datasets import make_classification
            features, labels = make_classification(n_samples=100, n_features=6, random_state=42)
            model = LGBMClassifier(n_estimators=5, num_leaves=7, min_child_samples=5,
                                   n_jobs=1, verbosity=-1, random_state=42)
            model.fit(features, labels)
            probabilities = model.predict_proba(features[:4])
            assert probabilities.shape == (4, 2) and np.isfinite(probabilities).all()
            return "Synthetic model fit/predict passed; NOT an accident model result"

        def geo_transform():
            import geopandas as gpd
            from shapely.geometry import Point
            points = gpd.GeoSeries([Point(0.0, 51.5)], crs="EPSG:4326")
            projected = points.to_crs("EPSG:3857")
            assert len(projected) == 1 and projected.crs.to_epsg() == 3857
            return "Coordinate transform passed"

        def plot_export():
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            fig, ax = plt.subplots()
            ax.plot([1, 2, 3], [1, 4, 2])
            target = work / "check.png"
            fig.savefig(target)
            plt.close(fig)
            assert target.stat().st_size > 0
            return "PNG export passed"

        def api_check():
            import httpx
            from fastapi import FastAPI

            app = FastAPI()

            @app.get("/health")
            def health():
                return {"status": "ok"}

            async def request_health():
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                    response = await client.get("/health")
                    assert response.status_code == 200 and response.json() == {"status": "ok"}

            asyncio.run(request_health())
            return "Local in-process API check passed"

        for name, action in [
            ("data file roundtrip", data_roundtrip),
            ("baseline model runtime", model_fit),
            ("geospatial runtime", geo_transform),
            ("plot export", plot_export),
            ("API runtime", api_check),
        ]:
            check(name, action)

    report = {
        "purpose": "Environment checks only; synthetic examples are not research evidence",
        "python": sys.version,
        "executable": sys.executable,
        "passed": all(item["ok"] for item in checks),
        "checks": checks,
    }
    output = ROOT / "reports" / "environment-check.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("ALL CHECKS PASSED" if report["passed"] else "CHECKS FAILED: inspect reports/environment-check.json")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
