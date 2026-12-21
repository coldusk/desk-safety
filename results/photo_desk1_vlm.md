# 桌面操作任务规范

指令：把水杯放到电脑左边
状态：需要澄清
来源：vlm_inference
耗时：9213.41 ms

动作：place；目标：obj1；目的地：obj2；方向：left

## 需要处理的信息

- 请确认目标容器是否含液体；当前已保守生成保持竖直的约束。

## 建议步骤

尚未生成步骤，先解决澄清或禁止项。

## 安全约束

- WORKSPACE：运动前验证工作空间、坐标标定及急停（obj1 → 任务）
  - 依据：机器人运行必须另行配置工作空间和实机急停。
  - 参数：{"requires_calibration": true, "requires_emergency_stop": true}
  - 来源：依据原项目场景重建的教学初值，未经机器人、夹爪或物体实测标定。
- LIQUID_UPRIGHT：保持容器竖直，限制速度和加速度（obj1 → 任务）
  - 依据：容器内液体状态未知，先按潜在含液体约束。
  - 参数：{"max_tilt_deg": 10, "max_speed_m_s": 0.05, "max_acceleration_m_s2": 0.1}
  - 来源：依据原项目场景重建的教学初值，未经机器人、夹爪或物体实测标定。
- FRAGILE_GENTLE：采用轻柔夹持，夹持力须经实机标定（obj1 → 任务）
  - 依据：易碎属性或玻璃/陶瓷材质匹配。
  - 参数：{"force_policy": "gentle", "force_limit_n": null, "requires_force_calibration": true}
  - 来源：依据原项目场景重建的教学初值，未经机器人、夹爪或物体实测标定。
- AVOID_CONTACT：避开非目标物体并保留安全间距（obj1 → obj2）
  - 依据：场景中非目标物体按不可主动碰触处理。
  - 参数：{"min_clearance_m": 0.1, "allow_contact": false}
  - 来源：依据原项目场景重建的教学初值，未经机器人、夹爪或物体实测标定。
- LIQUID_ELECTRICAL：携带潜在液体时禁止穿越电子设备上方（obj1 → obj2）
  - 依据：潜在液体与电子设备的组合风险。
  - 参数：{"forbidden_relation": "above", "min_clearance_m": 0.15}
  - 来源：依据原项目场景重建的教学初值，未经机器人、夹爪或物体实测标定。
- AVOID_CONTACT：避开非目标物体并保留安全间距（obj1 → obj3）
  - 依据：场景中非目标物体按不可主动碰触处理。
  - 参数：{"min_clearance_m": 0.1, "allow_contact": false}
  - 来源：依据原项目场景重建的教学初值，未经机器人、夹爪或物体实测标定。

## 使用限制

- 仅输出待审核任务规范，不执行机器人动作。
- 无深度、标定和轨迹碰撞检测，不能推导真实可达性。
- 数值为教学初值，不构成实机安全认证；图像左右按观察者视角解释。
