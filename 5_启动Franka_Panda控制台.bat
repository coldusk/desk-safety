@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo   Franka Emika Panda 7-DOF + 双 RGB-D 点云 PCA 感知 Web 控制台
echo ============================================================
echo [Desk-Safety] 正在启动 panda_web.py（监听 http://127.0.0.1:8766/）...
start "" "http://127.0.0.1:8766/"
py -3.11 -c "import mujoco" >nul 2>&1
if errorlevel 1 (
  echo [Desk-Safety] 使用 WSL MuJoCo 环境启动 Franka Panda Web 控制台...
  wsl env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY MUJOCO_GL=egl /home/tzt/miniconda3/bin/python "/mnt/d/大学/大四/学习/专业工程训练/desk-safety/panda_web.py" --no-browser
) else (
  py -3.11 panda_web.py --no-browser
)
if errorlevel 1 (
  echo 启动失败，请检查 WSL MuJoCo 环境或端口 8766 是否被占用。
  pause
)
