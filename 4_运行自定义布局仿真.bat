@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================================
echo   MuJoCo 3D 自定义桌面布局一键仿真（自动兼容 Windows / WSL）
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
  echo 未找到任何布局文件，请先双击「3_启动3D布局编辑器.bat」创建布局。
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

REM 优先检查本地 Windows Python 是否安装了 mujoco，否则自动切入 WSL MuJoCo 环境
set "USE_WSL=0"
if exist ".venv_sim\Scripts\python.exe" (
  set "PY_SIM=.venv_sim\Scripts\python.exe"
) else (
  py -3.11 -c "import mujoco" >nul 2>&1
  if errorlevel 1 (
    set "USE_WSL=1"
  ) else (
    set "PY_SIM=py -3.11"
  )
)

if "%USE_WSL%"=="1" (
  echo [Desk-Safety] 检测到 MuJoCo 安装在 WSL 中，正在自动调用 WSL MuJoCo 渲染仿真...
  set "WSL_SEL=%SELECTED:\=/%"
  if "%USER_CMD%"=="" (
    wsl env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY MUJOCO_GL=egl /home/tzt/miniconda3/bin/python "/mnt/d/大学/大四/学习/专业工程训练/desk-safety/run_sim.py" --layout "/mnt/d/大学/大四/学习/专业工程训练/desk-safety/!WSL_SEL!" --record --interactive
  ) else (
    wsl env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY MUJOCO_GL=egl /home/tzt/miniconda3/bin/python "/mnt/d/大学/大四/学习/专业工程训练/desk-safety/run_sim.py" --layout "/mnt/d/大学/大四/学习/专业工程训练/desk-safety/!WSL_SEL!" --command "%USER_CMD%" --record --interactive
  )
) else (
  if "%USER_CMD%"=="" (
    %PY_SIM% run_sim.py --layout "%SELECTED%" --viewer --record --interactive
  ) else (
    %PY_SIM% run_sim.py --layout "%SELECTED%" --command "%USER_CMD%" --viewer --record --interactive
  )
)

if errorlevel 1 (
  echo 运行出错，请查看上方提示。
) else (
  echo.
  echo 仿真完成！本次全部结果（report.html / demo.gif / camera.png / summary.json）已归档至上方打印的 results\sim_... 文件夹内。
)
pause
