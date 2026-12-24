"""将 MuJoCo 离屏渲染帧合成为带实时 HUD 遥测的三路对比视频与 CRoSS-Dual 慢速高清视频。"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def render_panel(img: np.ndarray, title: str, title_bgr: tuple[int, int, int], meta: dict) -> np.ndarray:
    h, w = img.shape[:2]
    top = np.full((44, w, 3), (24, 28, 36), dtype=np.uint8)
    cv2.putText(top, title, (14, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.66, title_bgr, 2, cv2.LINE_AA)
    bot = np.full((58, w, 3), (20, 24, 32), dtype=np.uint8)
    phase = meta.get("phase", "")
    pcolor = (80, 90, 255) if meta.get("violated") else (90, 230, 140)
    cv2.putText(bot, phase, (14, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.54, pcolor, 1, cv2.LINE_AA)
    telem = (
        f"t={meta['t']:.2f}s  Tilt={meta['tilt_deg']:.1f}deg  "
        f"v={meta['speed_m_s']:.3f}m/s  Dist={meta['elec_dist_m']:.3f}m"
    )
    cv2.putText(bot, telem, (14, 48), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (210, 220, 235), 1, cv2.LINE_AA)
    return np.vstack([top, img, bot])


def _imread_unicode(path: Path) -> np.ndarray:
    data = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(f"无法读取图像: {path}")
    return img


def main() -> None:
    fdir = Path("results/sim/frames")
    modes = ["collision_only", "single_arm_cbf", "cross_dual"]
    files = {m: sorted(fdir.glob(f"{m}_*.png")) for m in modes}
    metas = {m: json.loads((fdir / f"{m}_meta.json").read_text(encoding="utf-8")) for m in modes}

    # 1. 三路同屏超清对比视频（每路 800x450 -> 总宽 2400px，12 FPS，末尾 1.5s 定格）
    n3 = max(len(files[m]) for m in modes)
    sample = _imread_unicode(files["cross_dual"][0])
    pw, ph = 800, 450
    out3 = Path("results/sim/mujoco_3way_comparison.mp4")
    vw3 = cv2.VideoWriter(str(out3), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (pw * 3, ph + 102))
    titles = {
        "collision_only": ("1. Collision-Only (No Rules)", (90, 95, 255)),
        "single_arm_cbf": ("2. Single-Arm CBF Detour", (255, 190, 70)),
        "cross_dual": ("3. CRoSS-Dual (Dual-Arm Clear)", (90, 235, 130)),
    }
    last_frame = None
    for i in range(n3):
        panels = []
        for m in modes:
            idx = min(i, len(files[m]) - 1)
            im = cv2.resize(_imread_unicode(files[m][idx]), (pw, ph), interpolation=cv2.INTER_AREA)
            panels.append(render_panel(im, titles[m][0], titles[m][1], metas[m][idx]))
        last_frame = np.hstack(panels)
        vw3.write(last_frame)
    for _ in range(18):
        vw3.write(last_frame)
    vw3.release()

    # 2. CRoSS-Dual 原生 1280x720 高清慢速双臂特写视频（10 FPS，末尾 1.5s 定格）
    out_dual = Path("results/sim/mujoco_cross_dual_demo.mp4")
    h0, w0 = sample.shape[:2]
    vw_d = cv2.VideoWriter(str(out_dual), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (w0, h0 + 102))
    last_dual = None
    for i, fp in enumerate(files["cross_dual"]):
        im = _imread_unicode(fp)
        last_dual = render_panel(im, "CRoSS-Dual HD Slow-Motion Showcase (MuJoCo 3.8)", (90, 235, 130), metas["cross_dual"][i])
        vw_d.write(last_dual)
    for _ in range(15):
        vw_d.write(last_dual)
    vw_d.release()

    shutil.rmtree(fdir, ignore_errors=True)
    print(f"3-way video: {out3} ({out3.stat().st_size / 1024:.1f} KB, {n3 + 18} frames, {(n3 + 18) / 12:.1f}s)")
    print(f"Dual video : {out_dual} ({out_dual.stat().st_size / 1024:.1f} KB, {len(files['cross_dual']) + 15} frames, {(len(files['cross_dual']) + 15) / 10:.1f}s)")


if __name__ == "__main__":
    main()
