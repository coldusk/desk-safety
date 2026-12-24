@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
cd /d "%~dp0"
set PY_SIM=.venv_sim\Scripts\python.exe
if not exist "%PY_SIM%" set PY_SIM=python

echo ============================================================
echo   MuJoCo 3D 自定义桌面布局一键仿真（支持运动前二次澄清）
echo ============================================================
echo.
echo 可用的桌面布局文件（data\sim_layouts\）：
set IDX=0
for %%f in (data\sim_layouts\*.json) do (
  set /a IDX+=1
  set "FILE_!IDX!=%%f"
  echo   [!IDX!] %%~nxf
)
if %IDX%==0 (
  echo 未找到任何布局文件，请先双击「启动布局编辑器.bat」创建布局。
  pause
  exit /b 1
)
echo.
set "CHOICE=1"
set /p "CHOICE=请输入布局编号（直接回车默认选 1）： "
set "SELECTED=!FILE_%CHOICE%!"
if not defined SELECTED (
  echo 编号无效，默认使用第 1 个布局。
  set "SELECTED=!FILE_1!"
)
echo 已选择布局：%SELECTED%
echo.
set "USER_CMD="
set /p "USER_CMD=请输入给机械臂的中文指令（直接回车使用该布局默认指令）： "
echo.
echo 正在启动 3D 仿真（若含带盖水杯，机械臂运动前将先提示二次澄清）...
echo 提示：3D 窗口中按 [R] 键可重演，按 [Space] 暂停/继续，关闭窗口退出。
echo.
if "%USER_CMD%"=="" (
  "%PY_SIM%" run_sim.py --layout "%SELECTED%" --viewer --record --interactive
) else (
  "%PY_SIM%" run_sim.py --layout "%SELECTED%" --command "%USER_CMD%" --viewer --record --interactive
)
if errorlevel 1 (
  echo 运行出错，请查看上方提示。
) else (
  echo.
  echo 仿真完成！本次全部结果（report.html / demo.gif / camera.png / trajectory.json / summary.json）已归档至上方打印的 results\sim_... 独立文件夹内。
)
pause
