"""生成真实路网、事故点与50米未覆盖记录的总览图。"""

from pathlib import Path

import geopandas as gpd
import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    roads = gpd.read_parquet(ROOT / "data/processed/osm_20250101/road_edges.parquet")
    points = gpd.read_parquet(ROOT / "data/processed/london_collision_points_2025.parquet")
    audit = pd.read_parquet(ROOT / "data/processed/london_road_proximity_2025.parquet")
    joined = points.merge(audit[["collision_index", "has_road_within_50m"]],
                          on="collision_index", validate="one_to_one")
    missing = joined.loc[~joined["has_road_within_50m"]]
    figure, ax = plt.subplots(figsize=(11, 9.5), constrained_layout=True)
    figure.set_facecolor("#f6f7f9")
    ax.set_facecolor("#f6f7f9")
    roads.plot(ax=ax, color="#b4bec9", linewidth=0.16, rasterized=True)
    joined.plot(ax=ax, color="#1a638c", markersize=1.1, alpha=0.45,
                label="2025年事故点（20,869条）", rasterized=True)
    missing.plot(ax=ax, color="#c64032", markersize=16, alpha=0.9,
                 label="50米内无候选道路（87条）")
    ax.set_aspect("equal")
    ax.set_axis_off()
    ax.set_title("大伦敦道路图与2025年事故位置审计", fontsize=18, pad=16)
    ax.legend(loc="lower left", framealpha=0.95, fontsize=10)
    figure.text(0.5, 0.015,
                "OSM快照截止2025-01-01 21:21 UTC · EPSG:27700 · © OpenStreetMap contributors / ODbL\n"
                "当前为道路几何覆盖诊断，尚未完成道路单元匹配及官方边界裁切。",
                ha="center", fontsize=9, color="#465262")
    ax.margins(0.03, 0.07)
    path = ROOT / "reports/london_road_audit_2025.png"
    figure.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(figure)
    print(f"ROAD AUDIT MAP SAVED: {path}")


if __name__ == "__main__":
    main()
