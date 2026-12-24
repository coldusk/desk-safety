@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY_SIM=.venv_sim\Scripts\python.exe
if not exist "%PY_SIM%" set PY_SIM=python
echo 正在启动 MuJoCo 3D 机械臂桌面安全抓放仿真（实时窗口 + 报告生成）...
"%PY_SIM%" run_sim.py --layout data/sim_layouts/default_detour.json --command "把白色陶瓷水杯放到电脑左边" --viewer --record
if errorlevel 1 (
  echo 运行失败，请确认已在 D 盘 .venv_sim 安装 mujoco (pip install -r requirements-sim.txt)。
) else (
  echo 仿真完成！报告已保存至 results\sim_default_detour_report.html 与 sim_default_detour.gif。
)
pause
