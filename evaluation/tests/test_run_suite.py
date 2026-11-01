import importlib
import json

import pytest


@pytest.mark.asyncio
async def test_regression_suite_runs_baseline_candidate_and_writes_reports(tmp_path) -> None:
    suite = importlib.import_module("evaluation.run_suite")
    calls = []

    async def fake_experiment_runner(**kwargs):
        calls.append(kwargs)
        passed = kwargs["prompt_variant"] == "candidate"
        return [
            {
                "experiment_name": kwargs["experiment_name"],
                "case_id": case.case_id,
                "category": case.category,
                "trial_index": trial_index,
                "grade": {
                    "passed": passed,
                    "score": 100 if passed else 70,
                    "max_score": 100,
                    "criteria": (
                        []
                        if passed
                        else [
                            {
                                "name": "final_answer",
                                "passed": False,
                                "score": 0,
                                "max_score": 30,
                                "reason": "failed",
                            }
                        ]
                    ),
                },
                "latency_ms": 10.0,
            }
            for case in kwargs["cases"]
            for trial_index in range(1, kwargs["trials_per_case"] + 1)
        ]

    result = await suite.run_regression_suite(
        trials_per_case=2,
        results_dir=tmp_path,
        run_label="test-run",
        experiment_runner=fake_experiment_runner,
    )

    assert [call["prompt_variant"] for call in calls] == ["baseline", "candidate"]
    assert calls[0]["extra_system_prompt"] is None
    assert calls[1]["extra_system_prompt"] == suite.CANDIDATE_SYSTEM_INSTRUCTION
    assert result["baseline_summary"]["overall"]["success_rate"] == 0.0
    assert result["candidate_summary"]["overall"]["success_rate"] == 1.0
    assert result["comparison"]["overall_success_rate_delta"] == 1.0
    for path in result["paths"].values():
        assert path.exists()
    comparison_json = json.loads(
        result["paths"]["comparison_json"].read_text("utf-8")
    )
    assert comparison_json["candidate_experiment"] == "test-run-candidate"
