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

from safety.core import (
    ROOT,
    STATUS_BLOCKED,
    STATUS_CLARIFY,
    STATUS_READY,
    InputError,
    analyze,
    split_multistep_command,
)
from sim.ik_controller import execute_pick_and_place, set_arm_home
from sim.perception_3d import (
    align_detected_objects_to_3d,
    perceive_and_analyze,
    resolve_pre_motion_confirmations,
)
from sim.planner_3d import (
    apply_waypoints_to_mujoco,
    compute_place_goal_3d,
    evaluate_path_metrics,
    plan_3d_astar,
)
from sim.report_charts import save_gif, write_sim_report_html
from sim.safety_zones import apply_zones_to_mujoco, build_safety_config_3d
from sim.scene_builder import build_mjcf_xml, load_layout


def _plan_and_execute_step(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    result: dict,
    objects_3d: dict[str, dict],
    *,
    record: bool,
    live_viewer: bool,
    loop_viewer: bool,
    on_first_pass_complete=None,
) -> tuple[dict | None, dict | None, dict | None, object]:
    target_id = result["task"].get("target_id")
    dest_id = result["task"].get("destination_id")
    action = result["task"].get("action")
    direction = result["task"].get("direction")

    safety_cfg = build_safety_config_3d(result, objects_3d, target_id)
    apply_zones_to_mujoco(model, safety_cfg)

    if result["status"] != STATUS_READY or target_id not in objects_3d:
        return None, None, None, safety_cfg

    target_3d = objects_3d[target_id]
    tx, ty, tz = target_3d["pos_3d"]
    transport_z = max(0.24, tz + target_3d["size"][2] + 0.14)
    start_above = np.array([tx, ty, transport_z])

    if action == "place" and dest_id in objects_3d:
        dest_3d = objects_3d[dest_id]
        place_goal = compute_place_goal_3d(target_3d, dest_3d, direction, safety_cfg, objects_3d)
        goal_transport_z = max(transport_z, float(place_goal[2]) + target_3d["size"][2] + 0.10)
        goal_above = np.array([place_goal[0], place_goal[1], goal_transport_z])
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
    exec_out = execute_pick_and_place(
        model, data, target_3d, place_goal, safe_path, safety_cfg, objects_3d,
        action=action, record_gif=record, live_viewer=live_viewer, loop_viewer=loop_viewer,
        on_first_pass_complete=(
            (lambda eo: on_first_pass_complete(safe_metrics, naive_metrics, eo, safety_cfg))
            if on_first_pass_complete is not None else None
        ),
    )
    return safe_metrics, naive_metrics, exec_out, safety_cfg


def run_simulation(
    layout_path: Path,
    command: str | None = None,
    *,
    use_vlm: bool = False,
    confirm_liquid: str | None = None,
    confirm_sharp: str | None = None,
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

    base_out = output_dir or (ROOT / "results")
    layout_name = layout.get("name", layout_path.stem)
    run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = base_out / f"sim_{layout_name}_{run_stamp}"
    run_dir.mkdir(parents=True, exist_ok=True)

    sub_cmds = split_multistep_command(cmd)
    is_multistep = len(sub_cmds) > 1

    # 1. 虚拟相机拍图 → desk-safety 识别与规则分析（多步指令先做原子级安全预检！）
    perc = perceive_and_analyze(
        model, data, placed, sub_cmds[0],
        use_vlm=use_vlm, confirm_liquid=confirm_liquid, confirm_sharp=confirm_sharp,
        interactive=interactive, use_rules=use_rules,
    )
    (run_dir / "camera.png").write_bytes(perc["rgb_png"])

    safe_metrics = None
    naive_metrics = None
    exec_out = None
    gif_path = None
    multistep_summaries = None

    saved_early = {"done": False, "gif_path": None}

    if not is_multistep:
        result = perc["result"]
        objects_3d = perc["objects_3d"]

        def _persist_single(sm, nm, eo, scfg):
            gp = save_gif(eo["frames"], run_dir / "demo.gif") if (record and eo.get("frames")) else None
            (run_dir / "trajectory.json").write_text(
                json.dumps(eo["ros2_trajectory"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            write_sim_report_html(
                run_dir / "report.html",
                layout_name=layout_name, command=cmd, result=result,
                rgb_png=perc["rgb_png"], gif_path=gp,
                safe_metrics=sm, naive_metrics=nm, exec_out=eo, safety_cfg=scfg,
            )
            saved_early["done"] = True
            saved_early["gif_path"] = gp
            if live_viewer:
                print(f"[已保存] 报告与动画已提前写入：{run_dir}", flush=True)

        safe_metrics, naive_metrics, exec_out, safety_cfg = _plan_and_execute_step(
            model, data, result, objects_3d,
            record=record, live_viewer=live_viewer, loop_viewer=loop_viewer,
            on_first_pass_complete=_persist_single,
        )
        if saved_early["done"]:
            gif_path = saved_early["gif_path"]
        elif exec_out:
            if record and exec_out.get("frames"):
                gif_path = save_gif(exec_out["frames"], run_dir / "demo.gif")
            (run_dir / "trajectory.json").write_text(
                json.dumps(exec_out["ros2_trajectory"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
    else:
        # 多步原子级安全预检：先对全部子步骤完成规则校验与人工确认，任一步不通过则零运动中止！
        working_scene = perc["result"]["scene"]
        source = perc["result"]["source"]
        step_results = [perc["result"]]
        for sub_c in sub_cmds[1:]:
            r_sub = analyze(working_scene, sub_c, use_rules=use_rules, source=source)
            r_sub = resolve_pre_motion_confirmations(
                r_sub, sub_c, use_rules=use_rules, source=source,
                confirm_liquid=confirm_liquid, confirm_sharp=confirm_sharp, interactive=interactive,
            )
            working_scene = r_sub["scene"]
            step_results.append(r_sub)

        all_blocked = [
            f"[步骤 {i}: {c}] {b}"
            for i, (c, r) in enumerate(zip(sub_cmds, step_results), start=1)
            for b in r.get("blocked_reasons", [])
        ]
        all_clarify = [
            f"[步骤 {i}: {c}] {q}"
            for i, (c, r) in enumerate(zip(sub_cmds, step_results), start=1)
            for q in r.get("clarifications", [])
        ]
        overall_status = STATUS_BLOCKED if all_blocked else (STATUS_CLARIFY if all_clarify else STATUS_READY)

        # 汇总展示结果（用于 report.html）
        result = dict(step_results[-1])
        result["command"] = cmd
        result["status"] = overall_status
        result["blocked_reasons"] = all_blocked
        result["clarifications"] = all_clarify
        result["constraints"] = [c for r in step_results for c in r.get("constraints", [])]
        safety_cfg = build_safety_config_3d(step_results[0], perc["objects_3d"], step_results[0]["task"].get("target_id"))

        if overall_status == STATUS_READY:
            merged_frames = []
            merged_tel = {"time_s": [], "phase": [], "q_rad": [], "ee_pos": [], "cup_tilt_deg": [], "elec_clearance_m": []}
            merged_pts = []
            multistep_summaries = []
            t_offset = 0.0
            total_visual_violations = 0
            max_ik_mm = 0.0
            max_transport_tilt = 0.0
            max_all_tilt = 0.0
            min_elec_clear = float("inf")

            for idx, (sub_c, r_sub) in enumerate(zip(sub_cmds, step_results), start=1):
                # 每步执行前实时从 MuJoCo data.xpos 刷新所有物体的最新 3D 坐标
                live_objects_3d = align_detected_objects_to_3d(
                    r_sub, perc["depth"], perc["cam_params"], model, data, placed
                )
                s_m, n_m, e_o, s_cfg = _plan_and_execute_step(
                    model, data, r_sub, live_objects_3d,
                    record=record, live_viewer=(live_viewer and idx == len(step_results)),
                    loop_viewer=(loop_viewer and idx == len(step_results)),
                )
                safe_metrics, naive_metrics, safety_cfg = s_m, n_m, s_cfg
                if e_o:
                    merged_frames.extend(e_o.get("frames") or [])
                    tel = e_o["telemetry"]
                    for t_v, ph, q_v, ee_v, tl, ec in zip(
                        tel["time_s"], tel["phase"], tel["q_rad"], tel["ee_pos"], tel["cup_tilt_deg"], tel["elec_clearance_m"]
                    ):
                        merged_tel["time_s"].append(round(t_offset + t_v, 3))
                        merged_tel["phase"].append(f"S{idx}_{ph}")
                        merged_tel["q_rad"].append(q_v)
                        merged_tel["ee_pos"].append(ee_v)
                        merged_tel["cup_tilt_deg"].append(tl)
                        merged_tel["elec_clearance_m"].append(ec)
                        merged_pts.append({"time_from_start_s": round(t_offset + t_v, 3), "positions": q_v, "phase": f"S{idx}_{ph}"})
                    if tel["time_s"]:
                        t_offset += tel["time_s"][-1] + 0.05
                    total_visual_violations += e_o["all_phase_visual_nofly_violations"]
                    max_ik_mm = max(max_ik_mm, e_o["max_ik_error_mm"])
                    max_transport_tilt = max(max_transport_tilt, e_o["max_transport_tilt_deg"])
                    max_all_tilt = max(max_all_tilt, e_o["max_all_phase_tilt_deg"])
                    if e_o["min_transport_elec_clearance_m"] is not None:
                        min_elec_clear = min(min_elec_clear, e_o["min_transport_elec_clearance_m"])
                    multistep_summaries.append({
                        "step": idx, "command": sub_c,
                        "target_id": r_sub["task"].get("target_id"),
                        "destination_id": r_sub["task"].get("destination_id"),
                        "grasp_yaw_deg": e_o.get("grasp_yaw_deg"),
                        "placement_error_m": e_o["placement_error_m"],
                        "final_target_tilt_deg": e_o["final_target_tilt_deg"],
                        "visual_nofly_violations": e_o["all_phase_visual_nofly_violations"],
                    })

            exec_out = {
                "executed": True,
                "steps": len(merged_pts),
                "grasp_yaw_deg": multistep_summaries[-1]["grasp_yaw_deg"] if multistep_summaries else None,
                "max_ik_error_mm": round(max_ik_mm, 2),
                "max_transport_tilt_deg": round(max_transport_tilt, 2),
                "max_all_phase_tilt_deg": round(max_all_tilt, 2),
                "final_target_tilt_deg": multistep_summaries[-1]["final_target_tilt_deg"] if multistep_summaries else 0.0,
                "min_transport_elec_clearance_m": round(min_elec_clear, 4) if min_elec_clear < float("inf") else None,
                "all_phase_visual_nofly_violations": total_visual_violations,
                "final_target_pos_3d": e_o["final_target_pos_3d"] if e_o else None,
                "goal_place_pos_3d": e_o["goal_place_pos_3d"] if e_o else None,
                "placement_error_m": e_o["placement_error_m"] if e_o else 0.0,
                "telemetry": merged_tel,
                "ros2_trajectory": {
                    "header": {"frame_id": "robot_base", "generator": "desk-safety MuJoCo Multi-Step DLS-IK"},
                    "joint_names": ["j1", "j2", "j3", "j4", "j5", "j6"],
                    "points": merged_pts,
                },
                "frames": merged_frames,
            }
            if record and merged_frames:
                gif_path = save_gif(merged_frames, run_dir / "demo.gif")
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
        "is_multistep": is_multistep,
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
                "steps", "grasp_yaw_deg", "max_ik_error_mm", "max_transport_tilt_deg",
                "max_all_phase_tilt_deg", "final_target_tilt_deg",
                "min_transport_elec_clearance_m", "all_phase_visual_nofly_violations",
                "final_target_pos_3d", "goal_place_pos_3d", "placement_error_m",
            )
        } if exec_out else None,
        "multistep_summaries": multistep_summaries,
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
    parser.add_argument("--confirm-sharp", choices=("yes", "no"), help="若目标为锐利物品，非交互式自动应用手柄抓取安全确认（yes/no）")
    parser.add_argument("--interactive", "-i", action="store_true", help="机械臂运动前，遇到液体未知容器或锐利物品时在终端触发人工确认")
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
            confirm_sharp=args.confirm_sharp,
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
