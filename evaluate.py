"""离线确定性回归与规则消融，不评估视觉模型准确率。"""
import argparse
import csv
import json
import statistics
import time
from pathlib import Path

from safety.core import ROOT, analyze


def evaluate(cases_path, output):
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    scenes = {s["id"]: s["scene"] for s in json.loads((ROOT / "data/scenes.json").read_text(encoding="utf-8"))}
    rows, summaries = [], []
    for enabled in (False, True):
        group = []
        for case in cases:
            started = time.perf_counter()
            result = analyze(scenes[case["scene_id"]], case["command"], use_rules=enabled, source="preset_annotation")
            elapsed = (time.perf_counter() - started) * 1000
            required = set(case["required_rules"])
            found = {c["rule_id"] for c in result["constraints"]}
            task_ok = all(result["task"][key] == case[key] for key in ("action", "target_id", "destination_id", "direction"))
            row = {"case_id": case["id"], "rules_enabled": enabled, "task_correct": task_ok,
                   "status_correct": result["status"] == case["status"], "expected_status": case["status"],
                   "actual_status": result["status"], "required_rule_count": len(required),
                   "missing_rule_count": len(required-found), "missing_rules": ",".join(sorted(required-found)),
                   "elapsed_ms": round(elapsed, 3)}
            rows.append(row)
            group.append(row)
        required_total = sum(r["required_rule_count"] for r in group)
        summaries.append({"rules_enabled": enabled, "cases": len(group),
                          "task_accuracy": sum(r["task_correct"] for r in group)/len(group),
                          "status_accuracy": sum(r["status_correct"] for r in group)/len(group),
                          "required_rule_instances": required_total,
                          "key_rule_miss_rate": sum(r["missing_rule_count"] for r in group)/required_total if required_total else None,
                          "mean_elapsed_ms": round(statistics.mean(r["elapsed_ms"] for r in group), 3)})
    output.mkdir(parents=True, exist_ok=True)
    with (output / "offline_evaluation.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report = {"scope": "人工预置标注与本地模板解析的固定样例回归；不是视觉或大模型泛化实验。关闭规则的对照仍使用同一个本地解析器，不是 VLM-only。",
              "summaries": summaries}
    (output / "offline_summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 离线回归与规则消融结果", "", report["scope"], "",
             "| 配置 | 样例数 | 任务字段正确率 | 状态正确率 | 关键规则漏检率 | 平均耗时 ms |",
             "|---|---:|---:|---:|---:|---:|"]
    for s in summaries:
        lines.append(f"| {'启用规则' if s['rules_enabled'] else '关闭规则'} | {s['cases']} | {s['task_accuracy']:.1%} | {s['status_accuracy']:.1%} | {s['key_rule_miss_rate']:.1%} | {s['mean_elapsed_ms']} |")
    lines += ["", "规则启用状态应满足全部样例预期。关闭规则的状态差异是有意的消融结果。此固定小样例集用于检验实现，不能证明对真实图片或任意指令的可靠性；耗时仅含本地解析和规则匹配，不含视觉推理。"]
    (output / "offline_report.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return all(r["task_correct"] and r["status_correct"] and r["missing_rule_count"] == 0 for r in rows if r["rules_enabled"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=ROOT / "data/evaluation.json")
    parser.add_argument("--output", type=Path, default=ROOT / "results")
    args = parser.parse_args()
    raise SystemExit(0 if evaluate(args.cases, args.output) else 1)
