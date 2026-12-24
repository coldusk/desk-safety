@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY_SIM=.venv_sim\Scripts\python.exe
if not exist "%PY_SIM%" set PY_SIM=python
echo 正在启动 3D 可视化桌面布局与自定义物品编辑器...
"%PY_SIM%" sim_editor.py
if errorlevel 1 (
  echo 启动失败，请检查 Python 环境。
  pause
)
