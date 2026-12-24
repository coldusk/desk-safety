@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [Desk-Safety] 正在运行全链路统一流水线并刷新总控展示门户...
py -3.11 run_pipeline.py
if %ERRORLEVEL% NEQ 0 (
    python run_pipeline.py
)
echo [Desk-Safety] 正在浏览器中打开 results\index.html ...
start "" "results\index.html"
