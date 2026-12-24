"""将 4 场景 MuJoCo 离屏渲染帧合成为三路对比视频、双臂特写视频、多场景合辑视频及 4 张高清关键帧海报。"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import cv2
import numpy as np


def _imread_unicode(path: Path) -> np.ndarray:
    data = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(f"无法读取图像: {path}")
    return img


def render_panel(img: np.ndarray, title: str, title_bgr: tuple[int, int, int], meta: dict) -> np.ndarray:
    h, w = img.shape[:2]
    top = np.full((44, w, 3), (24, 28, 36), dtype=np.uint8)
    cv2.putText(top, title, (14, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.64, title_bgr, 2, cv2.LINE_AA)
    bot = np.full((58, w, 3), (20, 24, 32), dtype=np.uint8)
    phase = meta.get("phase", "")
    pcolor = (80, 90, 255) if meta.get("violated") else (90, 230, 140)
    if "OCCLUDED" in phase:
        pcolor = (60, 200, 255)
    cv2.putText(bot, phase, (14, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.54, pcolor, 1, cv2.LINE_AA)
    brake_mm = meta.get("brake_mm", 0.0)
    telem = (
        f"t={meta['t']:.2f}s  Tilt={meta['tilt_deg']:.1f}deg  "
        f"v={meta['speed_m_s']:.3f}m/s  Dist={meta['elec_dist_m']:.3f}m  Brake=+{brake_mm:.1f}mm"
    )
    cv2.putText(bot, telem, (14, 48), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (210, 220, 235), 1, cv2.LINE_AA)
    return np.vstack([top, img, bot])


def _title_card(w: int, h: int, main_text: str, sub_text: str, accent_bgr: tuple[int, int, int]) -> np.ndarray:
    card = np.full((h, w, 3), (18, 23, 34), dtype=np.uint8)
    cv2.rectangle(card, (0, 0), (18, h), accent_bgr, -1)
    cv2.putText(card, main_text, (64, h // 2 - 22), cv2.FONT_HERSHEY_SIMPLEX, 1.15, (245, 248, 255), 2, cv2.LINE_AA)
    cv2.putText(card, sub_text, (64, h // 2 + 32), cv2.FONT_HERSHEY_SIMPLEX, 0.72, accent_bgr, 2, cv2.LINE_AA)
    return card


def _load_seq(fdir: Path, prefix: str) -> tuple[list[Path], list[dict]]:
    files = sorted(fdir.glob(f"{prefix}_*.png"))
    metas = json.loads((fdir / f"{prefix}_meta.json").read_text(encoding="utf-8"))
    return files, metas


def main() -> None:
    fdir = Path("results/sim/frames")

    # 1. 场景一：三路超清同屏对比视频 (2400 x 552, 12 FPS)
    s1_prefixes = [
        ("s1_laptop_collision_only", "1. Collision-Only (No Rules)", (90, 95, 255)),
        ("s1_laptop_single_arm_cbf", "2. Single-Arm Kinetic CBF", (255, 190, 70)),
        ("s1_laptop_cross_dual", "3. CRoSS-Dual (Dual-Arm Clear)", (90, 235, 130)),
    ]
    seqs = {p: _load_seq(fdir, p) for p, _, _ in s1_prefixes}
    n3 = max(len(seqs[p][0]) for p, _, _ in s1_prefixes)
    pw, ph = 800, 450
    out3 = Path("results/sim/mujoco_3way_comparison.mp4")
    vw3 = cv2.VideoWriter(str(out3), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (pw * 3, ph + 102))
    last3 = None
    for i in range(n3):
        panels = []
        for p, title, bgr in s1_prefixes:
            flist, mlist = seqs[p]
            idx = min(i, len(flist) - 1)
            im = cv2.resize(_imread_unicode(flist[idx]), (pw, ph), interpolation=cv2.INTER_AREA)
            panels.append(render_panel(im, title, bgr, mlist[idx]))
        last3 = np.hstack(panels)
        vw3.write(last3)
    for _ in range(18):
        vw3.write(last3)
    vw3.release()

    # 2. 场景一：CRoSS-Dual 原生 1280x822 慢速高清双臂特写 (10 FPS)
    d_files, d_metas = seqs["s1_laptop_cross_dual"]
    sample = _imread_unicode(d_files[0])
    h0, w0 = sample.shape[:2]
    out_dual = Path("results/sim/mujoco_cross_dual_demo.mp4")
    vw_d = cv2.VideoWriter(str(out_dual), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (w0, h0 + 102))
    last_d = None
    for i, fp in enumerate(d_files):
        last_d = render_panel(_imread_unicode(fp), "Scenario 1: CRoSS-Dual HD Slow-Motion (Zero-Detachment)", (90, 235, 130), d_metas[i])
        vw_d.write(last_d)
    for _ in range(15):
        vw_d.write(last_d)
    vw_d.release()

    # 3. 扩展多场景合辑视频 (场景 2 + 场景 3 + 场景 4, 1280x822, 12 FPS)
    multi_specs = [
        ("s2_power_strip_single_arm_cbf", "Scenario 2: Full-Cup Extra Care + Power Strip", "LIQUID_FULL_EXTRA_CARE (<=5deg, <=0.03m/s) + Box Obstacle", (255, 190, 70)),
        ("s3_occlusion_cross_dual", "Scenario 3: CRoSS Occlusion Hold & Recovery", "OCCLUSION_CONSERVATIVE_HOLD -> Re-Observed -> Dual-Arm Transport", (60, 210, 255)),
        ("s4_sharp_tool_single_arm_cbf", "Scenario 4: Sharp Metal Tool Avoiding Laptop", "SHARP_REVIEW + SHARP_ELECTRICAL_PROHIBIT (Kinetic CBF Detour)", (140, 235, 120)),
    ]
    out_multi = Path("results/sim/mujoco_multi_scenario_demo.mp4")
    vw_m = cv2.VideoWriter(str(out_multi), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (w0, h0 + 102))
    multi_frames = 0
    for prefix, title, sub, bgr in multi_specs:
        card = _title_card(w0, h0 + 102, title, sub, bgr)
        for _ in range(18):  # 1.5s 章节标题卡
            vw_m.write(card)
            multi_frames += 1
        flist, mlist = _load_seq(fdir, prefix)
        last_m = None
        for i, fp in enumerate(flist):
            last_m = render_panel(_imread_unicode(fp), title, bgr, mlist[i])
            vw_m.write(last_m)
            multi_frames += 1
        for _ in range(12):
            vw_m.write(last_m)
            multi_frames += 1
    vw_m.release()

    # 4. 保存 4 张 1280x822 论文/PPT 高清关键帧海报
    posters = [
        ("s1_laptop_cross_dual", 24, "results/sim/poster_s1_cross_dual.png", "Scenario 1: CRoSS-Dual Arm-2 Relocating Laptop", (90, 235, 130)),
        ("s2_power_strip_single_arm_cbf", 70, "results/sim/poster_s2_power_strip.png", "Scenario 2: Full-Cup Avoiding Power Strip", (255, 190, 70)),
        ("s3_occlusion_cross_dual", 55, "results/sim/poster_s3_occlusion_hold.png", "Scenario 3: CRoSS Occlusion Conservative Hold", (60, 210, 255)),
        ("s4_sharp_tool_single_arm_cbf", 60, "results/sim/poster_s4_sharp_avoid.png", "Scenario 4: Sharp Screwdriver Avoiding Laptop", (140, 235, 120)),
    ]
    for prefix, idx_hint, out_png, ttl, bgr in posters:
        flist, mlist = _load_seq(fdir, prefix)
        idx = min(idx_hint, len(flist) - 1)
        panel = render_panel(_imread_unicode(flist[idx]), ttl, bgr, mlist[idx])
        ok, buf = cv2.imencode(".png", panel)
        if ok:
            Path(out_png).write_bytes(buf.tobytes())

    shutil.rmtree(fdir, ignore_errors=True)
    print(f"3-way video: {out3} ({out3.stat().st_size / 1024:.1f} KB, {n3 + 18} frames, {(n3 + 18) / 12:.1f}s)")
    print(f"Dual video : {out_dual} ({out_dual.stat().st_size / 1024:.1f} KB, {len(d_files) + 15} frames, {(len(d_files) + 15) / 10:.1f}s)")
    print(f"Multi video: {out_multi} ({out_multi.stat().st_size / 1024:.1f} KB, {multi_frames} frames, {multi_frames / 12:.1f}s)")
    print("Saved 4 HD scenario posters in results/sim/poster_s*.png")


if __name__ == "__main__":
    main()
