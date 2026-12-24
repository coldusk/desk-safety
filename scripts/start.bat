@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -3.11 main.py --preset desk --command "把白色陶瓷水杯放到电脑左边" --output results/demo_task.json --report results/demo_task.md
if errorlevel 1 (
  echo 运行失败，请检查 Python 3.11 和上方错误。
) else (
  echo 运行完成。结果位于 results/demo_task.json 和 results/demo_task.md。
)
pause
