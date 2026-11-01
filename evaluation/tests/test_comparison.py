import importlib
import json


def summary(name, overall_rate, cases):
    return {
        "experiment_name": name,
        "overall": {
            "total_trials": 9,
            "passed_trials": round(overall_rate * 9),
            "success_rate": overall_rate,
            "latency_ms": {"mean": 100.0, "median": 100.0, "p95": 100.0},
        },
        "cases": [
            {
                "case_id": case_id,
                "category": "test",
                "total_trials": 3,
                "passed_trials": round(rate * 3),
                "success_rate": rate,
                "pass_at_k": rate > 0,
                "pass_power_k": rate == 1,
                "latency_ms": {"mean": 100.0, "median": 100.0, "p95": 100.0},
            }
            for case_id, rate in cases.items()
        ],
        "failure_counts": {},
    }


def test_comparison_marks_improved_regressed_and_unchanged_cases() -> None:
    comparison = importlib.import_module("evaluation.comparison")
    baseline = summary(
        "baseline",
        0.6667,
        {"improved": 0.3333, "regressed": 1.0, "unchanged": 0.6667},
    )
    candidate = summary(
        "candidate",
        0.7778,
        {"improved": 1.0, "regressed": 0.6667, "unchanged": 0.6667},
    )

    result = comparison.compare_summaries(baseline, candidate)

    assert result["overall_success_rate_delta"] == 0.1111
    by_id = {item["case_id"]: item for item in result["cases"]}
    assert by_id["improved"]["status"] == "improved"
    assert by_id["improved"]["delta"] == 0.6667
    assert by_id["regressed"]["status"] == "regressed"
    assert by_id["regressed"]["delta"] == -0.3333
    assert by_id["unchanged"]["status"] == "unchanged"


def test_comparison_writer_persists_json_and_markdown(tmp_path) -> None:
    comparison = importlib.import_module("evaluation.comparison")
    result = comparison.compare_summaries(
        summary("baseline", 1.0, {"case-a": 1.0}),
        summary("candidate", 1.0, {"case-a": 1.0}),
    )
    json_path = tmp_path / "comparison.json"
    markdown_path = tmp_path / "comparison.md"

    comparison.write_comparison(
        result,
        json_path=json_path,
        markdown_path=markdown_path,
    )

    assert json.loads(json_path.read_text("utf-8")) == result
    markdown = markdown_path.read_text("utf-8")
    assert "# Evaluation Comparison" in markdown
    assert "case-a" in markdown
    assert "unchanged" in markdown
