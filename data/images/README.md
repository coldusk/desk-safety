# 场景图像说明

本目录中的 PNG 为**合成示意图**（由 tools/generate_scene_images.py 生成），用于离线演示、HTML 可视化叠加与报告插图，**不是真实相机照片**。

物体矩形框与 data/scenes.json 中同名场景的 bbox 归一化坐标一致，因此 safety/visualize.py 生成的 HTML 能把包围框精确叠加到这些图上。

接入真实桌面照片时，用 `main.py --image 照片路径 --command 指令` 并配置视觉模型，即可替换这里的合成图，无需修改任何代码。
