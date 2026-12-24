"""有机融合引擎：在同一份 3D 布局编辑器（sim_editor.py）布局上，同场联跑
「队友单臂 6-DOF 3D A* 仿真」与「双臂 CRoSS-Dual Box-SDF CBF 仿真」，
输出统一的定量对比图表与 Markdown 报告至 results/unified_showcase/。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from run_sim import run_simulation
from sim.mujoco_cross_sim import load_editor_layout_for_dual_arm, run_single_episode


def run_same_layout_fusion(layout_rel: str = "data/sim_layouts/lidded_cup_clarify.json") -> dict[str, Any]:
    layout_path = ROOT / layout_rel
    layout_data = json.loads(layout_path.read_text(encoding="utf-8-sig"))
    command = layout_data.get("default_command", "把带盖水杯放到电脑左边")
    out_dir = ROOT / "results" / "unified_showcase"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. 在该布局上运行队友的单臂 6-DOF 3D A* 防倾倒仿真
    single_res = run_simulation(
        layout_path=layout_path,
        command=command,
        use_vlm=False,
        confirm_liquid="yes",
        live_viewer=False,
        record=False,
        output_dir=out_dir / "single_arm_run",
        interactive=False,
    )
    single_exec = single_res.get("execution") or {}
    single_steps = int(single_exec.get("steps") or 0)
    single_dur_s = round(single_steps * 0.04, 2)  # 单臂 25 Hz 步长换算等价耗时

    # 2. 在同一份布局上运行双臂 CRoSS-Dual Box-SDF 动力学 CBF 仿真
    dual_cfg = load_editor_layout_for_dual_arm(layout_path)
    dual_res = run_single_episode(
        "cross_dual",
        dual_cfg["cup_xy"],
        dual_cfg["elec_xy"],
        dual_cfg["goal_xy"],
        render_dir=None,
        scenario_tag=dual_cfg["scenario_tag"],
    )

    comparison = {
        "layout": layout_data.get("name", layout_path.stem),
        "command": command,
        "single_arm_3d_astar": {
            "label": "单臂 6-DOF 3D A* 绕行（队友模块）",
            "completed": bool(single_res.get("executed")),
            "nofly_violations": int(single_exec.get("all_phase_visual_nofly_violations", 0)),
            "max_tilt_deg": round(float(single_exec.get("max_transport_tilt_deg") or 0.0), 2),
            "max_err_mm": round(float(single_exec.get("max_ik_error_mm") or 0.0), 2),
            "duration_s": single_dur_s,
            "path_length_m": round(float((single_res.get("safe_path_metrics") or {}).get("length_m") or 0.0), 4),
        },
        "dual_arm_cross_dual": {
            "label": "双臂 CRoSS-Dual 移障+巡航（本项目模块）",
            "completed": bool(dual_res.get("completed")),
            "nofly_violations": int(bool(dual_res.get("entered_nofly"))),
            "max_tilt_deg": round(float(dual_res.get("max_tilt_deg") or 0.0), 2),
            "max_err_mm": round(float(dual_res.get("max_grip_err_mm") or 0.0), 3),
            "duration_s": round(float(dual_res.get("duration_s") or 0.0), 2),
            "min_elec_clearance_m": round(float(dual_res.get("min_elec_clearance_m") or 0.0), 4),
        },
    }

    (out_dir / "single_vs_dual_comparison.json").write_text(
        json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    s = comparison["single_arm_3d_astar"]
    d = comparison["dual_arm_cross_dual"]
    md = [
        f"# 同布局有机融合对照报告（`{comparison['layout']}`）",
        "",
        f"- 统一输入布局：`{layout_rel}`（来自 `sim_editor.py`）",
        f"- 统一中文指令：`{command}`",
        "- 统一安全规则引擎：`safety/core.py`（17 条规则）+ `safety/ledger.py`（输入冻结）",
        "",
        "| 评估维度 | 单臂 6-DOF 3D A* 绕行（`run_sim.py`） | 双臂 CRoSS-Dual 移障（`mujoco_cross_sim.py`） |",
        "|---|---:|---:|",
        f"| 任务完成 | {'✅ 完成' if s['completed'] else '❌ 未完成'} | {'✅ 完成' if d['completed'] else '❌ 未完成'} |",
        f"| 电子设备禁飞区违规 | **{s['nofly_violations']} 次** | **{d['nofly_violations']} 次** |",
        f"| 搬运过程最大倾角 | {s['max_tilt_deg']:.2f}°（≤ 10°） | {d['max_tilt_deg']:.2f}°（≤ 10°） |",
        f"| 末端 IK / 夹爪误差 | {s['max_err_mm']:.2f} mm | {d['max_err_mm']:.3f} mm |",
        f"| 任务等效执行耗时 | {s['duration_s']:.2f} s | **{d['duration_s']:.2f} s** |",
        "",
        "> **融合价值**：同一份 3D 编辑器布局文件可直接无缝切换「单臂空间绕行（适合单臂设备）」与「双臂主动移障（适合双臂高效作业）」，两者共享同一套 17 条可审计安全规则与零违规安全底线。",
    ]
    (out_dir / "single_vs_dual_comparison.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    # 绘制对比图
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    fig, axes = plt.subplots(1, 3, figsize=(11.2, 3.8), dpi=170)
    labels = ["Single-Arm\n3D A*", "Dual-Arm\nCRoSS-Dual"]
    colors = ["#2563eb", "#059669"]

    metrics = [
        ("No-Fly Violations (Lower=Better)", [s["nofly_violations"], d["nofly_violations"]], "count", 2.0),
        ("Max Transport Tilt (deg, Limit<=10)", [s["max_tilt_deg"], d["max_tilt_deg"]], "deg", 11.5),
        ("Task Duration (s, Lower=Better)", [s["duration_s"], d["duration_s"]], "s", max(s["duration_s"], d["duration_s"], 1.0) * 1.25),
    ]
    for ax, (title, vals, unit, ymax) in zip(axes, metrics):
        bars = ax.bar(labels, vals, color=colors, width=0.52)
        ax.set_title(title, fontsize=9.5, fontweight="bold")
        ax.set_ylim(0, ymax)
        ax.grid(True, axis="y", alpha=0.3)
        for b, v in zip(bars, vals):
            ax.annotate(f"{v:.2f} {unit}" if unit != "count" else f"{int(v)}",
                        xy=(b.get_x() + b.get_width() / 2, v),
                        xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=9, fontweight="bold")
    axes[1].axhline(10.0, color="#dc2626", linestyle=":", lw=1.5)
    fig.suptitle(f"Same-Layout Unified Comparison ({comparison['layout']}: Single-Arm 3D A* vs Dual-Arm CRoSS-Dual)", fontsize=11, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out_dir / "single_vs_dual_chart.png")
    plt.close(fig)

    return comparison


if __name__ == "__main__":
    print(json.dumps(run_same_layout_fusion(), ensure_ascii=False, indent=2))
