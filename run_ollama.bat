@echo off
chcp 65001 >nul
cd /d "%~dp0"
set VLM_PROTOCOL=ollama
set VLM_API_URL=http://127.0.0.1:11434/api/chat
set VLM_MODEL=qwen2.5vl:7b
set VLM_TIMEOUT=180
set VLM_RETRIES=1
echo 正在使用本机 Ollama (%VLM_MODEL%) 分析真实桌面照片...
python main.py --image data/photos/photo_desk1.jpg --command "把水杯放到电脑左边" --output results/photo_desk1_vlm.json --report results/photo_desk1_vlm.md --html results/photo_desk1_vlm.html
if errorlevel 1 (
  echo 运行失败，请确认 Ollama 服务已启动且已安装 %VLM_MODEL%。
) else (
  echo 运行完成！结果位于 results/photo_desk1_vlm.json、.md 和 .html。
)
pause
