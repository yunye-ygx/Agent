import importlib
import json


def record(case_id, category, trial, passed, latency, failed_criterion=None):
    criteria = []
    if failed_criterion:
        criteria = [
            {
                "name": failed_criterion,
                "passed": False,
                "score": 0,
                "max_score": 30,
                "reason": "failed",
            }
        ]
    return {
        "experiment_name": "baseline",
        "case_id": case_id,
        "category": category,
        "trial_index": trial,
        "grade": {
            "passed": passed,
            "score": 100 if passed else 70,
            "max_score": 100,
            "criteria": criteria,
        },
        "latency_ms": latency,
    }


def test_summary_reports_overall_case_stability_latency_and_failures() -> None:
    reporting = importlib.import_module("evaluation.reporting")
    records = [
        record("case-a", "tool_success", 1, True, 100),
        record("case-a", "tool_success", 2, False, 200, "final_answer"),
        record("case-a", "tool_success", 3, True, 300),
        record("case-b", "no_tool", 1, True, 50),
        record("case-b", "no_tool", 2, True, 50),
        record("case-b", "no_tool", 3, True, 50),
    ]

    summary = reporting.summarize_experiment(records)

    assert summary["overall"] == {
        "total_trials": 6,
        "passed_trials": 5,
        "success_rate": 0.8333,
        "latency_ms": {"mean": 125.0, "median": 75.0, "p95": 300.0},
    }
    by_id = {item["case_id"]: item for item in summary["cases"]}
    assert by_id["case-a"]["passed_trials"] == 2
    assert by_id["case-a"]["success_rate"] == 0.6667
    assert by_id["case-a"]["pass_at_k"] is True
    assert by_id["case-a"]["pass_power_k"] is False
    assert by_id["case-b"]["pass_power_k"] is True
    assert summary["failure_counts"] == {"final_answer": 1}


def test_report_writer_persists_json_and_markdown(tmp_path) -> None:
    reporting = importlib.import_module("evaluation.reporting")
    summary = reporting.summarize_experiment(
        [record("case-a", "tool_success", 1, True, 100)]
    )
    json_path = tmp_path / "summary.json"
    markdown_path = tmp_path / "summary.md"

    reporting.write_report(
        summary,
        json_path=json_path,
        markdown_path=markdown_path,
    )

    assert json.loads(json_path.read_text("utf-8")) == summary
    markdown = markdown_path.read_text("utf-8")
    assert "# Evaluation Report: baseline" in markdown
    assert "case-a" in markdown
    assert "100.00%" in markdown


def test_skipped_criterion_is_not_counted_as_an_independent_failure() -> None:
    reporting = importlib.import_module("evaluation.reporting")
    failed = record("case-a", "tool_success", 1, False, 100, "tool_call")
    failed["grade"]["criteria"].append(
        {
            "name": "final_answer",
            "passed": False,
            "skipped": True,
            "score": 0,
            "max_score": 30,
            "reason": "硬性条件未通过，跳过 LLM Judge。",
        }
    )

    summary = reporting.summarize_experiment([failed])

    assert summary["failure_counts"] == {"tool_call": 1}
