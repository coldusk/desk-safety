@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "dist\DeskSafety.exe" (
  start "" "dist\DeskSafety.exe"
  exit /b 0
)
echo [Desk-Safety] 正在启动图像安全助手 Web 工作台...
py -3.11 app.py
if errorlevel 1 (
  python app.py
)
if errorlevel 1 (
  echo 启动失败，请确认已安装 Python 3.11 或直接运行 dist\DeskSafety.exe。
  pause
)
