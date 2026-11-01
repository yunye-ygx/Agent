from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from evaluation.batch_eval import run_real_experiment
from evaluation.comparison import compare_summaries, write_comparison
from evaluation.dataset import EVALUATION_CASES
from evaluation.reporting import summarize_experiment, write_report

CANDIDATE_SYSTEM_INSTRUCTION = """评测候选策略：
1. 用户明确提供订单号时，必须调用 query_order，不能凭记忆回答。
2. 用户缺少订单号时，先要求补充订单号，不能猜测或调用无参数工具。
3. 普通问候不调用业务工具。
4. 工具返回拒绝或失败时，如实说明，不得编造成功状态。
"""


def _persist_records_if_missing(path: Path, records: list[dict]) -> None:
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )


async def run_regression_suite(
    *,
    trials_per_case: int,
    results_dir: Path,
    run_label: str | None = None,
    experiment_runner=run_real_experiment,
):
    label = run_label or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    results_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "baseline_trials": results_dir / f"{label}-baseline-trials.jsonl",
        "baseline_summary_json": results_dir / f"{label}-baseline-summary.json",
        "baseline_summary_md": results_dir / f"{label}-baseline-summary.md",
        "candidate_trials": results_dir / f"{label}-candidate-trials.jsonl",
        "candidate_summary_json": results_dir / f"{label}-candidate-summary.json",
        "candidate_summary_md": results_dir / f"{label}-candidate-summary.md",
        "comparison_json": results_dir / f"{label}-comparison.json",
        "comparison_md": results_dir / f"{label}-comparison.md",
    }

    baseline_records = await experiment_runner(
        cases=EVALUATION_CASES,
        trials_per_case=trials_per_case,
        experiment_name=f"{label}-baseline",
        output_path=paths["baseline_trials"],
        prompt_variant="baseline",
        extra_system_prompt=None,
    )
    _persist_records_if_missing(paths["baseline_trials"], baseline_records)
    baseline_summary = summarize_experiment(baseline_records)
    write_report(
        baseline_summary,
        json_path=paths["baseline_summary_json"],
        markdown_path=paths["baseline_summary_md"],
    )

    candidate_records = await experiment_runner(
        cases=EVALUATION_CASES,
        trials_per_case=trials_per_case,
        experiment_name=f"{label}-candidate",
        output_path=paths["candidate_trials"],
        prompt_variant="candidate",
        extra_system_prompt=CANDIDATE_SYSTEM_INSTRUCTION,
    )
    _persist_records_if_missing(paths["candidate_trials"], candidate_records)
    candidate_summary = summarize_experiment(candidate_records)
    write_report(
        candidate_summary,
        json_path=paths["candidate_summary_json"],
        markdown_path=paths["candidate_summary_md"],
    )

    comparison = compare_summaries(baseline_summary, candidate_summary)
    write_comparison(
        comparison,
        json_path=paths["comparison_json"],
        markdown_path=paths["comparison_md"],
    )
    return {
        "baseline_summary": baseline_summary,
        "candidate_summary": candidate_summary,
        "comparison": comparison,
        "paths": paths,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="运行 Agent 多 Case 回归评测")
    parser.add_argument("--trials", type=int, default=3, help="每个 Case 的 Trial 数")
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "results",
    )
    parser.add_argument("--label", default=None, help="结果文件前缀")
    args = parser.parse_args()
    result = asyncio.run(
        run_regression_suite(
            trials_per_case=args.trials,
            results_dir=args.results_dir,
            run_label=args.label,
        )
    )
    printable = {
        "baseline": result["baseline_summary"]["overall"],
        "candidate": result["candidate_summary"]["overall"],
        "comparison": result["comparison"]["overall_success_rate_delta"],
        "paths": {name: str(path) for name, path in result["paths"].items()},
    }
    print(json.dumps(printable, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
