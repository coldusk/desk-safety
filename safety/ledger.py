"""CRoSS 证据驱动安全规则维护与输入冻结账本（纯标准库）。

核心机制（对齐 CRoSS 五阶段闭环）：
1. 输入快照冻结（Input Freeze）：对场景、指令与可选图像计算 SHA-256 哈希和采集时间戳，
   避免异步 VLM 推理混用新旧观测；
2. 三值风险状态机（risky / safe / unknown）与证据时效维护（REUSE / REFRESH / REASON）；
3. 跟踪清理与退出授权分离：物体丢失、遮挡或跟踪超时不再直接视为风险消失，
   而是转入 pending_confirmation 并拒绝解除保护，只有同一身份重新可靠观测或显式授权清空后才解除阻塞；
4. 准入校验与原子版本提交（Atomic Versioned Commit）。
"""
from __future__ import annotations

import copy
import hashlib
import json
import time
from typing import Any

from safety.core import validate_scene

RISK_RISKY = "risky"
RISK_SAFE = "safe"
RISK_UNKNOWN = "unknown"

EXIT_ACTIVE = "active"
EXIT_PENDING = "pending_confirmation"
EXIT_CLEARED = "cleared"

MAINT_REUSE = "REUSE"
MAINT_REFRESH = "REFRESH"
MAINT_REASON = "REASON"


def freeze_input_snapshot(
    scene: dict,
    command: str = "",
    image_bytes: bytes | None = None,
    timestamp: float | None = None,
) -> dict[str, Any]:
    """冻结单次推理输入，生成可追溯的 SHA-256 哈希与快照元数据。"""
    ts = time.time() if timestamp is None else float(timestamp)
    canonical_scene = json.dumps(scene, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    hasher = hashlib.sha256()
    hasher.update(canonical_scene.encode("utf-8"))
    hasher.update(b"\x00")
    hasher.update(command.strip().encode("utf-8"))
    image_sha256 = None
    if image_bytes is not None:
        image_sha256 = hashlib.sha256(image_bytes).hexdigest()
        hasher.update(b"\x00")
        hasher.update(image_sha256.encode("ascii"))
    digest = hasher.hexdigest()
    return {
        "snapshot_id": f"snap_{digest[:12]}",
        "input_sha256": digest,
        "image_sha256": image_sha256,
        "captured_at": round(ts, 4),
        "command": command.strip(),
        "object_count": len(scene.get("objects", [])) if isinstance(scene, dict) else 0,
        "frozen_scene": copy.deepcopy(scene),
    }


def _classify_liquid_risk(obj: dict) -> str:
    """将物体液体属性映射为三值风险状态：risky / safe / unknown。"""
    cat = obj.get("category", "")
    contains = obj.get("contains_liquid")
    fill = obj.get("fill_level", "unknown")
    if contains is True or fill in ("partial", "full"):
        return RISK_RISKY
    if contains is False:
        return RISK_SAFE
    if cat in ("cup", "bottle", "bowl"):
        return RISK_UNKNOWN
    return RISK_SAFE


def _is_protected_object(obj: dict, liquid_risk: str) -> bool:
    """判断物体是否处于需要安全保护/保守跟踪的状态。"""
    return (
        liquid_risk in (RISK_RISKY, RISK_UNKNOWN)
        or obj.get("electrical") is True
        or obj.get("sharp") is True
        or obj.get("category") in ("laptop", "power_strip", "phone", "keyboard", "monitor", "knife")
    )


class EvidenceLedger:
    """CRoSS 证据与规则维护账本。"""

    def __init__(self, ttl_s: float = 10.0):
        self.ttl_s = float(ttl_s)
        self.commit_version: int = 0
        self.records: dict[str, dict[str, Any]] = {}
        self.history: list[dict[str, Any]] = []

    def observe_and_maintain(
        self,
        scene: dict,
        command: str = "",
        timestamp: float | None = None,
        occluded_ids: set[str] | list[str] | None = None,
        image_bytes: bytes | None = None,
    ) -> dict[str, Any]:
        """执行一轮 Observe -> Detect -> Maintain -> Admit & Commit。

        参数:
            scene: 当前帧场景字典（将通过严格 validate_scene 校验）。
            command: 可选任务指令（纳入输入冻结哈希）。
            timestamp: 观测时间戳（秒），缺省使用当前时间。
            occluded_ids: 当前帧被遮挡的物体 ID 集合（即使不在 scene 中也会保守保留风险）。
            image_bytes: 可选原始图像字节，用于冻结图像哈希。
        """
        ts = time.time() if timestamp is None else float(timestamp)
        validated = validate_scene(scene)
        snapshot = freeze_input_snapshot(validated, command=command, image_bytes=image_bytes, timestamp=ts)
        occluded = set(occluded_ids or ())
        observed_map = {obj["id"]: obj for obj in validated["objects"]}

        actions: dict[str, str] = {}
        pending_ids: list[str] = []
        admitted = True
        reject_reasons: list[str] = []

        # 1. 处理当前帧观测到的物体
        for obj_id, obj in observed_map.items():
            liquid_risk = _classify_liquid_risk(obj)
            protected = _is_protected_object(obj, liquid_risk)
            prev = self.records.get(obj_id)

            if obj_id in occluded:
                # 明确标记被遮挡：保留历史高风险状态，禁止降级为 safe
                preserved_risk = prev["liquid_risk"] if prev else liquid_risk
                if preserved_risk == RISK_SAFE and liquid_risk != RISK_SAFE:
                    preserved_risk = liquid_risk
                actions[obj_id] = MAINT_REFRESH
                pending_ids.append(obj_id)
                admitted = False
                reject_reasons.append(f"物体 {obj_id} 处于遮挡状态，保守保留风险 ({preserved_risk})，等待可靠复测。")
                self.records[obj_id] = {
                    "id": obj_id,
                    "category": obj["category"],
                    "liquid_risk": preserved_risk,
                    "protected": True if prev and prev.get("protected") else protected,
                    "exit_state": EXIT_PENDING,
                    "last_seen": prev["last_seen"] if prev else round(ts, 4),
                    "last_checked": round(ts, 4),
                    "evidence": obj.get("evidence", ""),
                    "snapshot_id": snapshot["snapshot_id"],
                }
                continue

            if prev is None:
                actions[obj_id] = MAINT_REASON
            else:
                age = ts - prev["last_seen"]
                prev_pending = prev["exit_state"] == EXIT_PENDING
                risk_changed = prev["liquid_risk"] != liquid_risk
                if prev_pending:
                    # 同一身份重新可靠观测：检查是否恢复保护或明确确认状态
                    actions[obj_id] = MAINT_REASON if risk_changed else MAINT_REFRESH
                elif risk_changed or age > self.ttl_s:
                    actions[obj_id] = MAINT_REASON if risk_changed else MAINT_REFRESH
                else:
                    actions[obj_id] = MAINT_REUSE

            self.records[obj_id] = {
                "id": obj_id,
                "category": obj["category"],
                "liquid_risk": liquid_risk,
                "protected": protected,
                "exit_state": EXIT_ACTIVE,
                "last_seen": round(ts, 4),
                "last_checked": round(ts, 4),
                "evidence": obj.get("evidence", ""),
                "snapshot_id": snapshot["snapshot_id"],
            }

        # 2. 跟踪清理与退出授权分离：先前受保护的物体在本帧消失时，不直接解除风险
        for obj_id, prev in list(self.records.items()):
            if obj_id in observed_map or prev["exit_state"] == EXIT_CLEARED:
                continue
            if prev.get("protected") or prev["liquid_risk"] in (RISK_RISKY, RISK_UNKNOWN):
                prev["exit_state"] = EXIT_PENDING
                prev["last_checked"] = round(ts, 4)
                actions[obj_id] = MAINT_REFRESH
                pending_ids.append(obj_id)
                admitted = False
                reject_reasons.append(
                    f"受保护物体 {obj_id} ({prev['category']}) 跟踪丢失且无退出授权，保留原风险状态 ({prev['liquid_risk']})，拒绝放行地图更新。"
                )

        if admitted:
            self.commit_version += 1

        event = {
            "commit_version": self.commit_version,
            "admitted": admitted,
            "reject_reasons": reject_reasons,
            "pending_confirmation_ids": sorted(set(pending_ids)),
            "maintenance_actions": actions,
            "snapshot": {k: v for k, v in snapshot.items() if k != "frozen_scene"},
            "active_risk_summary": {
                oid: {
                    "category": rec["category"],
                    "liquid_risk": rec["liquid_risk"],
                    "exit_state": rec["exit_state"],
                }
                for oid, rec in sorted(self.records.items())
            },
        }
        self.history.append(event)
        return event

    def authorize_exit(self, object_id: str, reason: str = "区域已核实清空", timestamp: float | None = None) -> dict[str, Any]:
        """显式授权物体安全退出（例如副臂移走电子设备并经视觉核实清空后调用）。"""
        if object_id not in self.records:
            raise KeyError(f"账本中不存在物体 {object_id}。")
        ts = time.time() if timestamp is None else float(timestamp)
        rec = self.records[object_id]
        rec["exit_state"] = EXIT_CLEARED
        rec["protected"] = False
        rec["last_checked"] = round(ts, 4)
        rec["evidence"] = f"{rec['evidence']}（退出授权：{reason}）"
        self.commit_version += 1
        event = {
            "commit_version": self.commit_version,
            "admitted": True,
            "event_type": "exit_authorized",
            "object_id": object_id,
            "reason": reason,
            "timestamp": round(ts, 4),
        }
        self.history.append(event)
        return event

    def export_audit_log(self) -> dict[str, Any]:
        """导出可追溯审计日志。"""
        return {
            "commit_version": self.commit_version,
            "ttl_s": self.ttl_s,
            "records": copy.deepcopy(self.records),
            "history": copy.deepcopy(self.history),
        }
