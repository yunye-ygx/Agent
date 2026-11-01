from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median
from typing import Any


def _rate(passed: int, total: int) -> float:
    return round(passed / total, 4) if total else 0.0


def _latency_summary(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean": 0.0, "median": 0.0, "p95": 0.0}
    ordered = sorted(values)
    p95_index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return {
        "mean": round(mean(ordered), 2),
        "median": round(median(ordered), 2),
        "p95": round(ordered[p95_index], 2),
    }


def summarize_experiment(records: list[dict[str, Any]]) -> dict[str, Any]:
    if not records:
        raise ValueError("至少需要一条 Trial 记录")
    experiment_names = {record["experiment_name"] for record in records}
    if len(experiment_names) != 1:
        raise ValueError("一份报告只能包含一个 experiment_name")

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    failure_counts: Counter[str] = Counter()
    for record in records:
        grouped[record["case_id"]].append(record)
        if record["grade"]["passed"]:
            continue
        failed_criteria = [
            criterion["name"]
            for criterion in record["grade"].get("criteria", [])
            if not criterion.get("passed", False) and not criterion.get("skipped", False)
        ]
        if failed_criteria:
            failure_counts.update(failed_criteria)
        elif record.get("error"):
            failure_counts.update([f"error:{record['error']['type']}"])
        else:
            failure_counts.update(["unclassified"])

    case_summaries = []
    for case_id, case_records in grouped.items():
        total = len(case_records)
        passed = sum(record["grade"]["passed"] for record in case_records)
        case_summaries.append(
            {
                "case_id": case_id,
                "category": case_records[0]["category"],
                "total_trials": total,
                "passed_trials": passed,
                "success_rate": _rate(passed, total),
                "pass_at_k": passed > 0,
                "pass_power_k": passed == total,
                "latency_ms": _latency_summary(
                    [float(record.get("latency_ms", 0.0)) for record in case_records]
                ),
            }
        )

    total_trials = len(records)
    passed_trials = sum(record["grade"]["passed"] for record in records)
    return {
        "experiment_name": next(iter(experiment_names)),
        "overall": {
            "total_trials": total_trials,
            "passed_trials": passed_trials,
            "success_rate": _rate(passed_trials, total_trials),
            "latency_ms": _latency_summary(
                [float(record.get("latency_ms", 0.0)) for record in records]
            ),
        },
        "cases": case_summaries,
        "failure_counts": dict(sorted(failure_counts.items())),
    }


def render_markdown(summary: dict[str, Any]) -> str:
    overall = summary["overall"]
    lines = [
        f"# Evaluation Report: {summary['experiment_name']}",
        "",
        (
            f"Overall: {overall['passed_trials']}/{overall['total_trials']} passed "
            f"({overall['success_rate']:.2%})."
        ),
        "",
        "| Case | Category | Passed | Success rate | pass@k | pass^k | Mean ms | p95 ms |",
        "|---|---|---:|---:|:---:|:---:|---:|---:|",
    ]
    for case in summary["cases"]:
        latency = case["latency_ms"]
        pass_at_k = "yes" if case["pass_at_k"] else "no"
        pass_power_k = "yes" if case["pass_power_k"] else "no"
        lines.append(
            f"| {case['case_id']} | {case['category']} | "
            f"{case['passed_trials']}/{case['total_trials']} | "
            f"{case['success_rate']:.2%} | {pass_at_k} | {pass_power_k} | "
            f"{latency['mean']:.2f} | {latency['p95']:.2f} |"
        )
    lines.extend(["", "## Failure counts", ""])
    if summary["failure_counts"]:
        lines.extend(
            f"- {name}: {count}" for name, count in summary["failure_counts"].items()
        )
    else:
        lines.append("- None")
    return "\n".join(lines) + "\n"


def write_report(
    summary: dict[str, Any], *, json_path: Path, markdown_path: Path
) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    markdown_path.write_text(render_markdown(summary), encoding="utf-8")
