"""Offline CLI tests; prohibit network and production integration imports."""

import importlib
import importlib.util
import json
import socket
import sys

import pytest


def cli():
    assert importlib.util.find_spec("evaluation.enterprise_v1.cli"), "cli missing"
    return importlib.import_module("evaluation.enterprise_v1.cli")


@pytest.fixture(autouse=True)
def isolate_cli_human_review_defaults(tmp_path, monkeypatch):
    """Tests must not depend on or overwrite the user's actual review/freeze files."""
    entry = cli()
    original = entry.parser

    def isolated_parser():
        result = original()
        result.set_defaults(
            reviews=tmp_path / "ground_truth.jsonl", freeze_file=tmp_path / "freeze.json"
        )
        return result

    monkeypatch.setattr(entry, "parser", isolated_parser)


def test_dry_run_is_offline_and_counts_trials(monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("dry-run attempted network")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    entry = cli()
    before = set(sys.modules)
    assert (
        entry.main(
            ["run", "--split", "dev", "--strategy", "control_5", "--trials", "3", "--dry-run"]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert result["planned_agent_trials"] == 72
    assert result["formal_campaign_trials"] == 264
    assert result["live_requests"] == 0
    assert result["dataset_status"] == "WAITING_GROUND_TRUTH_REVIEW"
    assert result["cost"] is None
    assert not any(
        x.startswith(("app.", "langchain", "openai", "langsmith"))
        for x in set(sys.modules) - before
    )


@pytest.mark.parametrize("command", [["freeze"], ["run"]])
def test_unconfirmed_dataset_blocks_freeze_and_live(command, capsys):
    assert cli().main(command) == 3
    assert "WAITING_GROUND_TRUTH_REVIEW" in capsys.readouterr().out


def test_validate_reports_40_and_zero_accepted(capsys):
    assert cli().main(["validate"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["cases"] == 40
    assert data["splits"] == {"dev": 24, "holdout": 16}
    assert data["accepted"] == 0


def test_review_export_is_repeatable_without_overwriting_human_work(tmp_path, capsys):
    entry = cli()
    args = ["review-ground-truth", "--out", str(tmp_path)]
    assert entry.main(args) == 0
    capsys.readouterr()
    review = tmp_path / "ground_truth.template.jsonl"
    review.write_text("human edit\n", encoding="utf-8")
    assert entry.main(args) == 2
    assert review.read_text(encoding="utf-8") == "human edit\n"


def test_dry_run_rejects_invalid_budget(capsys):
    with pytest.raises(SystemExit) as exc:
        cli().main(["run", "--dry-run", "--trials", "0"])
    assert exc.value.code == 2


def test_holdout_and_legacy_plans_are_offline_and_alternate_strategies(capsys):
    entry = cli()
    assert hasattr(entry, "paired_schedule"), "paired runner schedule missing"
    from evaluation.enterprise_v1.contracts import HOME, load_cases

    cases = load_cases(HOME / "dataset/cases.jsonl")
    selected = [c for c in cases if c.split == "holdout"]
    plan = entry.paired_schedule(selected, 3)
    assert len(plan) == 96
    assert [(c.case_id, i, s) for c, i, s in plan[:4]] == [
        (selected[0].case_id, 1, "control_5"),
        (selected[0].case_id, 1, "diverse_10"),
        (selected[0].case_id, 2, "control_5"),
        (selected[0].case_id, 2, "diverse_10"),
    ]
    for command, count in (("compare-run", 96), ("legacy-regression", 24)):
        assert entry.main([command, "--dry-run"]) == 0
        result = json.loads(capsys.readouterr().out)
        assert result["planned_agent_trials"] == count and result["live_requests"] == 0
        assert result["judge_requests_max"] == (count * 2 if command == "compare-run" else count)


def test_six_anchors_are_fixed_one_per_dev_category():
    from evaluation.enterprise_v1.contracts import HOME, load_cases

    entry = cli()
    assert hasattr(entry, "anchor_cases"), "fixed anchor selection missing"
    cases = load_cases(HOME / "dataset/cases.jsonl")
    anchors = entry.anchor_cases(cases)
    assert len(anchors) == len({c.category for c in anchors}) == 6
    assert all(c.split == "dev" for c in anchors)
    assert [c.case_id for c in anchors] == [
        c.case_id for c in entry.anchor_cases(list(reversed(cases)))
    ]


@pytest.mark.parametrize("command", ["compare-run", "legacy-regression", "freeze-strategies"])
def test_later_stages_cannot_import_live_dependencies_before_human_gates(command, tmp_path, capsys):
    before = set(sys.modules)
    assert cli().main([command, "--out", str(tmp_path)]) == 3
    assert "WAITING_GROUND_TRUTH_REVIEW" in capsys.readouterr().out
    assert not any(n.startswith("app.") for n in set(sys.modules) - before)


@pytest.mark.asyncio
async def test_paired_stage_resume_keeps_alternation_without_replaying_targets(tmp_path):
    from evaluation.enterprise_v1.contracts import HOME, PrincipalSpec, RunBudget, load_cases
    from evaluation.enterprise_v1.snapshot import Campaign

    cases = [
        c for c in load_cases(HOME / "dataset/cases.jsonl") if c.case_id == "CYEV1-MISSING-001"
    ]
    calls = []

    async def synthetic_snapshot():
        return {"documents": []}

    async def synthetic_executor(text, principal, strategy, model, recorder):
        calls.append((recorder.trial_index, strategy.strategy_id))
        row = {
            "experiment_id": recorder.experiment_id,
            "case_id": recorder.case_id,
            "trial_index": recorder.trial_index,
            "stage": recorder.stage,
            "execution_id": recorder.execution_id,
            "strategy_id": strategy.strategy_id,
            "status": "completed",
            "synthetic": True,
            "outcome": {"final_answer": "合成单元测试：请提供型号"},
            "trace": {"tool_calls": [], "tool_observations": [], "tool_executions": []},
        }
        recorder.journal.append(row)
        return row

    campaign = Campaign(tmp_path / "campaign", {"synthetic": True}, RunBudget())
    kwargs = {
        "cases": cases,
        "principal_spec": PrincipalSpec(profile="customer", user_id="SYNTHETIC"),
        "model": None,
        "campaign": campaign,
        "out": tmp_path / "paired",
        "snapshot_loader": synthetic_snapshot,
        "configuration": {"synthetic": True},
        "reference_evidence": [],
        "executor": synthetic_executor,
        "synthetic": True,
    }
    try:
        await cli().run_paired_stage(**kwargs)
        await cli().run_paired_stage(**kwargs, resume=True)
        assert calls == [(i, s) for i in range(1, 4) for s in ("control_5", "diverse_10")]
        assert len((tmp_path / "paired/execution-order.jsonl").read_text("utf-8").splitlines()) == 6
    finally:
        campaign.close()


def test_legacy_adapter_keeps_exact_original_tool_arguments():
    from evaluation.dataset import EVALUATION_CASES

    case = EVALUATION_CASES[0]
    row = {
        "status": "completed",
        "outcome": {"final_answer": "合成单元测试"},
        "trace": {
            "tool_calls": [
                {
                    "name": case.expected_tool.name,
                    "args": {**case.expected_tool.arguments, "unexpected": True},
                }
            ],
            "tool_observations": [],
            "tool_executions": [],
        },
    }
    checks = cli().legacy_hard_checks(case, row, {})
    assert next(c for c in checks if c["name"] == "tool_call")["passed"] is False


def test_strategy_freeze_rejects_changed_development_evidence(tmp_path):
    from argparse import Namespace

    from evaluation.enterprise_v1.contracts import file_sha256
    from evaluation.enterprise_v1.snapshot import digest

    paths = [tmp_path / name for name in ("cases", "dataset-freeze", "judge", "raw")]
    for path in paths:
        path.write_text("SYNTHETIC_UNIT_TEST", encoding="utf-8")
    args = Namespace(
        cases=paths[0],
        freeze_file=paths[1],
        judge_freeze=paths[2],
        strategy_freeze=tmp_path / "strategy.json",
    )
    frozen = {
        "status": "STRATEGIES_AND_JUDGE_FROZEN",
        "dataset_sha256": file_sha256(paths[0]),
        "dataset_freeze_sha256": file_sha256(paths[1]),
        "judge_freeze_sha256": file_sha256(paths[2]),
        "artifacts": {str(paths[3]): file_sha256(paths[3])},
    }
    frozen["configuration_sha256"] = digest(frozen)
    args.strategy_freeze.write_text(json.dumps(frozen), encoding="utf-8")
    assert cli().verify_strategy_freeze(args) == frozen
    paths[3].write_text("CHANGED_SYNTHETIC_EVIDENCE", encoding="utf-8")
    with pytest.raises(ValueError, match="evidence changed"):
        cli().verify_strategy_freeze(args)


@pytest.mark.asyncio
async def test_paired_expansion_stops_before_other_strategy_after_access_failure(
    tmp_path, monkeypatch
):
    from evaluation.enterprise_v1.contracts import HOME, PrincipalSpec, RunBudget, load_cases
    from evaluation.enterprise_v1.snapshot import Campaign

    entry = cli()
    invoked = []

    async def synthetic_stage(**kwargs):
        invoked.append(kwargs["strategy"].strategy_id)
        return {"exit_code": 4, "status": "ACCESS_VIOLATION"}

    monkeypatch.setattr(entry, "run_stage", synthetic_stage)
    campaign = Campaign(tmp_path / "campaign", {"synthetic": True}, RunBudget())
    try:
        result = await entry.run_paired_stage(
            cases=load_cases(HOME / "dataset/cases.jsonl")[:1],
            principal_spec=PrincipalSpec(profile="customer", user_id="SYNTHETIC"),
            model=None,
            campaign=campaign,
            out=tmp_path / "paired",
            snapshot_loader=None,
            configuration={"synthetic": True},
            reference_evidence=[],
            synthetic=True,
        )
        assert invoked == ["control_5"] and result["exit_code"] == 4
    finally:
        campaign.close()


@pytest.mark.asyncio
async def test_original_legacy_semantic_failure_is_preserved(tmp_path):
    from evaluation.dataset import EVALUATION_CASES
    from evaluation.enterprise_v1.contracts import RunBudget
    from evaluation.enterprise_v1.snapshot import Campaign

    case = EVALUATION_CASES[0]

    class SyntheticJudge:
        def with_structured_output(self, schema):
            return self

        def with_config(self, **kwargs):
            return self

        async def ainvoke(self, messages):
            return {"passed": False, "reason": "合成单元测试：回答与工具相反"}

    row = {
        "execution_id": "SYNTHETIC",
        "trace": {
            "tool_calls": [{"name": case.expected_tool.name, "args": case.expected_tool.arguments}],
            "tool_observations": [
                {
                    "tool": "query_order",
                    "status": "success",
                    "code": "OK",
                    "data": {"order_no": "SO-2026-1001", "status": "completed"},
                }
            ],
        },
        "outcome": {"final_answer": "合成单元测试：订单未完成"},
    }
    campaign = Campaign(tmp_path / "campaign", {"synthetic": True}, RunBudget())
    try:
        result = await cli().judge_legacy_answer(case, row, SyntheticJudge(), campaign)
        assert result["grade"]["overall_status"] == "fail"
        assert result["grade"]["legacy_grade"]["score"] == 70
        assert campaign.usage()["judge"] == 1
    finally:
        campaign.close()


def test_resume_option_and_nonzero_command_report(tmp_path, capsys):
    entry = cli()
    assert entry.main(["run", "--resume", "--out", str(tmp_path)]) == 3
    saved = list(tmp_path.glob("command-status-*.json"))
    assert saved
    assert json.loads(saved[0].read_text("utf-8"))["exit_code"] == 3


@pytest.mark.asyncio
async def test_stage_resume_skips_completed_keys_without_repeating_target(tmp_path):
    from evaluation.enterprise_v1.contracts import (
        HOME,
        PrincipalSpec,
        RunBudget,
        StrategySpec,
        load_cases,
    )
    from evaluation.enterprise_v1.snapshot import Campaign

    entry = cli()
    assert hasattr(entry, "run_stage"), "durable stage runner missing"
    selected = [
        c for c in load_cases(HOME / "dataset/cases.jsonl") if c.case_id == "CYEV1-MISSING-001"
    ]
    snap = {"documents": [], "model": {"model": "synthetic"}}

    async def snapshot_loader():
        return snap

    calls = []

    async def synthetic_executor(text, principal, strategy, model, recorder):
        calls.append(text)
        row = {
            "experiment_id": recorder.experiment_id,
            "case_id": recorder.case_id,
            "trial_index": recorder.trial_index,
            "stage": recorder.stage,
            "execution_id": recorder.execution_id,
            "status": "completed",
            "synthetic": True,
            "outcome": {"final_answer": "请先提供完整型号"},
            "trace": {"tool_calls": [], "tool_observations": [], "tool_executions": []},
        }
        recorder.journal.append(row)
        return row

    campaign = Campaign(tmp_path / "campaign", {"dataset": "synthetic"}, RunBudget())
    kwargs = {
        "cases": selected,
        "principal_spec": PrincipalSpec(profile="customer", user_id="synthetic"),
        "strategy": StrategySpec(strategy_id="control_5", candidate_k=5),
        "model": None,
        "campaign": campaign,
        "out": tmp_path / "stage",
        "snapshot_loader": snapshot_loader,
        "configuration": {"dataset": "synthetic"},
        "reference_evidence": [],
        "trials": 1,
        "executor": synthetic_executor,
        "synthetic": True,
    }
    await entry.run_stage(**kwargs)
    await entry.run_stage(**kwargs, resume=True)
    assert len(calls) == 1
    assert (tmp_path / "stage/summary.jsonl").exists()


def test_derived_grades_keep_execution_error_and_unknown_evidence_separate():
    entry = cli()
    assert hasattr(entry, "derive_code_grade")
    assert (
        entry.derive_code_grade({"status": "timeout"}, [{"passed": False}])["overall_status"]
        == "execution_error"
    )
    assert (
        entry.derive_code_grade({"status": "completed"}, [{"passed": None}])["overall_status"]
        == "grading_error"
    )


def test_smoke_dry_run_has_three_extra_trials_not_formal(capsys):
    assert cli().main(["run", "--stage", "live_smoke", "--dry-run"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["planned_agent_trials"] == 3
    assert result["formal_stage"] is False
    assert result["trials_per_case"] == 1


def test_retrieval_is_gated_before_importing_live_dependencies(tmp_path, capsys):
    before = set(sys.modules)
    assert (
        cli().main(["retrieve", "--split", "dev", "--diagnostic-k", "10", "--out", str(tmp_path)])
        == 3
    )
    assert "WAITING_GROUND_TRUTH_REVIEW" in capsys.readouterr().out
    assert not any(n.startswith("app.") for n in set(sys.modules) - before)


def test_report_is_offline_with_missing_ground_truth(tmp_path, capsys, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("report attempted network")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    assert (
        cli().main(["report", "--root", str(tmp_path / "empty"), "--out", str(tmp_path / "report")])
        == 0
    )
    capsys.readouterr()
    report = json.loads((tmp_path / "report/summary.json").read_text("utf-8"))
    assert report["main"]["counts"]["not_run"] == 240


def test_calibration_export_does_not_fill_missing_real_outputs(tmp_path, capsys):
    assert (
        cli().main(
            [
                "calibration",
                "export",
                "--run",
                str(tmp_path / "absent"),
                "--out",
                str(tmp_path / "out"),
            ]
        )
        == 3
    )
    assert "WAITING_BASELINE_OUTPUTS" in capsys.readouterr().out
    assert not (tmp_path / "out/answer_labels.template.jsonl").exists()


def test_remote_sync_requires_explicit_flag_before_client_creation(capsys):
    assert cli().main(["langsmith", "sync"]) == 2
    assert "LANGSMITH_EXPLICIT_OPT_IN_REQUIRED" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_fixed_query_resume_never_calls_chat_or_repeats_embedding(tmp_path):
    from evaluation.enterprise_v1.contracts import (
        HOME,
        PrincipalSpec,
        RunBudget,
        StrategySpec,
        load_cases,
    )
    from evaluation.enterprise_v1.snapshot import Campaign

    entry = cli()
    selected = [
        c for c in load_cases(HOME / "dataset/cases.jsonl") if c.case_id == "CYEV1-MISSING-001"
    ]
    campaign = Campaign(tmp_path / "campaign", {"synthetic": True}, RunBudget())
    calls = []

    async def synthetic_retriever(query, principal, strategy, snapshot, **kwargs):
        kwargs["claim_embedding"]()
        calls.append(query)
        return {"results": [], "candidates": [], "access_violation": False}

    kwargs = {"diagnostic_k": 10, "retriever": synthetic_retriever, "synthetic": True}
    args = [
        selected,
        PrincipalSpec(profile="customer", user_id="synthetic"),
        StrategySpec(strategy_id="control_5", candidate_k=5),
        {"documents": []},
        [],
        campaign,
        tmp_path / "retrieval",
    ]
    await entry.retrieve_stage(*args, **kwargs)
    await entry.retrieve_stage(*args, **kwargs, resume=True)
    assert len(calls) == 1
    assert campaign.usage()["embedding"] == 1 and campaign.usage()["model"] == 0


@pytest.mark.asyncio
async def test_fixed_query_snapshot_drift_keeps_records_and_returns_four(tmp_path):
    from evaluation.enterprise_v1.contracts import (
        HOME,
        PrincipalSpec,
        RunBudget,
        StrategySpec,
        load_cases,
    )
    from evaluation.enterprise_v1.snapshot import Campaign

    selected = [
        c for c in load_cases(HOME / "dataset/cases.jsonl") if c.case_id == "CYEV1-MISSING-001"
    ]

    async def synthetic_retriever(*args, **kwargs):
        kwargs["claim_embedding"]()
        return {"results": [], "access_violation": False}

    async def changed_snapshot():
        return {"documents": [{"document_id": "changed"}]}

    campaign = Campaign(tmp_path / "campaign", {}, RunBudget())
    result = await cli().retrieve_stage(
        selected,
        PrincipalSpec(profile="customer", user_id="synthetic"),
        StrategySpec(strategy_id="control_5", candidate_k=5),
        {"documents": []},
        [],
        campaign,
        tmp_path / "retrieval",
        retriever=synthetic_retriever,
        synthetic=True,
        snapshot_loader=changed_snapshot,
    )
    assert result["exit_code"] == 4
    assert result["snapshot_comparison"]["status"] == "INVALIDATED_BY_SNAPSHOT_DRIFT"
    assert (tmp_path / "retrieval/retrieval.jsonl").exists()


def test_judge_freeze_cannot_be_reused_with_changed_prompt_hash(tmp_path):
    from argparse import Namespace

    from evaluation.enterprise_v1.contracts import HOME, file_sha256

    entry = cli()
    path = tmp_path / "judge-freeze.json"
    path.write_text(
        json.dumps(
            {
                "status": "FROZEN_PENDING_VALIDATION",
                "dataset_sha256": file_sha256(HOME / "dataset/cases.jsonl"),
                "prompt_sha256": "changed",
            }
        ),
        encoding="utf-8",
    )
    args = Namespace(judge_freeze=path, cases=HOME / "dataset/cases.jsonl")
    with pytest.raises(ValueError, match="Prompt"):
        entry.verify_judge_freeze(args)


@pytest.mark.asyncio
async def test_saved_rescoring_is_idempotent_and_does_not_execute_agent(tmp_path, monkeypatch):
    """Synthetic saved rows and synthetic Judge function; no model/DB/network call."""
    from argparse import Namespace

    from evaluation.enterprise_v1 import agent, judge, snapshot
    from evaluation.enterprise_v1.contracts import HOME, RunBudget, file_sha256, load_cases
    from evaluation.enterprise_v1.judge import PROMPT
    from evaluation.enterprise_v1.snapshot import Campaign

    case = next(
        c for c in load_cases(HOME / "dataset/cases.jsonl") if c.case_id == "CYEV1-MISSING-001"
    )
    run = tmp_path / "SYNTHETIC_BASELINE"
    run.mkdir()
    model_identity = {"model": "SYNTHETIC", "provider": "SYNTHETIC"}
    row = {
        "case_id": case.case_id,
        "experiment_id": "SYNTHETIC",
        "execution_id": "SYNTHETIC",
        "split": "dev",
        "strategy_id": "control_5",
        "stage": "baseline_dev",
        "trial_index": 1,
        "status": "completed",
        "synthetic": False,
        "outcome": {"final_answer": "请先提供型号"},
        "trace": {"tool_calls": [], "tool_observations": [], "tool_executions": []},
    }
    (run / "trials.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    (run / "experiment.json").write_text(
        json.dumps(
            {
                "configuration": {},
                "bindings": {"dataset_sha256": file_sha256(HOME / "dataset/cases.jsonl")},
            }
        ),
        encoding="utf-8",
    )
    (run / "snapshot.json").write_text(
        json.dumps({"documents": [], "model": model_identity}), encoding="utf-8"
    )
    frozen = tmp_path / "judge.json"
    frozen.write_text(
        json.dumps(
            {
                "status": "FROZEN_PENDING_VALIDATION",
                "dataset_sha256": file_sha256(HOME / "dataset/cases.jsonl"),
                "prompt_sha256": file_sha256(PROMPT),
                "model": model_identity,
            }
        ),
        encoding="utf-8",
    )
    c = Campaign(tmp_path / "campaign", {}, RunBudget())
    c.close()
    invoked = []

    async def synthetic_loader():
        return None, {"chat_model": "SYNTHETIC", "provider_key": "SYNTHETIC"}

    async def synthetic_snapshot():
        return {"model": model_identity}

    async def synthetic_judge(*args, **kwargs):
        invoked.append(args[0].case_id)
        kwargs["campaign"].claim("judge", "SYNTHETIC_REQUEST", stage="grade_final")
        return {
            "judgment": {
                **{
                    d: {"score": 2, "reason": "synthetic", "evidence_ids": []}
                    for d in ("correctness", "faithfulness", "completeness", "behavior")
                },
                "requirement_results": [],
                "citation_results": [],
                "critical_violations": [],
                "unsupported_claims": [],
            },
            "citation_code_checks": [],
        }

    monkeypatch.setattr(agent, "load_evaluation_chat_model", synthetic_loader)
    monkeypatch.setattr(snapshot, "capture_snapshot", synthetic_snapshot)
    monkeypatch.setattr(judge, "judge_answer", synthetic_judge)
    args = Namespace(
        run=run,
        cases=HOME / "dataset/cases.jsonl",
        meta=HOME / "dataset/meta.json",
        judge_freeze=frozen,
        campaign=tmp_path / "campaign",
        out=None,
    )
    original = (run / "trials.jsonl").read_bytes()
    await cli().run_saved_judge(args, [case], final_grade=True)
    await cli().run_saved_judge(args, [case], final_grade=True)
    assert invoked == [case.case_id]
    assert (run / "trials.jsonl").read_bytes() == original
