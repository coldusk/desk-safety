@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [Desk-Safety] 正在启动 3D 可视化桌面布局与自定义物品编辑器...
if exist ".venv_sim\Scripts\python.exe" (
  ".venv_sim\Scripts\python.exe" sim_editor.py
) else (
  py -3.11 sim_editor.py
  if errorlevel 1 python sim_editor.py
)
if errorlevel 1 (
  echo 启动失败，请检查 Python 3.11 环境。
  pause
)
