"""Synthetic counters/prices only; no provider prices or business results are invented."""

import importlib
import importlib.util

import pytest


def reporting():
    assert importlib.util.find_spec("evaluation.enterprise_v1.reporting"), "reporting missing"
    return importlib.import_module("evaluation.enterprise_v1.reporting")


def test_exact_denominators_include_errors_and_not_run():
    result = reporting().aggregate_statuses(
        ["pass", "pass", "fail", "execution_error", "grading_error", "not_run"]
    )
    assert {k: result[k] for k in ("planned", "attempted", "executed", "graded")} == {
        "planned": 6,
        "attempted": 5,
        "executed": 4,
        "graded": 3,
    }
    assert result["business_pass_rate"] == pytest.approx(2 / 3)
    assert result["conservative_completion"] == pytest.approx(2 / 6)
    assert result["execution_error_rate"] == 0.2
    assert result["grading_coverage"] == 0.75
    assert reporting().aggregate_statuses([])["business_pass_rate"] is None


def test_three_trials_incomplete_is_not_all_pass():
    r = reporting()
    assert r.case_stability(["pass", "pass", "not_run"])["all_3_pass"] is None
    assert r.case_stability(["pass", "grading_error", "fail"])["complete"] is False
    assert r.case_stability(["pass", "fail", "pass"])["pass_vector"] == [True, False, True]
    assert r.case_stability(["pass", "fail", "pass"])["any_3_pass"] is True


def test_null_relevance_and_boundary_cases_are_not_perfect_hits():
    result = reporting().retrieval_metrics(
        [
            {"coverage_scope": "normal_answer", "hit_at_5": 1, "overall_status": "pass"},
            {"coverage_scope": "normal_answer", "hit_at_5": 0, "overall_status": "fail"},
            {"coverage_scope": "boundary", "hit_at_5": None, "overall_status": "not_applicable"},
        ]
    )
    assert result["normal_answer"]["hit_at_5"]["mean"] == 0.5
    assert result["boundary"]["hit_at_5"]["mean"] is None


def test_latency_coverage_and_nested_intervals_are_not_summed():
    result = reporting().latency_stats([10, 20, None, 30], expected=4)
    assert result["n"] == 3 and result["coverage"] == 0.75
    assert result["p50"] == 20
    assert result["p95"] == pytest.approx(29)
    assert reporting().latency_stats([], expected=0)["p95"] is None


def test_performance_groups_keep_strategy_split_scenario_and_extra_trials_separate():
    r = reporting()
    assert hasattr(r, "performance_groups"), "grouped performance reporting missing"
    trials = [
        {
            "scope": "main",
            "strategy_id": "control_5",
            "split": "dev",
            "category": "multi",
            "stage": "baseline_dev",
            "timing": {"wall_ms": 10},
            "trace": {},
        },
        {
            "scope": "main",
            "strategy_id": "diverse_10",
            "split": "holdout",
            "category": "multi",
            "stage": "holdout",
            "timing": {"wall_ms": 20},
            "trace": {},
        },
        {
            "scope": "extra",
            "strategy_id": "control_5",
            "split": "dev",
            "category": "multi",
            "stage": "live_smoke",
            "timing": {"wall_ms": 999},
            "trace": {},
        },
    ]
    requests = [
        {
            **trials[0],
            "role": "agent",
            "model": "SYNTHETIC",
            "input_tokens": 7,
            "output_tokens": 3,
            "cached_input_tokens": 0,
        }
    ]
    result = r.performance_groups(trials, requests, [], None)
    assert len(result) == 3
    control = next(g for g in result if g["stage"] == "baseline_dev")
    assert control["timing"]["wall"]["p50"] == 10
    assert control["cost"]["agent"]["input_tokens_known"] == 7
    assert control["cost"]["agent"]["cost"] is None
    candidate = next(g for g in result if g["stage"] == "holdout")
    assert candidate["cost"]["agent"]["input_tokens_known"] is None


def test_unknown_cost_is_not_free_and_known_usage_is_separate_by_role():
    r = reporting()
    rows = [
        {
            "role": "agent",
            "model": "SYNTHETIC",
            "input_tokens": 100,
            "output_tokens": 20,
            "cached_input_tokens": 0,
        },
        {
            "role": "judge",
            "model": "SYNTHETIC",
            "input_tokens": None,
            "output_tokens": None,
            "cached_input_tokens": None,
        },
    ]
    assert r.cost_report(rows, None)["agent"]["cost"] is None
    prices = {
        "currency": "SYNTHETIC",
        "effective_date": "2026-11-07",
        "source": "unit-test-only",
        "models": {
            "SYNTHETIC": {
                "input_per_million": 1,
                "output_per_million": 2,
                "cached_input_per_million": 0.5,
            }
        },
    }
    result = r.cost_report(rows, prices)
    assert result["agent"]["cost"] == pytest.approx(0.00014)
    assert result["judge"]["cost"] is None
    assert result["judge"]["status"] == "unknown"


@pytest.mark.parametrize("field", ["dataset_sha256", "judge_sha256", "snapshot_sha256"])
def test_mismatched_bindings_cannot_be_compared(field):
    r = reporting()
    bindings = {"dataset_sha256": "d", "judge_sha256": "j", "snapshot_sha256": "s"}
    result = r.compare_paired(
        [{"case_id": "c", "trial_index": 1, "overall_status": "pass"}],
        [{"case_id": "c", "trial_index": 1, "overall_status": "fail"}],
        bindings,
        bindings | {field: "different"},
    )
    assert result["status"] == "not_comparable"


def test_paired_improvement_regression_and_missing_are_all_retained():
    r = reporting()
    bindings = {"dataset_sha256": "d", "judge_sha256": "j", "snapshot_sha256": "s"}
    base = [
        {"case_id": c, "trial_index": 1, "overall_status": s}
        for c, s in (("a", "fail"), ("b", "pass"), ("c", "pass"))
    ]
    candidate = [
        {"case_id": c, "trial_index": 1, "overall_status": s}
        for c, s in (("a", "pass"), ("b", "fail"))
    ]
    result = r.compare_paired(base, candidate, bindings, bindings)
    assert [x["case_id"] for x in result["improved"]] == ["a"]
    assert [x["case_id"] for x in result["regressed"]] == ["b"]
    assert [x["case_id"] for x in result["not_comparable"]] == ["c"]


def test_empty_root_report_plans_240_and_24_separately(tmp_path):
    from evaluation.enterprise_v1.contracts import HOME, load_cases

    result = reporting().build_report(tmp_path, load_cases(HOME / "dataset/cases.jsonl"))
    assert result["main"]["counts"]["planned"] == 240
    assert result["legacy"]["counts"]["planned"] == 24
    assert result["main"]["counts"]["not_run"] == 240
    assert result["main"]["counts"]["business_pass_rate"] is None
    assert result["optimization_conclusion"] == "not_evaluated"


def test_report_reads_code_and_final_grades_without_rerunning_targets(tmp_path):
    import json

    from evaluation.enterprise_v1.contracts import HOME, load_cases

    root = tmp_path / "baseline"
    root.mkdir()
    cases = load_cases(HOME / "dataset/cases.jsonl")
    (root / "experiment.json").write_text(
        json.dumps(
            {
                "case_ids": [cases[0].case_id],
                "synthetic": False,
                "bindings": {"dataset_sha256": "d"},
            }
        ),
        encoding="utf-8",
    )
    base = {
        "experiment_id": "SYNTHETIC_TEST",
        "case_id": cases[0].case_id,
        "strategy_id": "control_5",
        "stage": "baseline_dev",
        "execution_id": "SYNTHETIC_TEST",
        "synthetic": False,
        "status": "completed",
        "trace": {"model_calls": [], "tool_executions": []},
        "trial_index": 1,
    }
    (root / "trials.jsonl").write_text(json.dumps(base) + "\n", encoding="utf-8")
    (root / "code-grades.jsonl").write_text(
        json.dumps(
            base
            | {
                "overall_status": None,
                "autonomous_retrieval": [
                    {"grade": {"coverage_scope": "normal_answer", "hit_at_5": 1}}
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    pending = reporting().build_report(tmp_path, cases)
    assert pending["main"]["counts"]["executed"] == 1
    assert pending["main"]["counts"]["grading_error"] == 1
    (root / "grades-SYNTHETIC.jsonl").write_text(
        json.dumps(base | {"grade": {"overall_status": "pass"}}) + "\n", encoding="utf-8"
    )
    graded = reporting().build_report(tmp_path, cases)
    assert graded["main"]["counts"]["pass"] == 1
    assert graded["main"]["counts"]["not_run"] == 239
    assert graded["autonomous_retrieval"]["normal_answer"]["hit_at_5"]["n"] == 1


def test_started_but_unfinished_trial_is_attempted_not_not_run(tmp_path):
    import json

    from evaluation.enterprise_v1.contracts import HOME, load_cases

    cases = load_cases(HOME / "dataset/cases.jsonl")
    (tmp_path / "experiment.json").write_text(
        json.dumps(
            {
                "case_ids": [cases[0].case_id],
                "synthetic": False,
                "strategy": {"strategy_id": "control_5"},
                "stage": "baseline_dev",
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "starts.jsonl").write_text(
        json.dumps(
            {
                "case_id": cases[0].case_id,
                "trial_index": 1,
                "stage": "baseline_dev",
                "experiment_id": "SYNTHETIC_TEST",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    report = reporting().build_report(tmp_path, cases)
    assert report["main"]["counts"]["attempted"] == 1
    assert report["main"]["counts"]["execution_error"] == 1
    assert report["main"]["counts"]["not_run"] == 239


def test_duplicate_formal_slots_produce_incomplete_report(tmp_path):
    import json

    from evaluation.enterprise_v1.contracts import HOME, load_cases

    cases = load_cases(HOME / "dataset/cases.jsonl")
    row = {
        "experiment_id": "SYNTHETIC",
        "case_id": cases[0].case_id,
        "strategy_id": "control_5",
        "trial_index": 1,
        "stage": "baseline_dev",
        "synthetic": False,
        "status": "completed",
        "execution_id": "SYNTHETIC",
        "trace": {},
    }
    for name in ("a", "b"):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "experiment.json").write_text(
            json.dumps({"case_ids": [cases[0].case_id], "synthetic": False}), encoding="utf-8"
        )
        (directory / "trials.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    report = reporting().build_report(tmp_path, cases)
    assert report["status"] == "REPORT_INCOMPLETE"
    assert report["integrity_errors"]


def test_saved_judge_usage_is_accounted_separately(tmp_path):
    import json

    from evaluation.enterprise_v1.contracts import HOME, load_cases

    cases = load_cases(HOME / "dataset/cases.jsonl")
    (tmp_path / "experiment.json").write_text(
        json.dumps({"case_ids": [cases[0].case_id], "synthetic": False}), encoding="utf-8"
    )
    (tmp_path / "calibration-judgments.jsonl").write_text(
        json.dumps(
            {
                "synthetic": False,
                "event_id": "SYNTHETIC",
                "judge_result": {
                    "wall_ms": 12,
                    "model_calls": [
                        {
                            "role": "judge",
                            "input_tokens": 100,
                            "output_tokens": 10,
                            "cached_input_tokens": 0,
                            "response": {"model_name": "SYNTHETIC"},
                            "started": 1,
                            "ended": 1.01,
                        }
                    ],
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    result = reporting().build_report(tmp_path, cases)
    assert result["cost"]["judge"]["requests_observed"] == 1
    assert result["timing"]["judge_wall"]["n"] == 1


def test_judge_progress_requires_bound_complete_human_validation(tmp_path):
    import json

    r = reporting()
    assert hasattr(r, "judge_progress")
    assert r.judge_progress(tmp_path, "dataset")["calibrated"] is False
    marker = {
        "status": "INITIAL_CALIBRATION_VALIDATION_COMPLETED",
        "dataset_sha256": "dataset",
        "prompt_sha256": "SYNTHETIC",
        "calibration_repeat_complete": 12,
        "validation_repeat_complete": 7,
        "labels_complete": True,
        "reliability_claimed": False,
    }
    path = tmp_path / "judge-validation-SYNTHETIC.json"
    path.write_text(json.dumps(marker), encoding="utf-8")
    assert r.judge_progress(tmp_path, "dataset")["calibrated"] is False
    path.write_text(json.dumps(marker | {"validation_repeat_complete": 8}), encoding="utf-8")
    assert r.judge_progress(tmp_path, "dataset")["calibrated"] is True
    assert r.judge_progress(tmp_path, "different-dataset")["calibrated"] is False
