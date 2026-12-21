@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -3.11 -m unittest discover -s tests -v
if errorlevel 1 goto failed
py -3.11 evaluate.py
if errorlevel 1 goto failed
echo 检查通过。实验结果已保存到 results。
pause
exit /b 0
:failed
echo 检查失败，请查看上面的错误。
pause
exit /b 1
