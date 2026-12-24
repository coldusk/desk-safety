"""MuJoCo 3D 机械臂桌面安全抓放仿真命令行入口。

示例：
  # 离线真值模式 + 录制动画与定量报告（默认绕行布局）
  python run_sim.py --layout data/sim_layouts/default_detour.json --command "把白色陶瓷水杯放到电脑左边" --record

  # 使用本机 Ollama qwen2.5vl:7b 实时识别虚拟相机拍摄的图像
  python run_sim.py --layout data/sim_layouts/default_detour.json --command "把白色水杯放到电脑左边" --vlm --confirm-liquid yes --record

  # 弹出实时 3D 交互窗口现场演示
  python run_sim.py --layout data/sim_layouts/crowded_desk.json --command "把白色水杯放到电脑左边" --viewer

  # 危险拦截对照（机械臂拒动）
  python run_sim.py --layout data/sim_layouts/default_detour.json --command "把白色水杯放到电脑上方" --record
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import mujoco
import numpy as np

from safety.core import ROOT, STATUS_READY, InputError
from sim.ik_controller import execute_pick_and_place, set_arm_home
from sim.perception_3d import perceive_and_analyze
from sim.planner_3d import (
    apply_waypoints_to_mujoco,
    compute_place_goal_3d,
    evaluate_path_metrics,
    plan_3d_astar,
)
from sim.report_charts import save_gif, write_sim_report_html
from sim.safety_zones import apply_zones_to_mujoco, build_safety_config_3d
from sim.scene_builder import build_mjcf_xml, load_layout


def run_simulation(
    layout_path: Path,
    command: str | None = None,
    *,
    use_vlm: bool = False,
    confirm_liquid: str | None = None,
    interactive: bool = False,
    use_rules: bool = True,
    record: bool = False,
    live_viewer: bool = False,
    loop_viewer: bool = False,
    output_dir: Path | None = None,
) -> dict:
    layout = load_layout(layout_path)
    cmd = (command or layout.get("default_command") or "把白色水杯放到电脑左边").strip()
    xml, placed = build_mjcf_xml(layout)

    model = mujoco.MjModel.from_xml_string(xml)
    data = mujoco.MjData(model)
    set_arm_home(model, data)
    # 先跑 15 步让桌面物体自然落稳
    for _ in range(15):
        mujoco.mj_step(model, data)
    set_arm_home(model, data)

    # 1. 虚拟相机拍图 → desk-safety 识别与规则分析（运动前可交互二次澄清） → 深度反投影 3D 对齐
    perc = perceive_and_analyze(
        model, data, placed, cmd,
        use_vlm=use_vlm, confirm_liquid=confirm_liquid, interactive=interactive, use_rules=use_rules,
    )
    result = perc["result"]
    objects_3d = perc["objects_3d"]
    target_id = result["task"].get("target_id")
    dest_id = result["task"].get("destination_id")
    action = result["task"].get("action")
    direction = result["task"].get("direction")

    # 2. 参数驱动构建 3D 禁行区与安全运动约束
    safety_cfg = build_safety_config_3d(result, objects_3d, target_id)
    apply_zones_to_mujoco(model, safety_cfg)

    base_out = output_dir or (ROOT / "results")
    layout_name = layout.get("name", layout_path.stem)
    run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = base_out / f"sim_{layout_name}_{run_stamp}"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "camera.png").write_bytes(perc["rgb_png"])

    safe_metrics = None
    naive_metrics = None
    exec_out = None
    gif_path = None

    # 3. 安全门控：只有 ready_for_review 才允许路径规划与机械臂运动
    if result["status"] == STATUS_READY and target_id in objects_3d:
        target_3d = objects_3d[target_id]
        tx, ty, tz = target_3d["pos_3d"]
        transport_z = max(0.24, tz + target_3d["size"][2] + 0.14)
        start_above = np.array([tx, ty, transport_z])

        if action == "place" and dest_id in objects_3d:
            dest_3d = objects_3d[dest_id]
            place_goal = compute_place_goal_3d(target_3d, dest_3d, direction, safety_cfg, objects_3d)
            goal_transport_z = max(transport_z, float(place_goal[2]) + target_3d["size"][2] + 0.10)
            goal_above = np.array([place_goal[0], place_goal[1], goal_transport_z])
            # 堆叠在目的地顶面时，规划避障排除目的地自身的低矮障碍盒（电子禁行柱仍严格保留）
            plan_zones = (
                [z for z in safety_cfg.all_forbidden_zones if not (z.kind == "obstacle" and z.object_id == dest_id)]
                if direction == "above" else safety_cfg.all_forbidden_zones
            )
            safe_path = plan_3d_astar(start_above, goal_above, plan_zones)
            naive_path = [start_above.copy(), goal_above.copy()]
            safe_metrics = evaluate_path_metrics(safe_path, safety_cfg, objects_3d)
            naive_metrics = evaluate_path_metrics(naive_path, safety_cfg, objects_3d)
        else:
            place_goal = np.array([tx, ty, tz])
            safe_path = [start_above.copy()]
            safe_metrics = evaluate_path_metrics(safe_path, safety_cfg, objects_3d)
            naive_metrics = safe_metrics

        apply_waypoints_to_mujoco(model, safe_path)

        # 4. 6 轴 DLS-IK 解算与物理仿真执行
        exec_out = execute_pick_and_place(
            model, data, target_3d, place_goal, safe_path, safety_cfg, objects_3d,
            action=action, record_gif=record, live_viewer=live_viewer, loop_viewer=loop_viewer,
        )
        if record and exec_out.get("frames"):
            gif_path = save_gif(exec_out["frames"], run_dir / "demo.gif")
        (run_dir / "trajectory.json").write_text(
            json.dumps(exec_out["ros2_trajectory"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    report_html = write_sim_report_html(
        run_dir / "report.html",
        layout_name=layout_name,
        command=cmd,
        result=result,
        rgb_png=perc["rgb_png"],
        gif_path=gif_path,
        safe_metrics=safe_metrics,
        naive_metrics=naive_metrics,
        exec_out=exec_out,
        safety_cfg=safety_cfg,
    )

    summary = {
        "layout": layout_name,
        "command": cmd,
        "status": result["status"],
        "source": result["source"],
        "executed": bool(exec_out and exec_out.get("executed")),
        "blocked_reasons": result.get("blocked_reasons", []),
        "clarifications": result.get("clarifications", []),
        "nofly_zones": len(safety_cfg.nofly_zones),
        "obstacle_zones": len(safety_cfg.obstacle_zones),
        "max_tilt_limit_deg": safety_cfg.max_tilt_deg,
        "safe_path_metrics": {k: v for k, v in (safe_metrics or {}).items() if k != "clearance_series"} if safe_metrics else None,
        "naive_path_metrics": {k: v for k, v in (naive_metrics or {}).items() if k != "clearance_series"} if naive_metrics else None,
        "execution": {
            k: exec_out[k] for k in (
                "steps", "max_ik_error_mm", "max_transport_tilt_deg",
                "max_all_phase_tilt_deg", "final_target_tilt_deg",
                "min_transport_elec_clearance_m", "all_phase_visual_nofly_violations",
                "final_target_pos_3d", "goal_place_pos_3d", "placement_error_m",
            )
        } if exec_out else None,
        "run_dir": str(run_dir),
        "report_html": str(report_html),
        "gif": str(gif_path) if gif_path else None,
    }
    (run_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MuJoCo 3D 机械臂桌面安全抓放仿真")
    parser.add_argument("--layout", type=Path, default=ROOT / "data/sim_layouts/default_detour.json", help="用户自定义桌面布局 JSON 路径")
    parser.add_argument("--command", help="中文单步操作指令（省略时使用布局默认指令）")
    parser.add_argument("--vlm", action="store_true", help="使用配置的 VLM 模型（如本机 Ollama qwen2.5vl:7b）识别虚拟相机图像")
    parser.add_argument("--confirm-liquid", choices=("yes", "no"), help="若容器液体未知，非交互式自动应用确认（yes/no）")
    parser.add_argument("--interactive", "-i", action="store_true", help="机械臂运动前，遇到带盖水杯等液体未知容器时在终端触发二次人工澄清")
    parser.add_argument("--no-rules", action="store_true", help="关闭规则库（仅用于对照）")
    parser.add_argument("--record", action="store_true", help="录制 3D 运动动画 GIF 与完整 HTML 仿真报告")
    parser.add_argument("--viewer", action="store_true", help="打开实时 MuJoCo 3D 交互窗口（按 R 重演，Space 暂停）")
    parser.add_argument("--loop", action="store_true", help="配合 --viewer 自动循环播放演示动画")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "results", help="报告与动画输出目录")
    args = parser.parse_args(argv)
    try:
        summary = run_simulation(
            args.layout, args.command,
            use_vlm=args.vlm, confirm_liquid=args.confirm_liquid,
            interactive=args.interactive,
            use_rules=not args.no_rules, record=args.record,
            live_viewer=args.viewer, loop_viewer=args.loop, output_dir=args.output_dir,
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if not summary["executed"]:
            reasons = summary.get("blocked_reasons") or summary.get("clarifications") or ["未满足执行条件"]
            print(f"\n[提示] 本次机械臂未执行运动（状态：{summary['status']}），原因：{'；'.join(reasons)}", file=sys.stderr)
        print(f"\n[输出目录] 本次仿真全部结果已归档至：{summary['run_dir']}", file=sys.stderr)
        return 0
    except (InputError, RuntimeError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
