# 模型服务提供说明

> **文档定位**：本文档承载**模型服务提供说明**——接口契约、两种协议、三种提供方式（本机/云端/自建）、配置与验收、排错与安全。
> **不承载**：规则逻辑（见 design.md）、实验数据（见 experiment_report.md）。
> **读者**：负责接入视觉模型的人。
> **适用范围**：在线识别模式（`main.py --image`）；离线模式（`--preset` / `--scene`）不需要模型服务。
> **对应代码**：`safety/provider.py`。

本文档说明**如何为本系统提供一个视觉语言模型（VLM）服务**：需要满足什么接口、怎么配置、怎么验证、怎么排错。全文只描述本程序实际使用的契约，不引入额外依赖。

---

## 1 系统如何调用模型

### 1.1 调用链路

```
main.py --image 照片.jpg --command "把水杯放到电脑左边"
        │  读取图片 → base64 → data URL（仅 PNG/JPEG，≤ 6 MB）
        ▼
safety.provider.recognize()
        │  按 VLM_PROTOCOL 组装请求 → 发往 VLM_API_URL
        ▼
视觉模型服务（Ollama / OpenAI 兼容 / 自建推理服务）
        │  返回 JSON：{"scene": {...}, "task": {...}}
        ▼
safety.core 校验 → 目标匹配 → 规则库 → 结构化结果
```

模型只负责**提取事实**（物体属性、任务字段），安全约束全部由本项目的规则库生成，模型不能直接指定安全参数。

### 1.2 环境变量契约

| 变量 | 必填 | 取值 | 说明 |
|---|---|---|---|
| `VLM_PROTOCOL` | 否 | `ollama` / `chat_completions` | 默认 `chat_completions` |
| `VLM_API_URL` | **是** | 完整接口地址 | 远程必须 HTTPS；`localhost/127.0.0.1/::1` 可用 HTTP |
| `VLM_MODEL` | **是** | 模型名 | 必须与已安装/已开通的模型完全一致 |
| `VLM_API_KEY` | 云端必填 | 密钥 | 以 `Authorization: Bearer <key>` 发送；本机 Ollama 可省略 |
| `VLM_TIMEOUT` | 否 | 5–600 的整数（秒） | 单次请求超时，默认 90；本机大模型首次加载慢时可调大 |

约束（代码中硬性检查）：

- 地址必须是不含用户名/密码的 HTTP(S) URL；
- 远程服务只允许 HTTPS（防止密钥明文传输）；
- 不跟随重定向（防止凭据被转发到其他主机）；
- 单次请求默认超时 90 秒（`VLM_TIMEOUT` 可调）；响应体上限 2 MB；
- 图片仅接受 PNG/JPEG，单张 ≤ 6 MB。

### 1.3 两种协议的请求格式

**A. Ollama 原生协议**（`VLM_PROTOCOL=ollama`）

```json
{
  "model": "qwen2.5vl:7b",
  "stream": false,
  "format": "json",
  "options": {"temperature": 0, "num_ctx": 8192},
  "messages": [
    {"role": "system", "content": "<内置场景/任务提示词>"},
    {"role": "user", "content": "把水杯放到电脑左边", "images": ["<base64>"]}
  ]
}
```

响应读取：`response.message.content`。

**B. OpenAI 兼容协议**（`VLM_PROTOCOL=chat_completions`）

```json
{
  "model": "qwen-vl-max",
  "stream": false,
  "messages": [
    {"role": "system", "content": "<内置场景/任务提示词>"},
    {"role": "user", "content": [
      {"type": "text", "text": "把水杯放到电脑左边"},
      {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,<...>"}}
    ]}
  ]
}
```

响应读取：`response.choices[0].message.content`。

> 提示词由 `safety/provider.py` 内置，要求模型**只输出一个 JSON 对象**，不允许输出解释文字。模型返回 ```json 代码块时会自动剥离。

### 1.4 模型必须返回的 JSON 结构

```json
{
  "scene": {
    "objects": [
      {
        "id": "obj1",
        "category": "cup",
        "color": "white",
        "material": "ceramic",
        "contains_liquid": true,
        "fill_level": "partial",
        "fragile": true,
        "electrical": false,
        "sharp": false,
        "bbox": [0.12, 0.36, 0.28, 0.73],
        "evidence": "可见杯口与液面"
      }
    ]
  },
  "task": {
    "action": "place",
    "target_query": "白色陶瓷水杯",
    "destination_query": "电脑",
    "direction": "left"
  }
}
```

字段枚举（不符合会被校验拒绝）：

| 字段 | 允许值 |
|---|---|
| `action` | `pick` / `place` / `touch` / `unknown` |
| `direction` | `left` / `right` / `above` / `below` / `front` / `behind` / `near` / `null` |
| `category` | `cup` / `bottle` / `laptop` / `box` / `tissue` / `power_strip` / `knife` / `plant` / `phone` / `bowl`，或任意英文类别 |
| `color` | `white` / `red` / `blue` / `green` / `black` / `silver` / `brown` / `yellow` / `unknown` |
| `material` | `ceramic` / `glass` / `plastic` / `metal` / `paper` / `wood` / `unknown` |
| `contains_liquid` / `fragile` / `electrical` / `sharp` | `true` / `false` / `null`（未知必须 `null`） |
| `fill_level` | `empty` / `partial` / `full` / `unknown` |

`bbox` 为相对图像宽高的归一化 `[x1,y1,x2,y2]`，可省略。`contains_liquid` 与 `fill_level` 不得冲突（如 `true` + `empty` 会被拒绝）。

---

## 2 三种提供方式

### 方式 A：本机 Ollama（推荐，无需密钥）

适合单机开发与答辩演示。Windows 安装包即装即用，不需要 WSL/Docker。

```powershell
# 1) 安装 Ollama：https://ollama.com/download
#    若 C 盘紧张，安装时改到 D:\Ollama，并把模型目录迁到数据盘
[Environment]::SetEnvironmentVariable('OLLAMA_MODELS', 'D:\ollama-models', 'User')
New-Item -ItemType Directory -Force D:\ollama-models | Out-Null

# 2) 重启终端后拉取视觉模型（约 5–6 GB）
ollama pull qwen2.5-vl:7b

# 3) 确认服务
ollama list
curl.exe -s http://127.0.0.1:11434/api/tags

# 4) 配置并运行本项目
$env:VLM_PROTOCOL = 'ollama'
$env:VLM_API_URL  = 'http://127.0.0.1:11434/api/chat'
$env:VLM_MODEL    = 'qwen2.5-vl:7b'
py -3.11 main.py --image data/photos/photo_desk1.jpg --command "把水杯放到电脑左边" --html results/photo_desk1_vlm.html
```

> 磁盘提示：Ollama 默认把模型放在 `C:\Users\<用户>\.ollama\models`。C 盘空间不足时，务必先设 `OLLAMA_MODELS` 再拉模型；已拉取的可把整个 `models` 目录移动后改环境变量。

### 方式 B：云端 OpenAI 兼容 API

适合没有独显或不想本地下载模型的场景；图片会发送到服务商。

**阿里云 DashScope（通义千问 VL）**

```powershell
$env:VLM_PROTOCOL = 'chat_completions'
$env:VLM_API_URL  = 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
$env:VLM_MODEL    = 'qwen-vl-max'
$env:VLM_API_KEY  = 'sk-你的密钥'
```

**智谱 GLM-4V**

```powershell
$env:VLM_PROTOCOL = 'chat_completions'
$env:VLM_API_URL  = 'https://open.bigmodel.cn/api/paas/v4/chat/completions'
$env:VLM_MODEL    = 'glm-4v-plus'
$env:VLM_API_KEY  = '你的密钥'
```

**Moonshot（Kimi 视觉）**

```powershell
$env:VLM_PROTOCOL = 'chat_completions'
$env:VLM_API_URL  = 'https://api.moonshot.cn/v1/chat/completions'
$env:VLM_MODEL    = 'moonshot-v1-8k-vision-preview'
$env:VLM_API_KEY  = '你的密钥'
```

> 模型名与接口地址会随服务商更新，以对方文档为准；本程序只要求「OpenAI 兼容 + 支持 `image_url`」。

### 方式 C：自建推理服务（内网/私有化）

只要服务实现 OpenAI 兼容的 `/v1/chat/completions` 并支持图片，即可直接接入：

| 方案 | 典型地址 | 说明 |
|---|---|---|
| vLLM | `http://内网IP:8000/v1/chat/completions` | 多卡部署，吞吐高 |
| llama.cpp server | `http://内网IP:8080/v1/chat/completions` | 量化模型，CPU/GPU 均可 |
| LM Studio | `http://127.0.0.1:1234/v1/chat/completions` | 桌面端一键加载 |
| Xinference | `http://内网IP:9997/v1/chat/completions` | 多模型管理 |

注意：若使用内网 HTTP 地址，`127.0.0.1/localhost/::1` 之外的主机会被「远程必须 HTTPS」规则拒绝。内网部署建议加反向代理上 TLS，或在本机做端口转发到 `127.0.0.1`。

---

## 3 模型选型与资源参考

| 模型 | 参数量 | 量化后显存/内存 | 适用 |
|---|---|---|---|
| `qwen2.5-vl:7b` | 7B | ≈ 5–6 GB | 8 GB 显存可跑，中文强，推荐 |
| `llava:7b` | 7B | ≈ 5 GB | 通用英文场景 |
| `minicpm-v` | 8B | ≈ 6 GB | 中文 OCR/细节较强 |
| `qwen2.5-vl:32b` / 更大 | 32B+ | ≥ 20 GB | 需 24 GB 以上显存或云端 |

经验值（RTX 4060 Laptop 8 GB）：7B 视觉模型单张图约 2–6 秒；显存不足时自动部分回落到 CPU，会变慢到 10–30 秒，但仍可用。

---

## 4 配置与验收

### 4.1 最小验证命令

```powershell
py -3.11 main.py --image data/photos/photo_desk3.jpg --command "拿起水杯"
```

### 4.2 验收标准

| 检查项 | 通过标准 |
|---|---|
| 连通性 | 无「连接失败/超时」 |
| 协议 | 无「响应不符合所选协议」 |
| 输出合法性 | 无「未返回有效 JSON」 |
| 结果来源 | JSON 中 `source` 为 `vlm_inference` |
| 场景内容 | `scene.objects` 非空且字段通过校验 |
| 稳定复现 | 同一图片连续运行 3 次均成功 |

失败时程序退出码为 1，错误写入 stderr，**不会**用预置结果伪装成功。

### 4.3 一次完整的冒烟测试脚本

```powershell
$env:VLM_PROTOCOL = 'ollama'
$env:VLM_API_URL  = 'http://127.0.0.1:11434/api/chat'
$env:VLM_MODEL    = 'qwen2.5-vl:7b'
foreach ($c in @('把水杯放到电脑左边', '把水杯放到电脑上方', '拿起水杯')) {
  py -3.11 main.py --image data/photos/photo_desk1.jpg --command $c --output "results/smoke_$([guid]::NewGuid().ToString('N').Substring(0,6)).json"
}
```

预期：第一条 `ready_for_review` 或 `needs_clarification`，第二条 `blocked`，第三条 `ready_for_review`（以模型实际识别属性为准）。

---

## 5 常见问题排错

| 现象 | 原因 | 处理 |
|---|---|---|
| `尚未配置视觉模型` | 环境变量未设或不在当前窗口 | 在当前 PowerShell 重新设置并确认 |
| `模型服务地址必须为不含用户名和密码的 HTTP(S) URL` | URL 带账号密码或不是完整地址 | 用纯接口地址 |
| `远程模型服务请使用 HTTPS` | 非本机地址用了 http | 换 https 或本机转发 |
| `模型服务返回 HTTP 401/403` | 密钥错误/过期/无权限 | 核对 Key 与模型开通状态 |
| `模型服务返回 HTTP 404` | 地址不是完整接口，或模型名错 | 确认 `/v1/chat/completions` 与模型名 |
| `模型服务响应不符合所选协议` | 用了错误协议 | Ollama 用 `ollama`，其余用 `chat_completions` |
| `模型未返回有效 JSON` | 模型没按提示词输出 JSON | 换模型/重试；可先离线标注 |
| `模型服务连接失败或超时` | 服务未启动/端口错/网络不通 | `ollama serve`、检查端口 |
| `图片不能超过 6 MB` | 图片过大 | 压缩或换图 |
| `图片须为 PNG/JPEG 文件` | 格式不支持 | 转成 JPG/PNG |

---

## 6 安全与合规

- 密钥只从**当前进程环境变量**读取，程序不落盘、不写日志、不读 `.env`；
- 远程强制 HTTPS，且不跟随重定向，降低密钥泄露风险；
- 使用云端服务时，桌面照片与指令会发送给服务商，请确认数据合规；涉密场景请用本机/内网部署；
- 模型输出只作为「事实提取」，安全结论由规则库给出，模型无法绕过禁止项。

---

## 7 验收清单（自检）

- [ ] 已确定提供方式（本机 / 云端 / 自建）
- [ ] `VLM_PROTOCOL`、`VLM_API_URL`、`VLM_MODEL` 已设置且在当前窗口可见
- [ ] 云端已设置 `VLM_API_KEY`
- [ ] 服务端口可访问（本机 `ollama list` 正常）
- [ ] 模型支持图片输入（不是纯文本模型）
- [ ] `main.py --image` 冒烟测试通过，`source=vlm_inference`
- [ ] 同一图片连续 3 次成功
- [ ] 记录模型名称/版本、量化方式、硬件与平均耗时，供实验报告使用

---

## 附：与离线模式的关系

| 模式 | 输入 | 是否需要模型 | 用途 |
|---|---|---|---|
| `--preset` | 预置标注 | 否 | 演示、回归 |
| `--scene` | 人工标注 JSON（可配 `--scene-image`） | 否 | 离线实验、真实照片标注验证 |
| `--image` | 原始照片 | **是** | 在线识别、真实模型实验 |

三种模式共用同一套校验、匹配、规则与输出结构，因此离线结果可作为在线结果的对照基线。
