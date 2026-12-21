# 真实桌面照片（Photo Scenes）

本目录存放从 Wikimedia Commons 获取的**真实桌面照片**及对应人工标注，用于补充题目要求的「桌面场景图像」输入与演示视频素材。所有照片均为自由许可，可再分发。

## 照片与许可

| 文件 | 内容 | 许可 | 作者 / 来源 |
|---|---|---|---|
| `photo_desk1.jpg` | 俯拍白色桌面：银色笔记本 + 白色陶瓷马克杯（含液体）+ 绿植 | CC BY 2.0（需署名） | Shixart1985，[Commons 文件页](https://commons.wikimedia.org/wiki/File:Working_at_a_desk_with_a_laptop_coffee_cup_and_a_plant_on_a_white_surface.jpg) |
| `photo_desk2.jpg` | 俯拍木桌：银色笔记本 + 白色咖啡杯 + 黑色手机 + 盆栽 + 笔记本 | CC0（公有领域） | rawpixel（Pexels），[Commons 文件页](https://commons.wikimedia.org/wiki/File:Macbook_Pro_On_Desk_(28217827677).jpg) |
| `photo_desk3.jpg` | 斜拍白色桌面：纸杯（含液体）+ 白色笔记本 + 白盆绿植 | CC0（公有领域） | www.Pixel.la Free Stock Photos，[Commons 文件页](https://commons.wikimedia.org/wiki/File:Coffee-desk-laptop-notebook_(24244320481).jpg) |
| `photo_desk4.jpg` | 真实工位桌面：带盖白色搪瓷/陶瓷杯 + 通电插线板 + 黑色笔记本 + 白色机械键盘 + 显示器 | 项目自拍实测 | 课程团队实拍（1920×1440） |
| `photo_desk5.jpg` | 真实工位桌面：深色半透明塑料水瓶 + 透明玻璃罐 + 机械键盘 + 显示器 | 项目自拍实测 | 课程团队实拍（1920×1440） |

> CC BY 2.0 的照片在报告与视频中保留署名；CC0 照片无需署名但在此一并记录来源。

## 标注文件

- `scene_desk1.json` / `scene_desk2.json` / `scene_desk3.json`：对应照片的人工标注，格式与 `examples/scene.json` 一致，`bbox` 为相对该照片宽高的归一化 `[x1,y1,x2,y2]`。
- 标注由人工完成（先看图再标），用于离线演示；接入视觉模型后可由模型自动提取并与人工标注比对。

## 用照片运行

离线（人工标注，无需模型）：

```powershell
py -3.11 main.py --scene data/photos/scene_desk1.json --scene-image data/photos/photo_desk1.jpg --command "把水杯放到电脑左边" --html results/photo_desk1.html
```

在线（接入视觉模型后）：

```powershell
py -3.11 main.py --image data/photos/photo_desk1.jpg --command "把水杯放到电脑左边" --html results/photo_desk1_vlm.html
```

`--scene-image` 仅用于把对应照片叠加到 HTML 可视化中；分析本身仍使用 `--scene` 的人工标注。
