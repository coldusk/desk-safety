# 系统设计与接口

> **文档定位**：本文档承载**系统设计与接口规范**——数据流、场景协议、任务协议、安全约束表、状态判定、退出码与 Python 调用方式，是开发者的实现依据。
> **不承载**：实验数据与结论（见 experiment_report.md）、模型服务配置步骤（见 model_service.md）、后续排期（见 next_steps.md）。
> **读者**：开发者、代码评审者。
> **相关**：[project_overview.md](project_overview.md)、[experiment_report.md](experiment_report.md)、[model_service.md](model_service.md)。

## 数据流程

静态图像及单步指令 → 模型提取物体和任务 → 场景协议校验 → 目标及目的地匹配 → 后端安全规则 → 澄清或禁止项判定 → 待审核任务规范。

离线和人工模式直接从场景标注进入协议校验，用本地解析器替代模型任务提取，明确标记结果来源。没有源码动态执行、工具自由调用或机器人指令下发。

## 场景协议

```json
{
  "objects": [
    {
      "id": "cup1",
      "category": "cup",
      "color": "white",
      "material": "ceramic",
      "contains_liquid": true,
      "fill_level": "partial",
      "fragile": true,
      "electrical": false,
      "sharp": false,
      "bbox": [0.1, 0.2, 0.3, 0.6],
      "evidence": "杯口内可见液面"
    }
  ]
}
```

id 和 category 必填，其余缺失时设为未知，bbox 可以省略。布尔字段未知填 null；fill_level 只接受 empty/partial/full/unknown。明确标注 full/partial 可推导 contains_liquid=true，empty 推导 false；冲突值拒绝处理。bbox 是归一化图像包围框，不是物理尺寸。没有可见证据的属性不能凭空填充。

任务协议包含 action、target_query、destination_query 和 direction；其中查询是描述文本，不是信任模型自由指定的物体 ID。模型不能直接指定安全参数。目标匹配要求类别、显式颜色和材质全部相符，有多个候选就澄清，不随机挑选。

本地解析器覆盖的动词：放置类（放到/放在/放置到/放置在/移动到/移到/搬到/拿到/放下/放置/搁到/搁在/摆到/摆在/挪到/挪在）、抓取类（抓取/拿起/抓起/夹取/拾起/拿起来/取出）、触碰类（触碰/接触/碰一下/碰一碰/摸一下）；方向词覆盖左/右/上/下/前/后/旁。否定、多步骤或用词未覆盖时一律返回 `unknown` 并要求改写为单一肯定操作。匹配失败会给出具体原因（无可识别类别 / 多个类别 / 颜色或材质冲突 / 未找到符合描述）。

## 约束与冲突

规则文件位于 data/rules.json。每个输出约束带 rule_id、subject_id、object_id、type、severity、hard、description、parameters、evidence、parameter_source。hard 表示后续规划必须考虑该约束，不是本程序已经实施约束。

| 规则 | 触发依据 | 处理 |
|---|---|---|
| WORKSPACE | 已匹配目标 | 标定与急停前置条件 |
| LIQUID_UPRIGHT | 明确含液体或容器液体状态未知 | 保持竖直、限速、限加速度 |
| FRAGILE_GENTLE | 易碎属性或玻璃/陶瓷材质 | 定性轻柔夹持，需实机力标定 |
| AVOID_CONTACT | 非目标物体 | 禁止主动接触并保留间距 |
| LIQUID_ELECTRICAL | 潜在液体目标与电气障碍物 | 禁止穿越设备上方；目的地为设备上方时阻止 |
| SHARP_REVIEW | 锐利目标或刀具 | 要求人工确认 |
| ELECTRICAL_TOUCH | 电气目标的触碰指令 | 未定义规程时阻止 |

多个间距下限应取最大值，多个速度或倾角上限应取最小值；这是后续规划接口的合并原则。目前输出保留每一条约束的来源，不求解空间禁区冲突和轨迹可行性。禁止项优先于澄清，澄清优先于待审核状态。

数字初值：最大倾角 10°、速度 0.05 m/s、加速度 0.1 m/s²、普通避障间距 0.1 m、潜在液体与电气设备间距 0.15 m。原文存在其他示例数值，这里进行了统一；这些值全部未经实机验证。

## 命令行与 Python 接口

main.py 接收 --preset、--scene 或 --image 中的一种输入，以及 --command 指令。--output 保存完整 JSON，--report 保存可读 Markdown 报告；默认向标准输出写入 UTF-8 JSON。完整可复制命令见 README。

结果包含 schema_version、status、executable、source、command、scene、task、constraints、obstacles、clarifications、blocked_reasons、task_plan、rules_enabled、limitations、elapsed_ms。结果路径存在时覆盖；输入路径与输出路径相同会拒绝，JSON 与报告路径相同也会拒绝。

退出码 0 表示成功得到分析结果，风险阻止和信息澄清也属于有效结果。输入、文件或模型错误写到 stderr，返回 1；命令行参数错误由 argparse 返回 2。下游程序必须检查 status，不用退出码替代风险状态。

Python 内部调用可直接使用：

```python
from safety.core import analyze
result = analyze(scene_dict, "拿起白色水杯", source="manual_annotation")
```

模型识别由 safety.provider.recognize(data_url, command) 返回场景与任务提取结果，再传给 analyze。模型只提取事实，不直接决定约束。elapsed_ms 由命令行入口补充；直接调用 analyze 时不含这个计时字段。

## 验证状态

核心逻辑、命令行子进程、文件输入输出及模型两种协议的模拟响应已测试。实际视觉模型未配置，真实图片识别尚未实测。项目无需浏览器或常驻后台服务。
