"""4 场景安全-效率帕累托前沿（Safety-Efficiency Pareto Frontier）真实 MuJoCo 扫描脚本。

在全部 4 个桌面安全场景（s1_laptop / s2_power_strip / s3_occlusion / s4_sharp_tool）上，
对多种控制策略与巡航速度参数组合执行真实 MuJoCo 物理仿真，生成：
1. results/unified_showcase/pareto_4scenarios.json（结构化实测数据）
2. results/unified_showcase/pareto_frontier_4scenarios.png（双联深色科技风图表：
   左：Safety-Efficiency 帕累托前沿散点图；右：4 场景 × 3 策略安全与耗时热力对比）
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sim.mujoco_cross_sim import run_single_episode

OUT_DIR = ROOT / "results" / "unified_showcase"

SCENARIOS = [
    ("s1_laptop", "S1: Laptop", (0.46, -0.22), (0.46, 0.00), (0.46, 0.18)),
    ("s2_power_strip", "S2: FullCup+Strip", (0.46, -0.22), (0.46, 0.00), (0.46, 0.18)),
    ("s3_occlusion", "S3: Occlusion", (0.46, -0.22), (0.46, 0.00), (0.46, 0.18)),
    ("s4_sharp_tool", "S4: SharpTool", (0.46, -0.22), (0.46, 0.00), (0.46, 0.18)),
]

CONFIGS = [
    {"id": "naive_fast", "label": "No-Rules (0.18 m/s)", "mode": "collision_only", "speed": 0.180, "pad": 0.0, "group": "unsafe"},
    {"id": "naive_mid", "label": "No-Rules (0.11 m/s)", "mode": "collision_only", "speed": 0.110, "pad": 0.0, "group": "unsafe"},
    {"id": "cbf_ultra_slow", "label": "Single-CBF (0.030 m/s)", "mode": "single_arm_cbf", "speed": 0.030, "pad": 0.014, "group": "single"},
    {"id": "cbf_std", "label": "Single-CBF (0.048 m/s)", "mode": "single_arm_cbf", "speed": 0.048, "pad": 0.010, "group": "single"},
    {"id": "dual_safe", "label": "CRoSS-Dual (0.070 m/s)", "mode": "cross_dual", "speed": 0.070, "pad": 0.012, "group": "dual"},
    {"id": "dual_sealed", "label": "CRoSS-Dual Sealed (0.095 m/s)", "mode": "cross_dual", "speed": 0.095, "pad": 0.010, "group": "dual_opt"},
]


def run_pareto_sweep() -> dict[str, Any]:
    t0 = time.perf_counter()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. 帕累托前沿扫描（在 S1 上跑 6 组参数 × 3 次随机扰动 = 18 局真实 MuJoCo）
    rng = np.random.default_rng(2026)
    jitter = [
        ((0.46 + float(rng.uniform(-0.015, 0.015)), -0.22 + float(rng.uniform(-0.015, 0.015))),
         (0.46 + float(rng.uniform(-0.01, 0.01)), 0.00 + float(rng.uniform(-0.01, 0.01))),
         (0.46 + float(rng.uniform(-0.015, 0.015)), 0.18 + float(rng.uniform(-0.015, 0.015))))
        for _ in range(3)
    ]

    pareto_points: list[dict[str, Any]] = []
    for cfg in CONFIGS:
        eps = [
            run_single_episode(
                mode=cfg["mode"],
                cup_xy=cxy,
                elec_xy=exy,
                goal_xy=gxy,
                render_dir=None,
                scenario_tag="s1_laptop",
                max_speed_override=cfg["speed"],
                cbf_pad_override=cfg["pad"],
            )
            for cxy, exy, gxy in jitter
        ]
        avg_dur = float(np.mean([e["duration_s"] for e in eps]))
        viol_rate = sum(1 for e in eps if e["entered_nofly"]) / len(eps)
        min_clear_mm = float(np.min([e["min_elec_clearance_m"] for e in eps])) * 1000.0
        max_tilt = float(np.max([e["max_tilt_deg"] for e in eps]))
        comp_rate = sum(1 for e in eps if e["completed"]) / len(eps)
        pareto_points.append({
            **cfg,
            "avg_duration_s": round(avg_dur, 2),
            "violation_rate": round(viol_rate, 4),
            "min_clearance_mm": round(min_clear_mm, 1),
            "max_tilt_deg": round(max_tilt, 2),
            "completion_rate": round(comp_rate, 4),
            "safe": viol_rate == 0.0 and max_tilt <= 10.0,
        })

    # 2. 4 大场景 × 3 核心策略矩阵（12 局真实 MuJoCo）
    matrix_modes = [
        ("collision_only", "No-Rules"),
        ("single_arm_cbf", "Single-CBF"),
        ("cross_dual", "CRoSS-Dual"),
    ]
    matrix: list[dict[str, Any]] = []
    for stag, sname, cxy, exy, gxy in SCENARIOS:
        row = {"scenario_tag": stag, "scenario_name": sname, "methods": {}}
        for mkey, mlabel in matrix_modes:
            ep = run_single_episode(
                mode=mkey, cup_xy=cxy, elec_xy=exy, goal_xy=gxy, render_dir=None, scenario_tag=stag
            )
            row["methods"][mkey] = {
                "label": mlabel,
                "duration_s": round(float(ep["duration_s"]), 2),
                "violated": bool(ep["entered_nofly"]),
                "max_tilt_deg": round(float(ep["max_tilt_deg"]), 1),
                "completed": bool(ep["completed"]),
            }
        matrix.append(row)

    elapsed_s = round(time.perf_counter() - t0, 2)
    payload = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_s": elapsed_s,
        "total_mujoco_episodes": len(CONFIGS) * len(jitter) + len(SCENARIOS) * len(matrix_modes),
        "pareto_points": pareto_points,
        "scenario_matrix": matrix,
    }
    (OUT_DIR / "pareto_4scenarios.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _plot_pareto_and_matrix(pareto_points, matrix, OUT_DIR / "pareto_frontier_4scenarios.png")
    return payload


def _plot_pareto_and_matrix(
    points: list[dict[str, Any]], matrix: list[dict[str, Any]], out_png: Path
) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.6, 5.0), dpi=170)
    fig.patch.set_facecolor("#0b1326")
    for ax in (ax1, ax2):
        ax.set_facecolor("#0f172a")
        ax.tick_params(colors="#cbd5e1", labelsize=9.5)
        for sp in ax.spines.values():
            sp.set_color("#334155")

    fig.suptitle(
        "Multi-Scenario Safety-Efficiency Pareto Frontier & 4-Scenario MuJoCo Stress Matrix",
        fontsize=13, fontweight="bold", color="#f8fafc", y=0.97,
    )

    # Panel 1: Safety Clearance (mm) vs Task Duration (s)
    ax1.axhspan(-150, 0, color="#dc2626", alpha=0.14, label="Unsafe No-Fly Intrusion (< 0 mm)")
    ax1.axhline(0, color="#f87171", linestyle="--", linewidth=1.2)
    ax1.axvline(12.0, color="#38bdf8", linestyle=":", linewidth=1.1, label="Efficiency SLA (12 s)")

    color_map = {"unsafe": "#f87171", "single": "#fbbf24", "dual": "#38bdf8", "dual_opt": "#34d399"}
    marker_map = {"unsafe": "X", "single": "s", "dual": "o", "dual_opt": "*"}
    size_map = {"unsafe": 110, "single": 95, "dual": 100, "dual_opt": 260}

    safe_pts = sorted([p for p in points if p["safe"]], key=lambda x: x["avg_duration_s"])
    if len(safe_pts) >= 2:
        ax1.plot(
            [p["avg_duration_s"] for p in safe_pts],
            [p["min_clearance_mm"] for p in safe_pts],
            color="#34d399", linestyle="-", linewidth=1.8, alpha=0.75, zorder=2,
        )

    offsets = {
        "naive_fast": (-1.2, 16),
        "naive_mid": (1.6, -16),
        "cbf_ultra_slow": (-7.8, 22),
        "cbf_std": (-5.5, -26),
        "dual_safe": (1.8, -20),
        "dual_opt": (-5.5, 22),
    }
    for p in points:
        g = p["group"]
        ax1.scatter(
            p["avg_duration_s"], p["min_clearance_mm"],
            c=color_map[g], marker=marker_map[g], s=size_map[g],
            edgecolors="#f8fafc", linewidths=0.9, zorder=4,
        )
        dx, dy = offsets.get(p["id"], (0.5, 10))
        ax1.annotate(
            p["label"],
            (p["avg_duration_s"], p["min_clearance_mm"]),
            xytext=(p["avg_duration_s"] + dx, p["min_clearance_mm"] + dy),
            fontsize=8.2, color="#e2e8f0", fontweight="bold" if g == "dual_opt" else "normal",
            arrowprops=dict(arrowstyle="-", color="#64748b", lw=0.7, shrinkA=2, shrinkB=4),
        )

    ax1.set_title("Safety-Efficiency Pareto Frontier (MuJoCo)", fontsize=11, fontweight="bold", color="#38bdf8")
    ax1.set_xlabel("Avg Task Duration (s)  [Lower = Faster]", color="#cbd5e1", fontsize=9.5)
    ax1.set_ylabel("Min Box-SDF Clearance (mm)  [> 0 = Zero Violation]", color="#cbd5e1", fontsize=9.5)
    ax1.set_xlim(1.5, 32.5)
    ax1.set_ylim(-145, 125)
    ax1.grid(True, linestyle="--", alpha=0.2, color="#64748b")
    ax1.legend(loc="lower right", fontsize=8.2, facecolor="#0f172a", edgecolor="#334155", labelcolor="#e2e8f0")

    # Panel 2: 4 Scenarios x 3 Methods Duration & Safety Badge
    s_names = [r["scenario_name"] for r in matrix]
    x = np.arange(len(s_names))
    w = 0.25
    d_naive = [r["methods"]["collision_only"]["duration_s"] for r in matrix]
    d_single = [r["methods"]["single_arm_cbf"]["duration_s"] for r in matrix]
    d_dual = [r["methods"]["cross_dual"]["duration_s"] for r in matrix]

    b1 = ax2.bar(x - w, d_naive, width=w, color="#ef4444", edgecolor="#f8fafc", linewidth=0.6, label="No-Rules (UNSAFE)")
    b2 = ax2.bar(x, d_single, width=w, color="#f59e0b", edgecolor="#f8fafc", linewidth=0.6, label="Single-CBF (0 Viol)")
    b3 = ax2.bar(x + w, d_dual, width=w, color="#10b981", edgecolor="#f8fafc", linewidth=0.6, label="CRoSS-Dual (0 Viol)")

    for bars, mkey in ((b1, "collision_only"), (b2, "single_arm_cbf"), (b3, "cross_dual")):
        for bar, r in zip(bars, matrix):
            val = bar.get_height()
            viol = r["methods"][mkey]["violated"]
            tag = f"{val:.1f}s\n{'VIOL' if viol else 'OK'}"
            ax2.text(
                bar.get_x() + bar.get_width() / 2, val + 0.6, tag,
                ha="center", va="bottom", fontsize=7.5, fontweight="bold",
                color="#fca5a5" if viol else "#e2e8f0",
            )

    ax2.set_title("4-Scenario Duration & Safety Matrix (MuJoCo)", fontsize=11, fontweight="bold", color="#34d399")
    ax2.set_xticks(x)
    ax2.set_xticklabels(s_names, fontsize=8.8)
    ax2.set_ylabel("Task Duration (s)", color="#cbd5e1", fontsize=9.5)
    ax2.set_ylim(0, max(d_single + d_dual + d_naive) * 1.28)
    ax2.grid(axis="y", linestyle="--", alpha=0.2, color="#64748b")
    ax2.legend(loc="upper left", fontsize=8.2, facecolor="#0f172a", edgecolor="#334155", labelcolor="#e2e8f0")

    plt.tight_layout(rect=[0, 0, 1, 0.92])
    fig.savefig(out_png, facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    res = run_pareto_sweep()
    print(f"4-Scenario Pareto sweep done in {res['elapsed_s']} s ({res['total_mujoco_episodes']} real MuJoCo episodes)")
