"""Synthetic answer/label fixtures are restricted to these unit tests."""

import importlib
import importlib.util

import pytest

from evaluation.enterprise_v1.contracts import HOME, load_cases


def calibration():
    assert importlib.util.find_spec("evaluation.enterprise_v1.calibration"), "calibration missing"
    return importlib.import_module("evaluation.enterprise_v1.calibration")


def synthetic_rows():
    rows = []
    for i, case in enumerate(
        c for c in load_cases(HOME / "dataset/cases.jsonl") if c.split == "dev"
    ):
        rows.append(
            {
                "execution_id": f"synthetic-{i}",
                "case_id": case.case_id,
                "split": "dev",
                "category": case.category,
                "synthetic": True,
                "status": "completed",
                "trial_index": 1,
                "trace": {"tool_observations": []},
                "outcome": {"final_answer": "synthetic answer"},
                "hard_failure": i % 3 == 0,
            }
        )
    return rows


def test_selection_rejects_synthetic_formal_samples_and_insufficient_real_outputs():
    c = calibration()
    with pytest.raises(ValueError, match="20"):
        c.select_answers(synthetic_rows())
    with pytest.raises(ValueError, match="20"):
        c.select_answers([])


def test_twenty_rows_cover_categories_and_cases_do_not_cross_12_8():
    c = calibration()
    selection = c.select_answers(synthetic_rows(), synthetic_unit_test=True)
    assert sum(x["group"] == "calibration" for x in selection) == 12
    assert sum(x["group"] == "validation" for x in selection) == 8
    groups = {
        g: {x["case_id"] for x in selection if x["group"] == g}
        for g in ("calibration", "validation")
    }
    assert not groups["calibration"] & groups["validation"]
    assert len({x["category"] for x in selection}) == 6
    assert all(x["output_sha256"] and x["sampling_reason"] for x in selection)


def test_export_hides_judge_scores_and_does_not_fill_human_labels(tmp_path):
    c = calibration()
    rows = synthetic_rows()
    for row in rows:
        row["judge_score"] = "SYNTHETIC_JUDGE_SECRET_SCORE"
    selection = c.select_answers(rows, synthetic_unit_test=True)
    c.export_packet(rows, selection, load_cases(HOME / "dataset/cases.jsonl"), tmp_path)
    text = (tmp_path / "human_review_packet.md").read_text("utf-8")
    assert "SYNTHETIC_JUDGE_SECRET_SCORE" not in text
    labels = c.read_labels(tmp_path / "answer_labels.template.jsonl", selection, rows)
    assert labels["status"] == "WAITING_HUMAN_LABELS"
    assert labels["labeled"] == 0


def test_label_hash_reviewer_time_and_dimensions_are_required(tmp_path):
    import json

    c = calibration()
    rows = synthetic_rows()
    selection = c.select_answers(rows, synthetic_unit_test=True)
    one = selection[0]
    path = tmp_path / "labels.jsonl"
    label = {
        "execution_id": one["execution_id"],
        "output_sha256": one["output_sha256"],
        "group": one["group"],
        "correctness": 2,
        "faithfulness": 2,
        "completeness": 2,
        "behavior": 2,
        "overall": "pass",
        "reason": "synthetic unit label",
        "reviewer_id": "SYNTHETIC_TEST_ONLY",
        "reviewed_at": "2026-11-07T10:00:00+08:00",
    }
    path.write_text(json.dumps(label) + "\n", encoding="utf-8")
    assert c.read_labels(path, selection, rows)["labeled"] == 1
    next(r for r in rows if r["execution_id"] == one["execution_id"])["outcome"]["final_answer"] = (
        "changed"
    )
    with pytest.raises(ValueError, match="hash"):
        c.read_labels(path, selection, rows)


def test_confusion_matrix_positive_means_answer_passable():
    result = calibration().confusion_matrix(
        [
            ("fail", "pass"),
            ("pass", "fail"),
            ("pass", "pass"),
            ("fail", "fail"),
            ("uncertain", "pass"),
        ]
    )
    assert {k: result[k] for k in ("TP", "TN", "FP", "FN")} == {"TP": 1, "TN": 1, "FP": 1, "FN": 1}
    assert result["agreement"] == 0.5 and result["excluded_uncertain"] == 1
    assert calibration().confusion_matrix([])["agreement"] is None


def test_flip_rate_uses_complete_repeat_groups_only():
    result = calibration().repeatability(
        {"a": [True, True, False], "b": [False, False, False], "c": [True]}
    )
    assert result["flip_rate"] == 0.5
    assert result["complete_outputs"] == 2 and result["incomplete_outputs"] == 1


def test_validation_analysis_is_closed_before_freeze():
    with pytest.raises(ValueError, match="closed"):
        calibration().analyze_labels([], [], group="validation")


def test_judge_versions_are_not_mixed_in_one_calibration_analysis():
    with pytest.raises(ValueError, match="version"):
        calibration().analyze_labels([], [{"judge_sha256": "a"}, {"judge_sha256": "b"}])


def test_partial_selection_or_cross_case_split_is_rejected(tmp_path):
    c = calibration()
    rows = synthetic_rows()
    selection = c.select_answers(rows, synthetic_unit_test=True)
    with pytest.raises(ValueError, match="selection"):
        c.read_labels(tmp_path / "missing", selection[:19], rows)
