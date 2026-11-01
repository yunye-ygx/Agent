from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def compare_summaries(
    baseline: dict[str, Any], candidate: dict[str, Any]
) -> dict[str, Any]:
    baseline_cases = {case["case_id"]: case for case in baseline["cases"]}
    candidate_cases = {case["case_id"]: case for case in candidate["cases"]}
    if baseline_cases.keys() != candidate_cases.keys():
        raise ValueError("Baseline 和 Candidate 必须使用相同的 case_id 集合")

    cases = []
    for case_id, baseline_case in baseline_cases.items():
        candidate_case = candidate_cases[case_id]
        delta = round(
            candidate_case["success_rate"] - baseline_case["success_rate"], 4
        )
        status = "improved" if delta > 0 else "regressed" if delta < 0 else "unchanged"
        cases.append(
            {
                "case_id": case_id,
                "category": baseline_case["category"],
                "baseline_success_rate": baseline_case["success_rate"],
                "candidate_success_rate": candidate_case["success_rate"],
                "delta": delta,
                "status": status,
                "baseline_pass_power_k": baseline_case["pass_power_k"],
                "candidate_pass_power_k": candidate_case["pass_power_k"],
            }
        )

    return {
        "baseline_experiment": baseline["experiment_name"],
        "candidate_experiment": candidate["experiment_name"],
        "baseline_success_rate": baseline["overall"]["success_rate"],
        "candidate_success_rate": candidate["overall"]["success_rate"],
        "overall_success_rate_delta": round(
            candidate["overall"]["success_rate"]
            - baseline["overall"]["success_rate"],
            4,
        ),
        "cases": cases,
    }


def render_comparison_markdown(comparison: dict[str, Any]) -> str:
    lines = [
        "# Evaluation Comparison",
        "",
        f"Baseline: {comparison['baseline_experiment']}",
        f"Candidate: {comparison['candidate_experiment']}",
        (
            f"Overall: {comparison['baseline_success_rate']:.2%} → "
            f"{comparison['candidate_success_rate']:.2%} "
            f"(delta {comparison['overall_success_rate_delta']:+.2%})"
        ),
        "",
        "| Case | Category | Baseline | Candidate | Delta | Status | Baseline pass^k | Candidate pass^k |",
        "|---|---|---:|---:|---:|---|:---:|:---:|",
    ]
    for case in comparison["cases"]:
        lines.append(
            f"| {case['case_id']} | {case['category']} | "
            f"{case['baseline_success_rate']:.2%} | "
            f"{case['candidate_success_rate']:.2%} | {case['delta']:+.2%} | "
            f"{case['status']} | "
            f"{'yes' if case['baseline_pass_power_k'] else 'no'} | "
            f"{'yes' if case['candidate_pass_power_k'] else 'no'} |"
        )
    return "\n".join(lines) + "\n"


def write_comparison(
    comparison: dict[str, Any], *, json_path: Path, markdown_path: Path
) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    markdown_path.write_text(
        render_comparison_markdown(comparison), encoding="utf-8"
    )
