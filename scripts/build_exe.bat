@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在使用 PyInstaller 打包独立可执行文件 dist\DeskSafety.exe ...
python -m PyInstaller --noconfirm --clean --onefile --name DeskSafety ^
  --hidden-import tkinter --hidden-import tkinter.filedialog ^
  --add-data "data\rules.json;data" ^
  --add-data "data\scenes.json;data" ^
  --add-data "data\images;data\images" ^
  app.py
if errorlevel 1 (
  echo 打包失败，请确认已安装 PyInstaller (pip install pyinstaller)。
  pause
  exit /b 1
)
echo 打包成功！独立程序位于 dist\DeskSafety.exe，可直接压缩发给他人解压双击运行。
pause
