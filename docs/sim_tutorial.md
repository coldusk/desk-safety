# MuJoCo 3D 机械臂仿真、3D 布局编辑器与自定义物品全流程教程

> **本教程覆盖完整图形化链路**：环境准备（D 盘零 C 盘占用）→ **3D 可视化布局编辑器（三轴拖拽 + 物品树）** → **新增自定义物品（参数模板 / 导入 `.stl`/`.obj`）** → **三种水杯与运动前二次澄清** → **一键运行自定义布局仿真** → **获取 GIF/MP4 视频、曲线与 HTML 报告**。

---

## 0. 环境准备（首次或在新电脑上）

本项目在 D 盘已配好独立仿真环境 `D:\专业工程训练\desk-safety\.venv_sim`（`mujoco 4.2.0`、`numpy`、`pillow`，零 C 盘占用）。

新电脑一键部署命令：

```powershell
python -m venv .venv_sim
.\.venv_sim\Scripts\python.exe -m pip install --no-cache-dir -r requirements-sim.txt
.\.venv_sim\Scripts\python.exe -m unittest discover -s tests
# 预期输出：Ran 57 tests ... OK
```

---

## 1. 第一步：使用 3D 可视化桌面布局编辑器（免手改 JSON）

双击项目根目录的 **[启动布局编辑器.bat](file:///d:/专业工程训练/desk-safety/启动布局编辑器.bat)**，浏览器将自动打开纯离线 3D 桌面布局编辑器（无需外网）：

### 1.1 界面三栏操作指南
1. **左侧「物品库」**：
   - 顶部专门列出 **三种水杯**，一键点击即可部署到桌子中央（自动避开重叠）：
     - **🥤 敞口水杯（有水）**：顶面可见蓝色液面（`contains_liquid: true`），机械臂会直接触发防洒与电脑上方禁行柱；
     - **🫙 敞口水杯（空杯）**：顶面深灰无水（`contains_liquid: false`），按普通易碎物体搬运，无液体禁行柱；
     - **🫖 带盖水杯（需二次澄清）**：闭合杯盖+蓝色顶钮（`contains_liquid: null`），**机械臂开始运动前会主动停下发起二次人工澄清**！
   - 下方为电脑、插线板、手机、盆栽、纸盒、键盘、刀具等全部物体（含你新增的自定义物品）。
2. **右侧「物品树」与「属性面板」**：
   - 点击物品树中的任意物体（或在 3D 画面直接点物体），该物体中心即刻弹出 **三色操作轴（平移模式：红 X / 绿 Y / 蓝 Z 箭头；旋转模式：红 RX / 绿 RY / 蓝 RZ 3D 旋转环）**；
   - 在属性面板可修改颜色、液体状态、精确数值坐标 `X / Y / Z`、三轴旋转角度 `RX / RY / RZ (°)`（含 `Z +45°`、`Z +90°`、`↺ 归零` 快捷按钮）、删除物体，以及填写该布局的默认机械臂指令。
3. **中间「3D 交互桌面」**：
   - **平移 (`W`) / 旋转 (`E`) 双模式切换**：点击顶部工具栏或按键盘 `W` / `E` 切换：
     - **平移模式 (`W`)**：鼠标左键按住 **红 X / 绿 Y / 蓝 Z 箭头** 拖动，物体沿单轴平滑移动；
     - **旋转模式 (`E`)**：鼠标左键按住 **红 RX / 绿 RY / 蓝 RZ 旋转环** 拖动，物体绕对应轴旋转（按住 `Shift` 自动按 `15°` 步进吸附），碰撞检测、落桌高度与 MuJoCo 禁行区均自动按旋转后姿态精确适配；
   - **鼠标右键拖拽**：360° 旋转 3D 视角；**滚轮**缩放；顶部提供「默认斜视 / 正俯视 / 正前视」快捷视角；
   - 调整满意后，点击顶部 **「💾 保存当前 JSON」**（或「新建布局」/「另存为」），自动校验并写回 `data/sim_layouts/*.json`（非零旋转角度自动存为 `"rot": [rx, ry, rz]`）！

---

## 2. 第二步：通过界面新增自定义物品（支持参数模板与 `.stl`/`.obj` 导入）

在 3D 布局编辑器左下角点击 **「➕ 新增自定义物品」**，按弹窗填完参数点击保存，程序会自动写入 [data/object_catalog.json](file:///d:/专业工程训练/desk-safety/data/object_catalog.json) 并热重载中文指令词表，**立刻就能在物品库点击部署并在 MuJoCo 中抓取！**

### 新增物体的 3D 模型从哪来？（两种来源任选）

1. **方式 A：内置参数化 3D 模板（默认，零建模门槛）**
   - 在「3D 模型来源 / 形状模板」下拉框任选一种外形：`box`（长方体）、`cylinder`（圆柱体）、`sphere`（球体）、`mug`（敞口杯）、`lidded_mug`（带盖杯）、`bottle`（瓶状）、`laptop`、`power_strip`、`phone`、`plant`；
   - 填入真实 **长 X / 宽 Y / 高 Z（厘米）**、**默认颜色**、**质量（kg）**；
   - 勾选安全风险属性：**容器**、**电子设备**、**易碎**、**锐利**、**默认液体未知**。
2. **方式 B：导入自定义 `.stl` / `.obj` 3D 网格文件（进阶，支持 SolidWorks 等 CAD 导出）**
   - 下拉框选择 **「导入自定义 .stl / .obj 网格」**；
   - 选择本地 `.stl` 或 `.obj` 文件，设置缩放系数（SolidWorks 默认毫米单位转米填 `0.001`）；
   - 点击保存后，网格自动复制至 `data/meshes/`，MuJoCo 仿真会自动以真实 3D 网格加载渲染。

> **如何同步扩展/修改安全规则库？**
> 编辑 [data/rules.json](file:///d:/专业工程训练/desk-safety/data/rules.json) 中的 `parameters`（如 `min_clearance_m`、`max_tilt_deg`、`max_speed_m_s`）或新增规则。3D 仿真层 `sim/safety_zones.py` 采用参数驱动映射，改完规则下次仿真自动生效，无需修改仿真代码。

---

## 3. 第三步：一键运行自定义布局仿真（含运动前二次澄清与按键重演）

### 方式一：一键运行任意自定义布局（最推荐）
双击项目根目录的 **[运行自定义布局仿真.bat](file:///d:/专业工程训练/desk-safety/运行自定义布局仿真.bat)**：
1. 终端自动列出 `data\sim_layouts\` 下的所有布局（如 `default_detour.json`、`lidded_cup_clarify.json`、`crowded_desk.json` 及你新建的布局），**输入编号回车**；
2. **输入给机械臂的中文指令**（例如 `把带盖水杯放到电脑左边` 或 `把白色水杯放到电脑上方`，直接回车用默认指令）；
3. **运动前二次澄清（遇到带盖水杯时自动触发）**：
   - 机械臂启动前会先在终端暂停询问：
     - 输入 **`y`**（含液体）→ 自动生成防洒竖直约束 + 电脑上方红色禁行柱，3D A\* 零侵入绕行搬运；
     - 输入 **`n`**（空杯）→ 取消液体禁行约束，按普通易碎物体搬运；
     - 直接回车 → 保持静止取消运动；
4. **3D 实时窗口交互操作**：
   - 鼠标左键旋转视角、右键平移、滚轮缩放；
   - 动画结束后**窗口保持打开不自动关闭**；
   - 按 **`R` 键**随时复位并完整重演一遍；
   - 按 **`Space` 空格键**随时暂停/继续；
   - 点窗口右上角关闭或按 `ESC` 退出。

### 方式二：命令行高级用法（含接入本机 Ollama 真实视觉识别）
```powershell
# 1. 离线快速演示并录制 GIF + HTML 报告
.\.venv_sim\Scripts\python.exe run_sim.py --layout data/sim_layouts/lidded_cup_clarify.json --command "把带盖水杯放到电脑左边" --interactive --viewer --record

# 2. 接入本机 Ollama (qwen2.5vl:7b) 实时识别虚拟相机拍图
$env:VLM_PROTOCOL = 'ollama'
$env:VLM_API_URL  = 'http://127.0.0.1:11434/api/chat'
$env:VLM_MODEL    = 'qwen2.5vl:7b'
.\.venv_sim\Scripts\python.exe run_sim.py --layout data/sim_layouts/default_detour.json --command "把白色水杯放到电脑左边" --vlm --interactive --viewer --record

# 3. 危险拦截对照（放电脑上方或堆叠在易碎手办上 -> blocked，机械臂零运动）
.\.venv_sim\Scripts\python.exe run_sim.py --layout data/sim_layouts/default_detour.json --command "把白色水杯放到电脑上方" --record

# 4. 锋利物品安全收纳（自动偏移抓取手柄端 + 夹爪偏航角自适应 + 绕行电脑与易碎品）
.\.venv_sim\Scripts\python.exe run_sim.py --layout data/sim_layouts/sharp_tool_safety.json --command "把小刀放到盒子左边" --interactive --viewer --record

# 5. 多步有序任务（先做原子级安全预检，任一步危险则整链零运动中止；全部安全则连续执行）
.\.venv_sim\Scripts\python.exe run_sim.py --layout data/sim_layouts/default_detour.json --command "先把白色水杯放到电脑左边，再把纸盒放到电脑前面" --viewer --record
```

---

## 4. 第四步：获取视频、动画、曲线图与轨迹结果

每次运行仿真后，所有结果自动归档至独立子文件夹 `results/sim_<布局名>_<YYYYMMDD_HHMMSS>/`（不散落在外层目录）：

| 输出文件 | 内容与用途 |
|---|---|
| `report.html` | **一站式答辩报告（双击浏览器打开）**：含虚拟相机图、3D 运动动画 GIF、6 轴关节角曲线 $q_1\sim q_6$、水杯倾角监控曲线、3D A\* vs 无规则直线对比图与规则审计 |
| `demo.gif` | **3D 搬运动画 GIF**（含红色禁行柱与绿色规划航点），可直接拖入 PPT 播放 |
| `camera.png` | 虚拟 RGB-D 相机拍图（无机械臂遮挡的俯斜视角） |
| `trajectory.json` | 标准 ROS2 风格 `JointTrajectory` JSON（6 轴转角随时间序列） |
| `summary.json` | 量化指标汇总（IK 误差 mm、搬运及全阶段最大倾角 °、落地最终倾角 °、全阶段禁行区侵入点数、放置误差 m） |

### GIF 一键转高清 MP4 视频
```powershell
ffmpeg -y -i results/sim_default_detour.gif -movflags faststart -pix_fmt yuv420p -vf "scale=trunc(iw/2)*2:trunc(ih/2)*2" results/sim_default_detour.mp4
```

---

## 5. 常见问题速查

| 现象 | 解决方法 |
|---|---|
| 编辑器里物体显示红色 `⚠️` | 物体超出桌面有效框、超出机械臂可达半径（0.22–0.66 m）或与其他物体重叠，拖动 X/Y 轴微调至绿色「位置合法」即可保存 |
| `3D A* 未能在当前桌面约束下找到无碰撞路径` | 多个电子设备的红色禁行柱封死了绕行通道，用布局编辑器把其中一个电子设备往边角移动 5–10 cm 即可 |
| 仿真窗口结束后如何重播 | 直接按键盘 **`R`** 键即可重新播放，按 **`Space`** 可暂停/继续 |
