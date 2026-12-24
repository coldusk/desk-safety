@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo   desk-safety 环境自检工具（队友接手 / 迁移验收）
echo ============================================================
echo.

echo [1/4] 检查独立可执行程序 dist\DeskSafety.exe ...
if exist "dist\DeskSafety.exe" (
  echo   [OK] 已找到 dist\DeskSafety.exe（未装 Python 也可直接双击运行）
) else (
  echo   [提示] 未找到 dist\DeskSafety.exe，可运行 python app.py 或双击 build_exe.bat 重新打包
)
echo.

echo [2/4] 检查本机 Ollama 服务与推荐视觉模型 (qwen2.5vl:7b) ...
powershell -NoProfile -Command ^
  "try { $r = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3; $names = @($r.models | ForEach-Object { $_.name }); Write-Host ('  [OK] Ollama 服务已启动，已安装模型：' + ($(if ($names.Count) { $names -join ', ' } else { '无' }))); if ($names -contains 'qwen2.5vl:7b') { Write-Host '  [OK] 推荐模型 qwen2.5vl:7b 已就绪！' } else { Write-Host '  [注意] 尚未安装 qwen2.5vl:7b，请在终端执行：ollama pull qwen2.5vl:7b' } } catch { Write-Host '  [未启动] 未检测到本机 Ollama (http://127.0.0.1:11434)。请先启动 Ollama，或前往 https://ollama.com 安装。' }"
echo.

echo [3/4] 检查 Python 3.11+ 与 Pillow（源码运行 / 合并开发时使用） ...
python --version >nul 2>&1
if errorlevel 1 (
  echo   [提示] 未检测到 python 命令（若只使用 dist\DeskSafety.exe 可忽略此项）
) else (
  for /f "delims=" %%v in ('python --version 2^>^&1') do echo   [OK] %%v
  python -c "import PIL; print('  [OK] Pillow', PIL.__version__, '(大图压缩与EXIF矫正可用)')" 2>nul || echo   [提示] 未安装 Pillow（如需源码运行大图预处理，可执行 pip install pillow）
)
echo.

echo [4/4] 检查测试套件（若已安装 Python） ...
python --version >nul 2>&1
if not errorlevel 1 (
  python -m unittest discover -s tests
  if errorlevel 1 (
    echo   [失败] 单元测试未全部通过，请查看上方日志。
  ) else (
    echo   [OK] 全部单元测试通过！
  )
)
echo.
echo ============================================================
echo 下一步：直接双击 dist\DeskSafety.exe 或 启动桌面安全助手.bat 即可使用。
echo 合并到你原有项目请阅读根目录的《交付与合并指南.md》。
echo ============================================================
pause
