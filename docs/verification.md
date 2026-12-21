# 交付验证记录

> **文档定位**：本文档承载**交付验证记录**——测试与评估的通过情况、产物清单、明确未验证项，用于交付验收与追溯。
> **不承载**：设计说明（见 design.md）、后续计划（见 next_steps.md）。
> **读者**：验收人、指导教师。
> **更新时机**：每次交付或重大变更后更新。

验证日期：2026 年 11 月 5 日。环境：Windows、Python 3.11。当前版本交付命令行程序、数据、文档、HTML 可视化与演示视频，不包含后台网页服务和 HTTP 服务。

- 自动测试：35 项全部通过，覆盖核心规则、场景校验、文件输入输出、命令行子进程入口、可视化输出、两种模型协议模拟及错误处理。
- 离线评估：15 个启用规则的固定样例全部符合预期，16 个必需规则实例无缺失。
- 规则消融：关闭规则时状态正确率为 73.3%，启用后为 100%；仅表示固定开发回归集的结果。
- Python compileall：通过。
- 默认示例：实际生成 results/demo_task.json、demo_task.md 与 demo_task.html。
- 风险任务：实际生成 results/blocked.json / blocked.md / blocked.html，状态为 blocked。
- 真实照片：data/photos/ 下 3 张自由许可照片，人工标注包围框经目视核对对齐；实际生成 photo_desk1.html、photo_desk2_blocked.html、photo_desk3.html。
- 演示视频：tools/make_demo_video.py 实际生成 results/demo_video.mp4（31 秒、1280×720、H.264，6 个镜头）。

结果可通过 check.bat 或 README 中的命令复现。开发回归集不是独立测试集，不能将其通过率当作真实视觉识别精度。

当前没有配置实际视觉模型，图片识别仅完成协议模拟与命令行集成测试，尚未实测真实识别效果和推理耗时；模型接入方法见 docs/model_service.md。程序输出待审核任务规范，不执行机器人动作。
