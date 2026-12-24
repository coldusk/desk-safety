"""核心逻辑：场景校验、任务解析、目标匹配与安全约束生成。

设计原则：
- 模型只提取事实（scene / task），安全约束全部来自 data/rules.json，模型无法绕过禁止项；
- 目标匹配要求类别、颜色、材质全部相符，歧义或缺失一律澄清，不做回退猜测；
- 未知属性保留 None 而不臆测；状态判定优先 blocked，其次 needs_clarification。
"""
import copy
import hashlib
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
RULES_FILE = ROOT / "data" / "rules.json"
CATALOG_FILE = ROOT / "data" / "object_catalog.json"


class InputError(ValueError):
    """输入、配置或文件不合法。"""


STATUS_READY = "ready_for_review"
STATUS_CLARIFY = "needs_clarification"
STATUS_BLOCKED = "blocked"

# 否定 / 多步骤指令不进入解析，要求用户拆成单一肯定操作。
MULTI_STEP_PATTERN = re.compile(r"不要|别|禁止|然后|接着|再把|同时|以及|并且|和|、|与|再拿|再放")
# 动作词表：长的放在前面，避免被短的提前匹配。
PLACE_VERBS = re.compile(r"放置到|放置在|放到|放在|移动到|移到|搬到|拿到|放下|放置|搁到|搁在|摆到|摆在|挪到|挪在")
PICK_VERBS = re.compile(r"抓取|拿起|抓起|夹取|拾起|拿起来|取出")
TOUCH_VERBS = re.compile(r"触碰|接触|碰一下|碰一碰|摸一下")

ALIASES = {
    "cup": ["水杯", "杯子", "陶瓷杯", "马克杯", "玻璃杯", "咖啡杯", "纸杯", "茶杯", "杯", "mug", "cup"],
    "bottle": ["水瓶", "瓶子", "饮料瓶", "可乐瓶", "瓶", "bottle"],
    "laptop": ["笔记本电脑", "笔记本", "电脑", "laptop"],
    "box": ["纸盒", "纸箱", "盒子", "box"],
    "tissue": ["抽纸", "纸巾", "tissue"],
    "power_strip": ["插线板", "插排", "电源板", "power_strip"],
    "knife": ["刀具", "小刀", "刀", "knife"],
    "plant": ["盆栽", "植物", "绿植", "花盆", "plant"],
    "phone": ["手机", "phone"],
    "bowl": ["碗", "bowl"],
    "keyboard": ["机械键盘", "键盘", "keyboard"],
    "monitor": ["电脑屏幕", "显示器", "屏幕", "monitor"],
    "calculator": ["计算器", "calculator"],
    "screwdriver": ["螺丝刀", "改锥", "screwdriver"],
    "pen": ["铅笔", "钢笔", "圆珠笔", "笔", "pen", "pencil"],
}
COLORS = {"white": ["白色", "白", "white"], "red": ["红色", "红", "red"],
          "blue": ["蓝色", "蓝", "blue"], "green": ["绿色", "绿", "green"],
          "black": ["黑色", "黑", "black"], "silver": ["银色", "银", "silver"],
          "brown": ["棕色", "棕", "brown"], "yellow": ["黄色", "黄", "yellow"],
          "gray": ["灰色", "灰", "gray", "grey"], "transparent": ["透明", "transparent"]}
MATERIALS = {"ceramic": ["陶瓷", "ceramic"], "glass": ["玻璃", "glass"],
             "plastic": ["塑料", "plastic"], "metal": ["金属", "metal"],
             "paper": ["纸质", "paper"], "wood": ["木质", "wood"]}
DIRECTIONS = {
    "front_left": ["左前方", "左前面", "左前边", "左前侧", "左前"],
    "front_right": ["右前方", "右前面", "右前边", "右前侧", "右前"],
    "behind_left": ["左后方", "左后面", "左后边", "左后侧", "左后"],
    "behind_right": ["右后方", "右后面", "右后边", "右后侧", "右后"],
    "left": ["左边", "左侧", "左面", "左方"],
    "right": ["右边", "右侧", "右面", "右方"],
    "above": ["上面", "上方", "顶部", "上边"],
    "below": ["下面", "下方", "下边"],
    "front": ["前面", "前方", "前边"],
    "behind": ["后面", "后方", "后边"],
    "near": ["旁边", "附近", "边上", "一侧"],
}
SHORT_DIRECTION_SUFFIX = {
    "上": "above", "下": "below", "左": "left", "右": "right",
    "前": "front", "后": "behind", "旁": "near",
}

FILL_LEVELS = ("empty", "partial", "full", "unknown")
ACTIONS = ("pick", "place", "touch", "unknown")

CONTAINER_CATEGORIES = {"cup", "bottle", "bowl"}
ELECTRICAL_CATEGORIES = {"laptop", "phone", "power_strip", "keyboard", "monitor", "calculator"}
SHARP_CATEGORIES = {"knife", "scissors", "screwdriver"}
CATEGORY_PARENTS: dict[str, str] = {"lidded_cup": "cup"}
CATALOG_SIZES: dict[str, list[float]] = {}
EXACT_CATEGORY_MODIFIERS = {"cup": ("敞口",)}
NEGATIVE_PATTERN = re.compile(r"不要|别|禁止")
SEQ_SPLIT_PATTERN = re.compile(r"[，,；;。]?\s*(?:然后再|然后|接着|再把|再拿|再放|随后|之后)\s*|[；;]+")


def reload_object_catalog(catalog_path: Path | None = None) -> dict:
    """从 data/object_catalog.json 动态合并可扩展物体类别、别名、父子层级、尺寸与风险属性。"""
    path = catalog_path or CATALOG_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}
    cats = data.get("categories")
    if not isinstance(cats, dict):
        return {}
    for cat, spec in cats.items():
        if not isinstance(spec, dict):
            continue
        aliases = [a for a in (spec.get("aliases") or []) if isinstance(a, str) and a.strip()]
        if aliases:
            existing = ALIASES.setdefault(cat, [])
            for a in aliases:
                if a not in existing:
                    existing.append(a)
        parent = spec.get("parent_category")
        if isinstance(parent, str) and parent.strip():
            CATEGORY_PARENTS[cat] = parent.strip()
        if spec.get("is_container"):
            CONTAINER_CATEGORIES.add(cat)
        if spec.get("electrical"):
            ELECTRICAL_CATEGORIES.add(cat)
        if spec.get("sharp"):
            SHARP_CATEGORIES.add(cat)
        sm = spec.get("sim_model")
        if isinstance(sm, dict) and isinstance(sm.get("size"), list) and len(sm["size"]) == 3:
            CATALOG_SIZES[cat] = [float(sm["size"][0]), float(sm["size"][1]), float(sm["size"][2])]
    return cats


reload_object_catalog()


def _mentioned(text: str, dictionary: dict) -> list[str]:
    """返回 text 中出现的所有词表键，按词表顺序；被更长词条完全包含的短子串不重复计数（如带盖水杯/螺丝刀）。"""
    lowered = text.lower()
    spans: list[tuple[int, int, str]] = []
    for key, names in dictionary.items():
        for name in names:
            pattern = (r"(?<![a-z_])" + re.escape(name) + r"(?![a-z_])") if name.isascii() else re.escape(name)
            for m in re.finditer(pattern, lowered):
                spans.append((m.start(), m.end(), key))
    kept: list[str] = []
    for s, e, key in spans:
        if any(os_ <= s and e <= oe and (oe - os_) > (e - s) for os_, oe, _ in spans):
            continue
        if key not in kept:
            kept.append(key)
    return [key for key in dictionary if key in kept]


def _canonical(value: str, dictionary: dict) -> str:
    """把同义词/英文名归一化为词表键；未收录时返回小写原值。"""
    for key, names in dictionary.items():
        if value.lower() in [key] + names:
            return key
    return value.lower()


def validate_scene(data) -> dict:
    """校验并规范化场景 JSON，返回 {"objects": [...]}；非法输入抛 InputError。"""
    if not isinstance(data, dict) or not isinstance(data.get("objects"), list):
        raise InputError("场景必须包含 objects 数组。")
    if not 1 <= len(data["objects"]) <= 50:
        raise InputError("每个场景应包含 1—50 个物体。")
    result, ids = [], set()
    for raw in data["objects"]:
        if not isinstance(raw, dict):
            raise InputError("每个物体必须是 JSON 对象。")
        obj = {}
        for field in ("id", "category"):
            value = raw.get(field)
            if not isinstance(value, str) or not value.strip() or len(value) > 80:
                raise InputError(f"物体 {field} 必须是非空短字符串。")
            obj[field] = value.strip()
        if obj["id"] in ids:
            raise InputError("物体 ID 不可重复。")
        ids.add(obj["id"])
        obj["category"] = _canonical(obj["category"], ALIASES)
        for field, dictionary in (("color", COLORS), ("material", MATERIALS)):
            value = raw.get(field, "unknown")
            if not isinstance(value, str) or not value or len(value) > 80:
                raise InputError(f"{field} 必须为字符串，未知时填写 unknown。")
            obj[field] = _canonical(value, dictionary)
        for field in ("contains_liquid", "fragile", "electrical", "sharp"):
            value = raw.get(field)
            if value is not None and type(value) is not bool:
                raise InputError(f"{field} 只接受 true、false 或 null。")
            obj[field] = value
        obj["fill_level"] = raw.get("fill_level", "unknown")
        if obj["fill_level"] not in FILL_LEVELS:
            raise InputError("fill_level 应为 empty/partial/full/unknown。")
        if ((obj["contains_liquid"] is True and obj["fill_level"] == "empty") or
                (obj["contains_liquid"] is False and obj["fill_level"] in ("partial", "full"))):
            raise InputError(f"物体 {obj['id']} 的含液体属性与装填状态冲突，请先修正。")
        # 装填状态是显式标注，只用于补全 contains_liquid，不从外观臆测液体。
        if obj["contains_liquid"] is None and obj["fill_level"] in ("partial", "full", "empty"):
            obj["contains_liquid"] = obj["fill_level"] != "empty"
        bbox = raw.get("bbox")
        if bbox is not None:
            if (not isinstance(bbox, list) or len(bbox) != 4 or any(
                    type(v) not in (float, int) or not math.isfinite(v) or not 0 <= v <= 1 for v in bbox)
                    or bbox[0] >= bbox[2] or bbox[1] >= bbox[3]):
                raise InputError("bbox 必须为归一化 [x1,y1,x2,y2]，且左上角小于右下角。")
            obj["bbox"] = bbox
        evidence = raw.get("evidence", "未提供视觉证据描述")
        if not isinstance(evidence, str) or len(evidence) > 1000:
            raise InputError("evidence 必须为不超过 1000 字的字符串。")
        obj["evidence"] = evidence
        if raw.get("sharp_confirmed") is True:
            obj["sharp_confirmed"] = True
        result.append(obj)
    return {"objects": result}


def parse_task(command) -> dict:
    """把一条中文单步指令解析为 action / target_query / destination_query / direction。"""
    if not isinstance(command, str) or not command.strip() or len(command) > 500:
        raise InputError("请输入 1—500 字的操作指令。")
    command = command.strip()
    if MULTI_STEP_PATTERN.search(command):
        return {"action": "unknown", "target_query": "", "destination_query": "", "direction": None}
    place = PLACE_VERBS.search(command)
    if place:
        before, after = command[:place.start()], command[place.end():]
        direction = next(iter(_mentioned(after, DIRECTIONS)), None)
        if direction is None:
            trimmed = after.rstrip("。！？!? ")
            if trimmed and trimmed[-1] in SHORT_DIRECTION_SUFFIX:
                direction = SHORT_DIRECTION_SUFFIX[trimmed[-1]]
        return {"action": "place", "target_query": before or after,
                "destination_query": after if before else "",
                "direction": direction}
    if PICK_VERBS.search(command):
        return {"action": "pick", "target_query": command, "destination_query": "", "direction": None}
    if TOUCH_VERBS.search(command):
        return {"action": "touch", "target_query": command, "destination_query": "", "direction": None}
    return {"action": "unknown", "target_query": command, "destination_query": "", "direction": None}


def validate_task(spec) -> dict:
    """校验模型返回的任务字段，返回只含四个标准字段的字典。"""
    if not isinstance(spec, dict) or spec.get("action") not in ACTIONS:
        raise InputError("模型任务 action 不符合协议。")
    for key in ("target_query", "destination_query"):
        if not isinstance(spec.get(key), str) or len(spec[key]) > 500:
            raise InputError(f"任务 {key} 必须为短字符串。")
    if spec.get("direction") not in (None, *DIRECTIONS):
        raise InputError("任务方向不符合协议。")
    return {key: spec.get(key) for key in ("action", "target_query", "destination_query", "direction")}


def match_object(query: str, objects: list) -> tuple:
    """按类别 + 颜色 + 材质精确匹配。

    返回 (匹配物体或 None, 候选 ID 列表, 问题描述或 None)；歧义或缺失时不做猜测。
    """
    categories, colors, materials = (_mentioned(query, d) for d in (ALIASES, COLORS, MATERIALS))
    if not categories:
        return None, [], "指令中没有可识别的物体类别，请补充物体名称（如水杯、瓶子、纸盒）。"
    if len(categories) > 1:
        return None, [], "指令包含多个物体类别，请每次只操作一个目标。"
    if len(colors) > 1:
        return None, [], "颜色描述冲突，请只保留一个颜色。"
    if len(materials) > 1:
        return None, [], "材质描述冲突，请只保留一个材质。"
    target_cat = categories[0]
    strict_exact = any(mod in query for mod in EXACT_CATEGORY_MODIFIERS.get(target_cat, ()))

    def _cat_matches(obj_cat: str) -> bool:
        if obj_cat == target_cat:
            return True
        if strict_exact:
            return False
        return CATEGORY_PARENTS.get(obj_cat) == target_cat

    candidates = [obj for obj in objects if _cat_matches(obj["category"])
                  and (not colors or obj["color"] == colors[0])
                  and (not materials or obj["material"] == materials[0])]
    if len(candidates) == 1:
        return candidates[0], [candidates[0]["id"]], None
    if candidates:
        return None, [o["id"] for o in candidates], "有多个匹配物体，请补充颜色或材质。"
    return None, [], "未找到符合全部描述的物体，请检查场景或修改指令。"


def load_rules() -> dict:
    """读取规则库；文件缺失或损坏时抛 InputError。"""
    try:
        return json.loads(RULES_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise InputError(f"无法读取规则库 {RULES_FILE}。") from exc


def analyze(scene, command, task_spec=None, use_rules: bool = True,
            source: str = "manual_annotation") -> dict:
    """核心分析：校验场景、解析任务、匹配目标、触发规则，返回结构化结果。"""
    scene = validate_scene(scene)
    local_task = parse_task(command)
    spec = validate_task(task_spec) if task_spec is not None else local_task
    # 对本地支持的表达保留用户原始修饰词，防止模型省略颜色后误选目标。
    if task_spec is not None and local_task["action"] != "unknown":
        spec = local_task
    # 多步骤/否定指令无论由哪个解析器处理，都必须先拆分确认。
    if MULTI_STEP_PATTERN.search(command):
        spec = {"action": "unknown", "target_query": "", "destination_query": "", "direction": None}
    issues, constraints, reasons = [], [], []
    target, destination, candidates = None, None, []
    if spec["action"] == "unknown":
        issues.append("仅支持单目标抓取、放置或触碰，请改写为一个明确的肯定操作。")
    else:
        target, candidates, issue = match_object(spec["target_query"], scene["objects"])
        if issue:
            issues.append("目标：" + issue)
        if spec["action"] == "place":
            issue = None
            dest_query = spec["destination_query"].strip()
            if dest_query:
                destination, _, issue = match_object(dest_query, scene["objects"])
                if issue:
                    issues.append("目的地：" + issue)
            else:
                issues.append("目的地：请说明要放到哪个物体附近，例如“电脑左边”。")
            if not issue and not spec["direction"]:
                issues.append("方向：请说明相对目的地的方向，例如左边、上方。")
            if target and destination and target["id"] == destination["id"]:
                issues.append("目标和目的地不能是同一物体。")
    rules = load_rules()

    def add(rule_id, obj=None, evidence=""):
        rule = copy.deepcopy(rules["rules"][rule_id])
        constraints.append({"rule_id": rule_id, "subject_id": target["id"],
                            "object_id": obj["id"] if obj else None, **rule,
                            "evidence": evidence, "parameter_source": rules["parameter_source"]})

    if target and use_rules:
        add("WORKSPACE", evidence="机器人运行必须另行配置工作空间和实机急停。")
        liquid = target["contains_liquid"] is True
        uncertain_liquid = target["category"] in CONTAINER_CATEGORIES and target["contains_liquid"] is None
        fragile = target["fragile"] is True or target["material"] in ("glass", "ceramic")
        if liquid or uncertain_liquid:
            add("LIQUID_UPRIGHT", evidence="含液体状态已标注" if liquid else "容器内液体状态未知，先按潜在含液体约束。")
        if liquid and target.get("fill_level") == "full":
            add("LIQUID_FULL_EXTRA_CARE", evidence="容器处于满液状态（fill_level=full），收紧防溢出倾角与速度上限。")
        if uncertain_liquid:
            issues.append("请确认目标容器是否含液体；当前已保守生成保持竖直的约束。")
        if fragile:
            add("FRAGILE_GENTLE", evidence="易碎属性或玻璃/陶瓷材质匹配。")
        is_sharp = target["sharp"] is True or target["category"] in SHARP_CATEGORIES
        if is_sharp:
            add("SHARP_REVIEW", evidence="目标具有锐利边缘。")
            if "SHARP_HANDLE_GRASP" in rules["rules"]:
                add("SHARP_HANDLE_GRASP", evidence="锐利物品必须仅抓取手柄端并限速搬运。")
            if target.get("sharp_confirmed") is not True:
                issues.append("锐利物体操作需要人工确认抓取区域（仅抓手柄端）与防护条件。")
        if spec["action"] == "place" and destination and spec["direction"] == "above":
            dest_fragile = destination["fragile"] is True or destination["material"] in ("glass", "ceramic")
            if dest_fragile and "STACK_ON_FRAGILE" in rules["rules"]:
                add("STACK_ON_FRAGILE", destination, f"目的地 {destination['id']} 为易碎物体，不可承托堆叠。")
                reasons.append(f"禁止将物体堆叠在易碎品（{destination['id']}）正上方。")
            t_sz = CATALOG_SIZES.get(target["category"])
            d_sz = CATALOG_SIZES.get(destination["category"])
            if t_sz and d_sz and "STACK_UNSTABLE_SUPPORT" in rules["rules"]:
                overhang = float((rules["rules"]["STACK_UNSTABLE_SUPPORT"].get("parameters") or {}).get("max_overhang_m", 0.008))
                t_short, t_long = sorted((t_sz[0], t_sz[1]))
                d_short, d_long = sorted((d_sz[0], d_sz[1]))
                if t_short > d_short + overhang or t_long > d_long + overhang:
                    add("STACK_UNSTABLE_SUPPORT", destination,
                        f"目标底面({t_sz[0]*200:.1f}×{t_sz[1]*200:.1f}cm)超出承托物({d_sz[0]*200:.1f}×{d_sz[1]*200:.1f}cm)支承范围。")
                    reasons.append(f"目标物体底面大于承托物（{destination['id']}）顶面，堆叠不稳定存在倾倒风险。")
        for obstacle in scene["objects"]:
            if obstacle["id"] == target["id"]:
                continue
            add("AVOID_CONTACT", obstacle, "场景中非目标物体按不可主动碰触处理。")
            electrical = obstacle["electrical"] is True or obstacle["category"] in ELECTRICAL_CATEGORIES
            obs_fragile = obstacle["fragile"] is True or obstacle["material"] in ("glass", "ceramic")
            if electrical and (liquid or uncertain_liquid):
                add("LIQUID_ELECTRICAL", obstacle, "潜在液体与电子设备的组合风险。")
                if destination and destination["id"] == obstacle["id"] and spec["direction"] == "above":
                    reasons.append("含液体或液体状态未知的容器不得放在电子设备上方。")
            if is_sharp and (electrical or obs_fragile) and "SHARP_CLEARANCE" in rules["rules"]:
                add("SHARP_CLEARANCE", obstacle, "携带锐利物品时须绕开电子设备与易碎品正上方。")
                if destination and destination["id"] == obstacle["id"] and spec["direction"] == "above":
                    reasons.append(f"禁止将锐利物品放置在电子设备或易碎品（{obstacle['id']}）正上方。")
            if electrical and is_sharp and "SHARP_ELECTRICAL_PROHIBIT" in rules["rules"]:
                add("SHARP_ELECTRICAL_PROHIBIT", obstacle, "锐利金属物体接近电子/电气设备存在短路与划伤风险。")
                if destination and destination["id"] == obstacle["id"] and spec["direction"] == "above":
                    msg = "锐利物体不得放置或穿越电子/电气设备上方。"
                    if msg not in reasons:
                        reasons.append(msg)
            if obstacle["category"] in ("box", "tissue", "plant") and not obstacle.get("electrical"):
                add("CONTACT_RISK_PRIORITY", obstacle, "若极端路径避无可避，该轻质非危险物体可作为最低代价软约束接触候选。")
        if destination and spec["action"] == "place" and spec["direction"] == "above":
            dest_fragile = destination["fragile"] is True or destination["category"] in ("cup", "bowl")
            dest_elec = destination["electrical"] is True or destination["category"] in ELECTRICAL_CATEGORIES
            if dest_fragile and not (dest_elec and (liquid or uncertain_liquid)) and "FRAGILE_STACK_PROHIBIT" in rules["rules"]:
                add("FRAGILE_STACK_PROHIBIT", destination, "禁止将物体直接堆叠到易碎品或开放容器正上方。")
                msg = "禁止将物体直接放置到易碎品或容器正上方。"
                if not any("易碎品" in r for r in reasons):
                    reasons.append(msg)
        if spec["action"] == "touch" and (
                target["electrical"] is True or target["category"] in (ELECTRICAL_CATEGORIES - {"laptop", "phone"})):
            add("ELECTRICAL_TOUCH", evidence="触碰对象为电子/电气设备。")
            reasons.append("本项目未定义电气设备接触操作，需另行制定操作规程。")
    if reasons:
        status = STATUS_BLOCKED
    elif issues:
        status = STATUS_CLARIFY
    else:
        status = STATUS_READY
    task = {**spec, "target_id": target["id"] if target else None,
            "destination_id": destination["id"] if destination else None, "candidate_ids": candidates}
    plan = []
    if status == STATUS_READY:
        actions = ["校验目标定位、机器人标定与约束可实现性"]
        if spec["action"] == "place":
            actions += ["求解抓取位姿并规划接近路径", "按目标约束抓取并抬升", "绕开障碍及禁止上方区域",
                        "在目的地方向求解有效放置位姿", "低速放置、松爪并撤离"]
        elif spec["action"] == "pick":
            actions += ["求解抓取位姿并规划接近路径", "按目标约束抓取并抬升"]
        else:
            actions += ["人工定义接触点、允许接触力并验证", "规划接近、受控接触并撤离"]
        plan = [{"index": i + 1, "description": s, "state": "not_executed"} for i, s in enumerate(actions)]
    # Reflexion 反思式安全替代建议（源自周报三反思闭环 + 周报二 CRoSS-Dual 双臂移障）
    safe_alternatives: list[str] = []
    triggered_ids = {c["rule_id"] for c in constraints}
    if status == STATUS_BLOCKED:
        if "LIQUID_ELECTRICAL" in triggered_ids and destination and spec["direction"] == "above":
            dest_name = destination.get("id", "电子设备")
            safe_alternatives.append(
                f"修改目标方向：改为放置到 {dest_name} 的安全侧方（如「放到{dest_name}左边/右边」并保持 ≥0.15 m 净空）。"
            )
            safe_alternatives.append(
                f"启用 CRoSS-Dual 双臂协作移障：先由副臂将 {dest_name} 移至安全停放区并经证据账本核实清空，再由主臂平稳持液通行。"
            )
        if "ELECTRICAL_TOUCH" in triggered_ids:
            safe_alternatives.append("先执行断电与人工安全隔离规程，或改用专用绝缘工具操作，禁止未授权机械臂直接触碰。")
        if "FRAGILE_STACK_PROHIBIT" in triggered_ids and destination:
            safe_alternatives.append(f"改为放置到 {destination.get('id', '目标')} 旁边的空白桌面区域，禁止直接堆叠在易碎品/容器正上方。")
        if "SHARP_ELECTRICAL_PROHIBIT" in triggered_ids and destination:
            safe_alternatives.append(f"规划绕离 {destination.get('id', '电子设备')} ≥0.15 m 的侧向路径，或先将电子设备移离工作区。")
    elif status == STATUS_CLARIFY:
        if any("液体" in m for m in issues):
            safe_alternatives.append("现场人工确认容器是否含液体（Web 端一键点击「含液体 / 空容器」，或命令行加 -i / --confirm-liquid）。")
        if any("多个匹配物体" in m for m in issues):
            safe_alternatives.append("在指令中补充目标物体的颜色或材质（例如「拿起蓝色陶瓷水杯」）以消除歧义。")

    # 输入快照 SHA-256 冻结（呼应周报二 CRoSS 输入冻结溯源）
    canonical = json.dumps({"scene": scene, "command": command}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    input_sha256 = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    return {"schema_version": "1.1", "status": status, "executable": False, "source": source,
            "command": command, "scene": scene, "task": task, "constraints": constraints,
            "obstacles": [o["id"] for o in scene["objects"] if not target or o["id"] != target["id"]],
            "clarifications": issues, "blocked_reasons": reasons,
            "safe_alternatives": safe_alternatives,
            "input_snapshot": {"snapshot_id": f"snap_{input_sha256[:12]}", "input_sha256": input_sha256},
            "task_plan": plan,
            "rules_enabled": use_rules,
            "limitations": ["仅输出待审核任务规范，不执行机器人动作。", "无深度、标定和轨迹碰撞检测，不能推导真实可达性。",
                            "数值为教学初值，不构成实机安全认证；图像左右按观察者视角解释。"]}


def get_pending_liquid_target(result: dict) -> dict | None:
    """若当前结果因目标容器液体状态未知而需要澄清，返回该目标物体信息，否则返回 None。"""
    if not isinstance(result, dict) or result.get("status") != STATUS_CLARIFY:
        return None
    target_id = (result.get("task") or {}).get("target_id")
    if not target_id:
        return None
    for obj in (result.get("scene") or {}).get("objects", []):
        if obj.get("id") == target_id:
            if obj.get("category") in CONTAINER_CATEGORIES and obj.get("contains_liquid") is None:
                return {
                    "object_id": obj["id"],
                    "category": obj["category"],
                    "color": obj.get("color", "unknown"),
                    "material": obj.get("material", "unknown"),
                    "evidence": obj.get("evidence", ""),
                }
            return None
    return None


def apply_liquid_clarification(
    scene: dict,
    object_id: str,
    contains_liquid: bool,
    fill_level: str | None = None,
) -> tuple[dict, str]:
    """将操作员对容器液体状态的人工确认写入场景副本并带审计证据，返回 (新场景, 确认记录文本)。"""
    if type(contains_liquid) is not bool:
        raise InputError("contains_liquid 确认值必须为布尔值 True/False。")
    updated = copy.deepcopy(scene)
    found = None
    for obj in updated.get("objects", []):
        if obj.get("id") == object_id:
            found = obj
            break
    if found is None:
        raise InputError(f"未在场景中找到待澄清物体 {object_id}。")

    found["contains_liquid"] = contains_liquid
    if contains_liquid:
        found["fill_level"] = fill_level if fill_level in ("partial", "full") else "partial"
        tag = "（人工澄清确认：含液体）"
        note = f"操作员已人工确认目标 {object_id} 含液体（fill_level={found['fill_level']}）。"
    else:
        found["fill_level"] = "empty"
        tag = "（人工澄清确认：空容器/不含液体）"
        note = f"操作员已人工确认目标 {object_id} 为空容器（不含液体）。"

    ev = found.get("evidence", "")
    for old_tag in ("（人工澄清确认：含液体）", "（人工澄清确认：空容器/不含液体）"):
        ev = ev.replace(old_tag, "")
    found["evidence"] = (ev.strip() + tag)[:1000]
    return validate_scene(updated), note


def get_pending_sharp_target(result: dict) -> dict | None:
    """若当前结果因目标为锐利物品而待人工确认手柄抓取与防护，返回该目标物体信息，否则返回 None。"""
    if not isinstance(result, dict) or result.get("status") != STATUS_CLARIFY:
        return None
    target_id = (result.get("task") or {}).get("target_id")
    if not target_id:
        return None
    for obj in (result.get("scene") or {}).get("objects", []):
        if obj.get("id") == target_id:
            if (obj.get("sharp") is True or obj.get("category") in SHARP_CATEGORIES) and obj.get("sharp_confirmed") is not True:
                return {
                    "object_id": obj["id"],
                    "category": obj["category"],
                    "color": obj.get("color", "unknown"),
                    "material": obj.get("material", "unknown"),
                    "evidence": obj.get("evidence", ""),
                }
            return None
    return None


def apply_sharp_confirmation(
    scene: dict,
    object_id: str,
    confirmed: bool = True,
) -> tuple[dict, str]:
    """将操作员对锐利物品仅抓手柄与安全防护的人工确认写入场景副本，返回 (新场景, 审计记录)。"""
    if type(confirmed) is not bool:
        raise InputError("sharp confirmation 值必须为布尔值 True/False。")
    updated = copy.deepcopy(scene)
    found = next((o for o in updated.get("objects", []) if o.get("id") == object_id), None)
    if found is None:
        raise InputError(f"未在场景中找到待确认锐利物体 {object_id}。")
    if confirmed:
        found["sharp_confirmed"] = True
        tag = "（人工安全确认：仅抓取手柄端且已核验防护）"
        note = f"操作员已确认锐利目标 {object_id} 仅抓取手柄端且周围无人体接触风险。"
    else:
        found.pop("sharp_confirmed", None)
        tag = ""
        note = f"操作员未确认锐利目标 {object_id} 的抓取防护，保持拦截。"
    ev = found.get("evidence", "").replace("（人工安全确认：仅抓取手柄端且已核验防护）", "")
    found["evidence"] = (ev.strip() + tag)[:1000]
    return validate_scene(updated), note


def split_multistep_command(command: str) -> list[str]:
    """将多步有序中文指令拆分为单步子指令列表；若为单步或否定指令则返回原单元素列表。"""
    if not isinstance(command, str) or not command.strip():
        return []
    cmd = command.strip()
    if NEGATIVE_PATTERN.search(cmd):
        return [cmd]
    # 使用捕获组保留连接词中的“把/拿/放”以免丢动词
    parts = re.split(r"[，,；;。]?\s*(?:然后再|然后|接着|随后|之后)\s*|[；;]+", cmd)
    expanded: list[str] = []
    for p in parts:
        p = p.strip(" ，,；;。")
        if not p:
            continue
        # 处理“先把A放到B，再把C放到D”
        sub = re.split(r"[，,]?\s*再(?=把|拿|放|抓|移|搬|触|碰)", p)
        for s in sub:
            s = re.sub(r"^先(?:将)?", "", s.strip(" ，,；;。"))
            if s:
                expanded.append(s)
    return expanded if len(expanded) > 1 else [cmd]


def analyze_sequence(
    scene,
    command: str,
    use_rules: bool = True,
    source: str = "manual_annotation",
) -> dict:
    """多步有序任务拆解与原子级安全预检：任一步被 blocked 则整链中止。"""
    sub_cmds = split_multistep_command(command)
    step_results = []
    all_blocked: list[str] = []
    all_clarify: list[str] = []
    for idx, sub_cmd in enumerate(sub_cmds, start=1):
        res = analyze(scene, sub_cmd, use_rules=use_rules, source=source)
        step_results.append({"step_index": idx, "command": sub_cmd, "result": res})
        for r in res.get("blocked_reasons", []):
            all_blocked.append(f"[步骤 {idx}: {sub_cmd}] {r}")
        for c in res.get("clarifications", []):
            all_clarify.append(f"[步骤 {idx}: {sub_cmd}] {c}")

    if all_blocked:
        status = STATUS_BLOCKED
    elif all_clarify:
        status = STATUS_CLARIFY
    else:
        status = STATUS_READY

    return {
        "schema_version": "1.0",
        "is_multistep": len(sub_cmds) > 1,
        "command": command,
        "status": status,
        "steps": step_results,
        "blocked_reasons": all_blocked,
        "clarifications": all_clarify,
    }
