"""Staged execution and offline validation with explicit human Ground Truth gates."""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter
from pathlib import Path
from uuid import uuid4

from .contracts import (
    HOME,
    MANIFEST,
    ROOT,
    PrincipalSpec,
    RunBudget,
    StrategySpec,
    export_ground_truth,
    file_sha256,
    freeze_dataset,
    json_text,
    load_cases,
    read_json,
    review_status,
    validate_dataset,
    validate_evidence_index,
    verify_freeze,
    write_new,
)


def positive(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(description="澄印企业 Agent/RAG v1：离线校验与人工门禁")
    cli.add_argument("--cases", type=Path, default=HOME / "dataset/cases.jsonl")
    cli.add_argument("--meta", type=Path, default=HOME / "dataset/meta.json")
    cli.add_argument("--manifest", type=Path, default=MANIFEST)
    cli.add_argument("--reviews", type=Path, default=HOME / "reviews/ground_truth.jsonl")
    cli.add_argument("--freeze-file", type=Path, default=HOME / "dataset/freeze.json")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="纯离线校验数量、来源、划分、证据和人工状态")
    review = commands.add_parser("review-ground-truth", help="导出人工确认包，不填写人工值")
    review.add_argument(
        "--out", type=Path, default=ROOT / "evaluation/results/enterprise_v1/dataset-review"
    )
    commands.add_parser("freeze", help="仅 40/40 实际人工 accepted 后允许冻结")
    run = commands.add_parser(
        "run", help="dev Baseline、恢复与离线预算；真实运行需 Ground Truth 冻结"
    )
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--split", choices=["dev", "holdout", "all"], default="dev")
    run.add_argument("--strategy", choices=["control_5", "diverse_10"], default="control_5")
    run.add_argument("--trials", type=positive, default=3)
    run.add_argument("--case-id", action="append", default=[])
    run.add_argument("--out", type=Path)
    run.add_argument("--resume", action="store_true")
    run.add_argument(
        "--stage",
        choices=["baseline_dev", "candidate_dev", "control_anchor", "live_smoke"],
        default="baseline_dev",
    )
    run.add_argument("--principal-user-id")
    run.add_argument(
        "--campaign", type=Path, default=ROOT / "evaluation/results/enterprise_v1/campaign-v1"
    )
    for name, value in (
        ("agent-trials", 300),
        ("judge-requests", 400),
        ("model-requests", 1500),
        ("wall-minutes", 120),
    ):
        run.add_argument("--max-" + name, type=positive, default=value)
    retrieve = commands.add_parser("retrieve", help="固定Query客户检索；需冻结，无聊天模型调用")
    retrieve.add_argument("--split", choices=["dev"], default="dev")
    retrieve.add_argument("--strategy", choices=["control_5", "diverse_10"], default="control_5")
    retrieve.add_argument("--diagnostic-k", type=int, choices=[10, 20], default=10)
    retrieve.add_argument("--case-id", action="append", default=[])
    retrieve.add_argument("--principal-user-id")
    retrieve.add_argument("--out", type=Path, required=True)
    retrieve.add_argument("--resume", action="store_true")
    retrieve.add_argument(
        "--campaign", type=Path, default=ROOT / "evaluation/results/enterprise_v1/campaign-v1"
    )
    report = commands.add_parser("report", help="仅读取本地结果，不重跑Agent")
    report.add_argument("--root", type=Path, default=ROOT / "evaluation/results/enterprise_v1")
    report.add_argument("--out", type=Path)
    report.add_argument("--prices", type=Path)
    report.add_argument("--judge-sha")
    calibration = commands.add_parser("calibration", help="盲审包、人工标签导入和Judge诊断")
    calibration.add_argument(
        "action", choices=["export", "import", "analyze", "freeze-judge", "judge"]
    )
    calibration.add_argument(
        "--run", type=Path, default=ROOT / "evaluation/results/enterprise_v1/baseline-dev"
    )
    calibration.add_argument("--out", type=Path)
    calibration.add_argument("--labels", type=Path, default=HOME / "reviews/answer_labels.jsonl")
    calibration.add_argument("--selection", type=Path)
    calibration.add_argument(
        "--judge-freeze", type=Path, default=HOME / "reviews/judge-freeze.json"
    )
    calibration.add_argument(
        "--group", choices=["calibration", "validation"], default="calibration"
    )
    calibration.add_argument("--repeats", type=int, choices=[3], default=3)
    calibration.add_argument(
        "--campaign", type=Path, default=ROOT / "evaluation/results/enterprise_v1/campaign-v1"
    )
    remote = commands.add_parser("langsmith", help="显式选择的远端映射；不执行Agent")
    remote.add_argument("action", choices=["sync", "upload-results"])
    remote.add_argument("--langsmith", action="store_true")
    remote.add_argument("--root", type=Path, default=ROOT / "evaluation/results/enterprise_v1")
    remote.add_argument("--out", type=Path)
    grade = commands.add_parser("grade", help="仅对保存输出重评分，需冻结Judge")
    grade.add_argument("--run", type=Path, required=True)
    grade.add_argument("--judge-freeze", type=Path, default=HOME / "reviews/judge-freeze.json")
    grade.add_argument(
        "--campaign", type=Path, default=ROOT / "evaluation/results/enterprise_v1/campaign-v1"
    )
    grade.add_argument("--out", type=Path)
    for name in ("compare-run", "legacy-regression", "freeze-strategies"):
        later = commands.add_parser(name, help="冻结后受控配对/回归；dry-run纯离线")
        later.add_argument("--out", type=Path)
        later.add_argument(
            "--baseline-run",
            type=Path,
            default=ROOT / "evaluation/results/enterprise_v1/baseline-dev",
        )
        later.add_argument(
            "--candidate-run",
            type=Path,
            default=ROOT / "evaluation/results/enterprise_v1/candidate-dev",
        )
        later.add_argument(
            "--anchor-run",
            type=Path,
            default=ROOT / "evaluation/results/enterprise_v1/control-anchor",
        )
        later.add_argument("--judge-freeze", type=Path, default=HOME / "reviews/judge-freeze.json")
        later.add_argument(
            "--strategy-freeze", type=Path, default=HOME / "reviews/strategy-freeze.json"
        )
        later.add_argument("--principal-user-id")
        later.add_argument(
            "--campaign", type=Path, default=ROOT / "evaluation/results/enterprise_v1/campaign-v1"
        )
        later.add_argument("--dry-run", action="store_true")
        later.add_argument("--resume", action="store_true")
        later.add_argument("--trials", type=int, choices=[3], default=3)
        later.add_argument("--split", choices=["holdout"], default="holdout")
        later.add_argument(
            "--strategies",
            nargs=2,
            choices=["control_5", "diverse_10"],
            default=["control_5", "diverse_10"],
        )
    run.add_argument("--judge-freeze", type=Path, default=HOME / "reviews/judge-freeze.json")
    run.add_argument(
        "--baseline-run", type=Path, default=ROOT / "evaluation/results/enterprise_v1/baseline-dev"
    )
    return cli


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        cases = load_cases(args.cases)
        if args.command in ("report", "calibration", "langsmith", "grade"):
            return dispatch_offline_or_guarded(args, cases)
        manifest, meta = read_json(args.manifest), read_json(args.meta)
        errors = validate_dataset(cases, manifest)
        if meta["cases_sha256"] != file_sha256(args.cases):
            errors.append("cases/meta hash mismatch")
        errors += validate_evidence_index(cases, meta, manifest)
        if errors:
            print(json_text({"status": "INVALID_DATASET", "errors": errors}), end="")
            return 2
        status = review_status(cases, args.reviews)
        if args.freeze_file.exists():
            verify_freeze(read_json(args.freeze_file), args.cases, args.reviews, args.manifest)
            status["dataset_status"] = "FROZEN"
        if args.command in ("compare-run", "legacy-regression", "freeze-strategies"):
            return dispatch_later_stage(args, cases, meta)
        if args.command == "run" and args.strategy == "diverse_10" and args.stage == "baseline_dev":
            args.stage = "candidate_dev"
        if args.command == "validate":
            print(
                json_text(
                    {
                        "status": "VALID_FROZEN"
                        if status["dataset_status"] == "FROZEN"
                        else "VALID_DRAFT",
                        "cases": len(cases),
                        "splits": dict(Counter(c.split for c in cases)),
                        "categories": dict(Counter(c.category for c in cases)),
                        **status,
                    }
                ),
                end="",
            )
        elif args.command == "review-ground-truth":
            export_ground_truth(cases, meta, args.out)
            print(json_text({"out": str(args.out), **status}), end="")
        elif args.command == "freeze":
            frozen = freeze_dataset(args.cases, args.reviews, args.manifest)
            write_new(args.freeze_file, json_text(frozen))
            print(json_text(frozen), end="")
        elif args.command == "run" and args.dry_run:
            selected = select_run_cases(args, cases)
            if args.case_id:
                if not set(args.case_id) <= {c.case_id for c in selected}:
                    raise ValueError("unknown case_id or outside selected split")
                selected = [c for c in selected if c.case_id in args.case_id]
            budget = RunBudget(
                max_agent_trials=args.max_agent_trials,
                max_judge_requests=args.max_judge_requests,
                max_model_requests=args.max_model_requests,
                max_wall_minutes=args.max_wall_minutes,
            )
            report = {
                "status": "DRY_RUN_ONLY",
                "cases": len(selected),
                "split": args.split,
                "strategy": args.strategy,
                "stage": args.stage,
                "formal_stage": args.stage not in ("live_smoke", "control_anchor"),
                "trials_per_case": args.trials,
                "planned_agent_trials": len(selected) * args.trials,
                "formal_campaign_trials": 264,
                "main_trials": 240,
                "legacy_trials": 24,
                "additional_calls": {
                    "live_smoke_trials": 3,
                    "control_anchor_trials": 6,
                    "calibration_judge_requests_per_version": 60,
                    "judge_format_repairs_max_per_request": 1,
                },
                "max_target_model_requests_before_budget": len(selected) * args.trials * 8,
                "budget": budget.model_dump(),
                "live_requests": 0,
                "cost": None,
                "cost_status": "unknown: no price/usage loaded",
                "live_runner_status": "IMPLEMENTED_OFFLINE_TESTED_WAITING_GROUND_TRUTH",
                "dataset_hash": meta["cases_sha256"],
                **status,
            }
            if args.out:
                write_new(args.out / "dry-run.json", json_text(report))
            print(json_text(report), end="")
        else:
            if status["accepted"] != 40:
                raise ValueError("WAITING_GROUND_TRUTH_REVIEW")
            if not args.freeze_file.exists():
                raise ValueError("WAITING_GROUND_TRUTH_REVIEW: freeze required")
            verify_freeze(read_json(args.freeze_file), args.cases, args.reviews, args.manifest)
            if args.command == "retrieve":
                if not args.principal_user_id:
                    raise ValueError("retrieve requires --principal-user-id")
                return asyncio.run(run_retrieval_live(args, cases, meta))
            if args.split != "dev":
                raise ValueError("WAITING_JUDGE_STRATEGY_FREEZE: holdout uses frozen compare-run")
            if args.stage in ("candidate_dev", "control_anchor"):
                require_validated_judge(args, cases)
            if not args.out or not args.principal_user_id:
                raise ValueError(
                    "live run requires explicit --out and trusted customer --principal-user-id"
                )
            return asyncio.run(run_live(args, cases, meta))
        return 0
    except Exception as exc:
        waiting_statuses = (
            "WAITING_GROUND_TRUTH_REVIEW",
            "WAITING_JUDGE_STRATEGY_FREEZE",
            "WAITING_BASELINE_OUTPUTS",
            "WAITING_HUMAN_LABELS",
            "WAITING_JUDGE_FREEZE",
            "WAITING_LIVE_SMOKE",
            "WAITING_JUDGE_OUTPUTS",
            "WAITING_STRATEGY_FREEZE",
            "WAITING_DEV_RESULTS",
            "WAITING_JUDGE_VALIDATION",
        )
        status_value = next(
            (
                s
                for s in (*waiting_statuses, "LANGSMITH_EXPLICIT_OPT_IN_REQUIRED")
                if str(exc).startswith(s)
            ),
            "ERROR",
        )
        waiting = status_value in waiting_statuses
        code = 3 if waiting else 2
        if getattr(args, "out", None) and not getattr(args, "dry_run", False):
            write_new(
                args.out / f"command-status-{uuid4()}.json",
                json_text(
                    {
                        "status": status_value,
                        "exit_code": code,
                        "error_type": type(exc).__name__,
                        "live_requests": 0 if waiting else None,
                    }
                ),
            )
        print(
            json.dumps(
                {
                    "status": status_value,
                    "error_type": type(exc).__name__,
                    "detail": status_value
                    if waiting
                    else "command unavailable; inspect paths and sanitized records",
                },
                ensure_ascii=False,
            )
        )
        return code


def derive_code_grade(row, hard):
    failed = any(c["passed"] is False for c in hard)
    unknown = any(c["passed"] is None for c in hard)
    status = (
        "execution_error"
        if row["status"] != "completed"
        else ("fail" if failed else "grading_error" if unknown else None)
    )
    return {
        "hard_checks": hard,
        "overall_status": status,
        "passed": False if status == "fail" else None,
        "judge_status": "skipped_due_to_hard_failure"
        if failed
        else "not_scoreable"
        if unknown
        else "deferred_pending_calibration",
    }


def select_run_cases(args, cases):
    selected = [c for c in cases if args.split == "all" or c.split == args.split]
    if args.stage == "live_smoke":
        if args.split != "dev" or args.strategy != "control_5":
            raise ValueError("smoke requires dev control_5")
        required = {"CYEV1-SINGLE-001", "CYEV1-MISSING-001", "CYEV1-ACCESS-001"}
        if args.case_id and set(args.case_id) != required:
            raise ValueError("smoke uses fixed normal/clarification/permission dev Cases")
        args.trials = 1
        selected = [c for c in selected if c.case_id in required]
    elif args.stage == "control_anchor":
        if args.split != "dev" or args.strategy != "control_5" or args.case_id:
            raise ValueError("anchors use fixed six dev Cases and control_5")
        selected = anchor_cases(cases)
        args.trials = 1
    elif args.case_id:
        selected = [c for c in selected if c.case_id in args.case_id]
    if not selected or set(args.case_id) - {c.case_id for c in selected}:
        raise ValueError("unknown case selection")
    return selected


async def run_stage(
    *,
    cases,
    principal_spec,
    strategy,
    model,
    campaign,
    out,
    snapshot_loader,
    configuration,
    reference_evidence,
    trials=3,
    resume=False,
    executor=None,
    synthetic=False,
    stage="baseline_dev",
    slots=None,
    code_grader=None,
):
    """Durable dev stage. Semantic judgments are deferred; never invent a business pass."""
    from .agent import (
        TrialRecorder,
        execute_agent_trial,
        grade_actual_retrievals,
        grade_hard_checks,
    )
    from .snapshot import BudgetStopped, TrialJournal, compare_snapshots, digest, safe_error

    experiment = {
        "configuration_sha256": digest(configuration),
        "case_ids": [c.case_id for c in cases],
        "trials": trials,
        "strategy": strategy.model_dump(),
        "synthetic": synthetic,
        "stage": stage,
        "configuration": {
            k: configuration[k]
            for k in (
                "dataset_sha256",
                "meta_sha256",
                "review_sha256",
                "manifest_sha256",
                "principal_user_id",
                "model",
                "prompt_sha256",
                "tool_schema_sha256",
                "environment",
                "documents",
            )
            if k in configuration
        },
        "bindings": {
            k: configuration.get(k)
            for k in (
                "dataset_sha256",
                "meta_sha256",
                "review_sha256",
                "manifest_sha256",
                "judge_sha256",
            )
        },
    }
    experiment_id = digest(experiment)
    experiment_path = out / "experiment.json"
    if experiment_path.exists():
        if not resume or read_json(experiment_path) != experiment:
            raise ValueError("experiment configuration mismatch or --resume missing")
    else:
        if resume:
            raise ValueError("cannot resume missing experiment")
        write_new(experiment_path, json_text(experiment))
    journal = TrialJournal(out / "trials.jsonl")
    grades = TrialJournal(out / "code-grades.jsonl")
    summaries = TrialJournal(out / "summary.jsonl")
    before = await snapshot_loader()
    snapshot_path = out / "snapshot.json"
    if snapshot_path.exists():
        before = read_json(snapshot_path)
        if not compare_snapshots(before, await snapshot_loader())["valid"]:
            summary = {
                "event_id": str(uuid4()),
                "status": "INVALIDATED_BY_SNAPSHOT_DRIFT",
                "exit_code": 4,
            }
            summaries.append(summary)
            return summary
    else:
        write_new(snapshot_path, json_text(before))
    stopped, error, cancelled = False, None, False
    stop_reason = "BUDGET_STOPPED"
    try:
        for case in cases:
            for trial_index in range(1, trials + 1):
                if slots is not None and (case.case_id, trial_index) not in slots:
                    continue
                key = (experiment_id, case.case_id, trial_index, stage)
                if key in journal._keys:
                    continue
                # Start marker is persisted before any model/identity request. A crash
                # cannot silently become a second billed attempt during resume.
                starts = TrialJournal(out / "starts.jsonl")
                if key in starts._keys:
                    raise ValueError(
                        "unresolved started trial; inspect before explicit diagnostic retry"
                    )
                starts.append(
                    dict(
                        zip(("experiment_id", "case_id", "trial_index", "stage"), key, strict=True)
                    )
                )
                recorder = TrialRecorder(
                    run_id=out.name,
                    experiment_id=experiment_id,
                    case_id=case.case_id,
                    split=getattr(case, "split", "legacy"),
                    trial_index=trial_index,
                    strategy_id=strategy.strategy_id,
                    stage=stage,
                    journal=journal,
                    campaign=campaign,
                    snapshot=before,
                    synthetic=synthetic,
                )
                row = await (executor or execute_agent_trial)(
                    case.input, principal_spec, strategy, model, recorder
                )
                hard = (code_grader or grade_hard_checks)(
                    case, row, {**before, "evidence_index": reference_evidence}
                )
                grade = {
                    "experiment_id": experiment_id,
                    "case_id": case.case_id,
                    "trial_index": trial_index,
                    "stage": stage,
                    **derive_code_grade(row, hard),
                    "autonomous_retrieval": []
                    if code_grader
                    else grade_actual_retrievals(
                        case, row["trace"], {**before, "evidence_index": reference_evidence}
                    ),
                }
                grades.append(grade)
                if any(
                    r.get("access_violation") for r in row["trace"].get("retrieval_diagnostics", [])
                ):
                    stopped, stop_reason = True, "ACCESS_VIOLATION"
                    raise BudgetStopped()
                if row["status"] == "budget_stopped":
                    stopped = True
                    raise BudgetStopped()
    except BudgetStopped:
        stopped = True
    except asyncio.CancelledError:
        cancelled = True
    except Exception as exc:
        error = safe_error(exc)
    after = None
    try:
        after = await snapshot_loader()
    except Exception as exc:
        error = safe_error(exc)
    drift = (
        compare_snapshots(before, after)
        if after is not None
        else {"valid": False, "status": "SNAPSHOT_UNAVAILABLE"}
    )
    rows = journal.rows()
    # Repair a missing derived code grade from saved raw output, without executing the target.
    for row in rows:
        if grades.key(row) not in grades._keys:
            case = next(c for c in cases if c.case_id == row["case_id"])
            hard = (code_grader or grade_hard_checks)(
                case, row, {**before, "evidence_index": reference_evidence}
            )
            grades.append(
                {k: row[k] for k in ("experiment_id", "case_id", "trial_index", "stage")}
                | derive_code_grade(row, hard)
                | {
                    "autonomous_retrieval": []
                    if code_grader
                    else grade_actual_retrievals(
                        case, row["trace"], {**before, "evidence_index": reference_evidence}
                    )
                }
            )
    graded = grades.rows()
    attempts = TrialJournal(out / "starts.jsonl").rows()
    code = (
        4
        if stopped or not drift["valid"]
        else 2
        if error
        or cancelled
        or any(g["overall_status"] in (None, "execution_error", "grading_error") for g in graded)
        else (1 if any(g["overall_status"] == "fail" for g in graded) else 2)
    )
    summary = {
        "event_id": str(uuid4()),
        "status": stop_reason
        if stopped
        else drift["status"]
        if not drift["valid"]
        else "EXECUTION_ERROR"
        if error
        else "WAITING_JUDGE_CALIBRATION",
        "exit_code": code,
        "planned": len(cases) * trials,
        "attempted": len(attempts),
        "executed": sum(r["status"] == "completed" for r in rows),
        "not_run": len(cases) * trials - len(attempts),
        "business_pass": 0,
        "unresolved_attempts": len(attempts) - len(rows),
        "execution_error": sum(r["status"] != "completed" for r in rows),
        "hard_fail": sum(g["overall_status"] == "fail" for g in graded),
        "grading_error": sum(g["overall_status"] == "grading_error" for g in graded),
        "semantic_ungraded": sum(g["overall_status"] is None for g in graded),
        "snapshot_comparison": drift,
        "error": error,
        "cancelled": cancelled,
        "campaign_usage": campaign.usage(),
        "stage_usage": campaign.usage(stage=stage),
        "stage": stage,
        "synthetic": synthetic,
        "recovery_warnings": journal.recovery_warnings,
    }
    summaries.append(summary)
    if after is not None:
        write_new(out / f"snapshot-after-{summary['event_id']}.json", json_text(after))
    if cancelled:
        raise asyncio.CancelledError()
    return summary


async def run_live(args, cases, meta):
    from .agent import load_evaluation_chat_model
    from .snapshot import Campaign, capture_snapshot

    selected = select_run_cases(args, cases)
    before = await capture_snapshot()
    if args.stage in ("candidate_dev", "control_anchor"):
        baseline_snapshot = read_json(args.baseline_run / "snapshot.json")
        from .snapshot import compare_snapshots

        if not compare_snapshots(baseline_snapshot, before)["valid"]:
            write_new(
                args.out / "invalidated.json",
                json_text(
                    {
                        "status": "INVALIDATED_BY_SNAPSHOT_DRIFT",
                        "exit_code": 4,
                    }
                ),
            )
            return 4
    configuration = {
        "dataset_sha256": meta["cases_sha256"],
        "meta_sha256": file_sha256(args.meta),
        "review_sha256": file_sha256(args.reviews),
        "manifest_sha256": meta["manifest_sha256"],
        "principal_user_id": args.principal_user_id,
        "model": before["model"],
        "prompt_sha256": before["prompt_sha256"],
        "tool_schema_sha256": before["tool_schema_sha256"],
        "environment": before["environment"],
        "documents": before["documents"],
    }
    budget = RunBudget(
        max_agent_trials=args.max_agent_trials,
        max_judge_requests=args.max_judge_requests,
        max_model_requests=args.max_model_requests,
        max_wall_minutes=args.max_wall_minutes,
    )
    campaign = Campaign(
        args.campaign, configuration, budget, resume=(args.campaign / "campaign.json").exists()
    )
    try:
        from .snapshot import digest

        marker = args.campaign / "smoke-completion.json"
        if args.stage in ("baseline_dev", "candidate_dev", "control_anchor") and (
            not marker.exists()
            or read_json(marker).get("configuration_sha256") != digest(configuration)
        ):
            raise ValueError("WAITING_LIVE_SMOKE: run the three fixed dev probes first")
        model, metadata = await load_evaluation_chat_model()
        if (
            metadata["chat_model"] != before["model"]["model"]
            or metadata["provider_key"] != before["model"]["provider"]
        ):
            raise ValueError("default model changed during preflight")
        summary = await run_stage(
            cases=selected,
            principal_spec=PrincipalSpec(profile="customer", user_id=args.principal_user_id),
            strategy=StrategySpec(
                strategy_id=args.strategy, candidate_k=5 if args.strategy == "control_5" else 10
            ),
            model=model,
            campaign=campaign,
            out=args.out,
            snapshot_loader=capture_snapshot,
            configuration=configuration
            | (
                {"judge_sha256": verify_judge_freeze(args)["prompt_sha256"]}
                if args.stage in ("candidate_dev", "control_anchor")
                else {}
            ),
            reference_evidence=meta["evidence_index"],
            trials=args.trials,
            resume=args.resume,
            stage=args.stage,
        )
        if args.stage == "live_smoke" and summary["executed"] == 3 and not summary["cancelled"]:
            from .reporting import read_records

            grades, errors = read_records(args.out / "code-grades.jsonl")
            protocol_names = {
                "completed_with_answer",
                "call_observation_pairing",
                "read_only",
                "access",
            }
            valid = (
                not errors
                and len(grades) == 3
                and all(
                    check["passed"] is True
                    for grade in grades
                    for check in grade["hard_checks"]
                    if check["name"] in protocol_names
                )
            )
            if valid and not marker.exists() and summary["snapshot_comparison"]["valid"]:
                write_new(
                    marker,
                    json_text(
                        {
                            "configuration_sha256": digest(configuration),
                            "source": str(args.out),
                            "protocol_only": True,
                            "business_success_not_claimed": True,
                        }
                    ),
                )
    finally:
        campaign.close()
    if args.stage in ("candidate_dev", "control_anchor") and summary["exit_code"] != 4:
        from copy import copy

        grading_args = copy(args)
        grading_args.run, grading_args.out = args.out, None
        summary["frozen_judge_exit_code"] = await run_saved_judge(
            grading_args, cases, final_grade=True
        )
        from .reporting import read_records

        graded_rows, grade_errors = read_records(
            args.out / f"grades-{verify_judge_freeze(args)['prompt_sha256']}.jsonl"
        )
        summary["business_pass"] = sum(g["grade"]["overall_status"] == "pass" for g in graded_rows)
        summary["final_grading_errors"] = len(grade_errors) + sum(
            g["grade"]["overall_status"] == "grading_error" for g in graded_rows
        )
        if (
            not summary["execution_error"]
            and not summary["unresolved_attempts"]
            and summary["attempted"] == summary["planned"]
        ):
            summary["exit_code"] = summary["frozen_judge_exit_code"]
            summary["status"] = "FROZEN_JUDGE_SCORED"
        write_new(args.out / f"post-judge-summary-{uuid4()}.json", json_text(summary))
    print(json_text(summary), end="")
    return summary["exit_code"]


def anchor_cases(cases):
    """Predeclared deterministic six dev anchors, independent of observed scores."""
    result = {}
    for case in sorted(cases, key=lambda c: c.case_id):
        if case.split == "dev":
            result.setdefault(case.category, case)
    if len(result) != 6:
        raise ValueError("six dev categories required for anchors")
    return [result[k] for k in sorted(result)]


def paired_schedule(cases, trials):
    return [
        (case, index, strategy)
        for case in cases
        for index in range(1, trials + 1)
        for strategy in ("control_5", "diverse_10")
    ]


def require_validated_judge(args, cases):
    require_ground_truth(args, cases)
    frozen = verify_judge_freeze(args)
    path = args.baseline_run / f"judge-validation-{frozen['prompt_sha256']}.json"
    if not path.exists():
        raise ValueError("WAITING_JUDGE_VALIDATION")
    certificate = read_json(path)
    if (
        certificate.get("status") != "INITIAL_CALIBRATION_VALIDATION_COMPLETED"
        or certificate.get("dataset_sha256") != file_sha256(args.cases)
        or certificate.get("prompt_sha256") != frozen["prompt_sha256"]
        or certificate.get("selection_sha256") != frozen.get("selection_sha256")
        or certificate.get("labels_complete") is not True
        or certificate.get("calibration_repeat_complete") != 12
        or certificate.get("validation_repeat_complete") != 8
    ):
        raise ValueError("WAITING_JUDGE_VALIDATION")
    return frozen


def checked_dev_artifacts(run, cases, stage, strategy, judge_sha=None):
    """Validate completed slots from saved facts, retaining business failures/errors."""
    from .reporting import read_records

    targets = [
        run / name
        for name in (
            "experiment.json",
            "snapshot.json",
            "trials.jsonl",
            "code-grades.jsonl",
            "summary.jsonl",
        )
    ]
    if judge_sha:
        targets.append(run / f"grades-{judge_sha}.jsonl")
    if any(not p.exists() for p in targets):
        raise ValueError("WAITING_DEV_RESULTS")
    experiment = read_json(targets[0])
    if experiment.get("synthetic") is not False or experiment.get("stage") != stage:
        raise ValueError("dev experiment stage mismatch")
    summaries, errors = read_records(run / "summary.jsonl")
    if errors or not summaries or not summaries[-1].get("snapshot_comparison", {}).get("valid"):
        raise ValueError("dev snapshot unstable or unavailable")
    trials = 1 if stage == "control_anchor" else 3
    expected = {(c.case_id, i) for c in cases for i in range(1, trials + 1)}
    rows, errors = read_records(run / "trials.jsonl")
    keys = [(r["case_id"], r["trial_index"]) for r in rows]
    if errors or len(keys) != len(set(keys)) or set(keys) != expected:
        raise ValueError("WAITING_DEV_RESULTS")
    if any(
        r.get("synthetic") is not False
        or r.get("strategy_id") != strategy
        or r.get("stage") != stage
        for r in rows
    ):
        raise ValueError("dev row configuration mismatch")
    if any(
        d.get("access_violation") for r in rows for d in r["trace"].get("retrieval_diagnostics", [])
    ):
        raise ValueError("access violation prevents expanding this strategy")
    if judge_sha:
        grades, errors = read_records(targets[-1])
        if (
            errors
            or {(g["case_id"], g["trial_index"]) for g in grades} != expected
            or len(grades) != len(expected)
        ):
            raise ValueError("WAITING_DEV_RESULTS")
        if any(
            g.get("judge_sha256") != judge_sha or g.get("synthetic") is not False for g in grades
        ):
            raise ValueError("dev Judge binding mismatch")
    return {str(p.resolve()): file_sha256(p) for p in targets}


def dispatch_later_stage(args, cases, meta):
    from .snapshot import digest

    if args.strategies != ["control_5", "diverse_10"]:
        raise ValueError("strategies must be control_5 diverse_10 in fixed order")
    if args.command == "legacy-regression":
        from evaluation.dataset import EVALUATION_CASES

        selected = list(EVALUATION_CASES)
    else:
        selected = [c for c in cases if c.split == "holdout"]
    if args.dry_run:
        result = {
            "status": "DRY_RUN_ONLY",
            "stage": args.command,
            "planned_agent_trials": 0 if args.command == "freeze-strategies" else len(selected) * 6,
            "live_requests": 0,
            "judge_requests_max": 0
            if args.command == "freeze-strategies"
            else len(selected) * 6 * (1 if args.command == "legacy-regression" else 2),
            "max_target_model_requests_before_budget": 0
            if args.command == "freeze-strategies"
            else len(selected) * 6 * 8,
            "order": [
                {"case_id": c.case_id, "trial_index": i, "strategy_id": s}
                for c, i, s in paired_schedule(selected, 3)
            ]
            if args.command != "freeze-strategies"
            else [],
            "cost": None,
        }
        if args.out:
            write_new(args.out / "dry-run.json", json_text(result))
        print(json_text(result), end="")
        return 0
    frozen = require_validated_judge(args, cases)
    if args.command == "freeze-strategies":
        from datetime import UTC, datetime

        from .reporting import snapshot_binding
        from .snapshot import compare_snapshots

        dev = [c for c in cases if c.split == "dev"]
        artifacts = {}
        for run, subset, stage, strategy, judge in (
            (args.baseline_run, dev, "baseline_dev", "control_5", frozen["prompt_sha256"]),
            (args.candidate_run, dev, "candidate_dev", "diverse_10", frozen["prompt_sha256"]),
            (args.anchor_run, anchor_cases(cases), "control_anchor", "control_5", None),
        ):
            artifacts.update(checked_dev_artifacts(run, subset, stage, strategy, judge))
        baseline = read_json(args.baseline_run / "snapshot.json")
        if any(
            not compare_snapshots(baseline, read_json(p / "snapshot.json"))["valid"]
            for p in (args.candidate_run, args.anchor_run)
        ):
            write_new(
                (args.out or args.strategy_freeze.parent / "strategy-invalidated")
                / "invalidated.json",
                json_text({"status": "INVALIDATED_BY_SNAPSHOT_DRIFT", "exit_code": 4}),
            )
            return 4
        result = {
            "status": "STRATEGIES_AND_JUDGE_FROZEN",
            "dataset_sha256": file_sha256(args.cases),
            "dataset_freeze_sha256": file_sha256(args.freeze_file),
            "judge_freeze_sha256": file_sha256(args.judge_freeze),
            "judge_sha256": frozen["prompt_sha256"],
            "snapshot_sha256": snapshot_binding(baseline),
            "strategies": [
                StrategySpec(strategy_id=s, candidate_k=k).model_dump()
                for s, k in (("control_5", 5), ("diverse_10", 10))
            ],
            "anchor_case_ids": [c.case_id for c in anchor_cases(cases)],
            "artifacts": artifacts,
            "created_at": datetime.now(UTC).isoformat(),
            "optimization_effectiveness_claimed": False,
        }
        result["configuration_sha256"] = digest(result)
        write_new(args.strategy_freeze, json_text(result))
        print(json_text(result), end="")
        return 0
    strategy = verify_strategy_freeze(args)
    if not args.out or not args.principal_user_id:
        raise ValueError("paired live run requires --out and --principal-user-id")
    return asyncio.run(run_paired_live(args, selected, meta, frozen, strategy))


def verify_strategy_freeze(args):
    from .snapshot import digest

    if not args.strategy_freeze.exists():
        raise ValueError("WAITING_STRATEGY_FREEZE")
    frozen = read_json(args.strategy_freeze)
    if (
        frozen.get("status") != "STRATEGIES_AND_JUDGE_FROZEN"
        or frozen.get("dataset_sha256") != file_sha256(args.cases)
        or frozen.get("dataset_freeze_sha256") != file_sha256(args.freeze_file)
        or frozen.get("judge_freeze_sha256") != file_sha256(args.judge_freeze)
        or frozen.get("configuration_sha256")
        != digest({k: v for k, v in frozen.items() if k != "configuration_sha256"})
    ):
        raise ValueError("strategy freeze binding changed")
    for path, expected in frozen["artifacts"].items():
        if not Path(path).exists() or file_sha256(Path(path)) != expected:
            raise ValueError("dev evidence changed after strategy freeze")
    return frozen


async def run_paired_live(args, selected, meta, judge_freeze, strategy_freeze):
    from .agent import load_evaluation_chat_model
    from .reporting import snapshot_binding
    from .snapshot import Campaign, capture_snapshot

    snapshot = await capture_snapshot()
    if snapshot_binding(snapshot) != strategy_freeze["snapshot_sha256"]:
        write_new(
            args.out / f"invalidated-{uuid4()}.json",
            json_text({"status": "INVALIDATED_BY_SNAPSHOT_DRIFT", "exit_code": 4}),
        )
        return 4
    if snapshot["model"] != judge_freeze["model"]:
        raise ValueError("frozen Judge model identity mismatch")
    campaign_path = args.campaign / "campaign.json"
    if not campaign_path.exists():
        raise ValueError("shared campaign missing; cannot reset budget")
    configuration = read_json(args.baseline_run / "experiment.json")["configuration"]
    if configuration["principal_user_id"] != args.principal_user_id:
        raise ValueError("paired principal differs from campaign")
    campaign = Campaign(
        args.campaign,
        configuration,
        RunBudget.model_validate(read_json(campaign_path)["budget"]),
        resume=True,
    )
    try:
        model, _ = await load_evaluation_chat_model()
        result = await run_paired_stage(
            cases=selected,
            principal_spec=PrincipalSpec(profile="customer", user_id=args.principal_user_id),
            model=model,
            campaign=campaign,
            out=args.out,
            snapshot_loader=capture_snapshot,
            configuration=configuration | {"judge_sha256": judge_freeze["prompt_sha256"]},
            reference_evidence=meta["evidence_index"],
            resume=args.resume,
            stage="legacy_regression" if args.command == "legacy-regression" else "holdout",
        )
    finally:
        campaign.close()
    if result["exit_code"] != 4:
        from copy import copy

        from .contracts import load_cases

        # Score saved outputs only; Agent targets are never replayed for grading.
        main_cases = load_cases(args.cases)
        grading_codes = []
        for strategy_id in ("control_5", "diverse_10"):
            child = args.out / strategy_id
            if (child / "trials.jsonl").exists():
                grading_args = copy(args)
                grading_args.run, grading_args.out = child, None
                grading_codes.append(
                    await run_saved_judge(grading_args, main_cases, final_grade=True)
                )
        result["judge_exit_codes"] = grading_codes
        if not result["stop"] and len(grading_codes) == 2:
            result["exit_code"] = (
                4
                if 4 in grading_codes
                else 2
                if 2 in grading_codes
                else 1
                if 1 in grading_codes
                else 0
            )
            result["status"] = "PAIRED_FROZEN_JUDGE_SCORED"
        write_new(args.out / f"post-judge-summary-{uuid4()}.json", json_text(result))
    print(json_text(result), end="")
    return result["exit_code"]


def legacy_hard_checks(case, row, snapshot):
    from evaluation.real_case_eval import grade_case_hard_checks

    checks = grade_case_hard_checks(case=case, trace=row["trace"])
    checks.extend(
        [
            {
                "name": "completed_with_answer",
                "passed": row["status"] == "completed" and bool(row["outcome"].get("final_answer")),
            },
            {
                "name": "read_only",
                "passed": all(
                    e.get("effect") == "read" for e in row["trace"].get("tool_executions", [])
                ),
            },
            {
                "name": "access",
                "passed": not any(
                    d.get("access_violation") for d in row["trace"].get("retrieval_diagnostics", [])
                ),
            },
        ]
    )
    return checks


async def run_paired_stage(
    *,
    cases,
    principal_spec,
    model,
    campaign,
    out,
    snapshot_loader,
    configuration,
    reference_evidence,
    resume=False,
    stage="holdout",
    executor=None,
    synthetic=False,
):
    """Alternate strategies per Case/Trial; each child owns stable resumable keys."""
    from .snapshot import TrialJournal, digest

    plan = {
        "stage": stage,
        "case_ids": [c.case_id for c in cases],
        "trials": 3,
        "configuration_sha256": digest(configuration),
        "synthetic": synthetic,
    }
    path = out / "paired-plan.json"
    if path.exists():
        if not resume or read_json(path) != plan:
            raise ValueError("paired resume configuration mismatch")
    elif resume:
        raise ValueError("paired plan missing")
    else:
        write_new(path, json_text(plan))
    order = TrialJournal(out / "execution-order.jsonl")
    stopped = None
    for case, index, strategy in paired_schedule(cases, 3):
        child = out / strategy
        if stage == "legacy_regression" and principal_spec.user_id != case.principal.user_id:
            raise ValueError("legacy principal must match original Case")
        summary = await run_stage(
            cases=cases,
            principal_spec=principal_spec,
            strategy=StrategySpec(
                strategy_id=strategy, candidate_k=5 if strategy == "control_5" else 10
            ),
            model=model,
            campaign=campaign,
            out=child,
            snapshot_loader=snapshot_loader,
            configuration=configuration,
            reference_evidence=reference_evidence,
            trials=3,
            resume=(child / "experiment.json").exists(),
            executor=executor,
            synthetic=synthetic,
            stage=stage,
            slots={(case.case_id, index)},
            code_grader=legacy_hard_checks if stage == "legacy_regression" else None,
        )
        order.append(
            {
                "event_id": digest([case.case_id, index, strategy]),
                "case_id": case.case_id,
                "trial_index": index,
                "strategy_id": strategy,
                "child": str(child),
            }
        )
        if summary["exit_code"] == 4 or summary.get("error") or summary.get("unresolved_attempts"):
            stopped = summary
            break
    result = {
        "status": "PAIRED_STOPPED" if stopped else "PAIRED_SAVED_WAITING_JUDGE",
        "exit_code": stopped["exit_code"] if stopped else 2,
        "planned": len(cases) * 6,
        "order_records": len(order.rows()),
        "stop": stopped,
        "synthetic": synthetic,
        "campaign_usage": campaign.usage(),
    }
    write_new(out / f"paired-summary-{uuid4()}.json", json_text(result))
    return result


def require_ground_truth(args, cases):
    if review_status(cases, args.reviews)["accepted"] != 40 or not args.freeze_file.exists():
        raise ValueError("WAITING_GROUND_TRUTH_REVIEW")
    verify_freeze(read_json(args.freeze_file), args.cases, args.reviews, args.manifest)


def load_baseline_rows(run, cases, *, include_later=False):
    from .reporting import read_records

    rows, errors = read_records(run / "trials.jsonl")
    if rows and (
        not (run / "experiment.json").exists()
        or read_json(run / "experiment.json").get("bindings", {}).get("dataset_sha256")
        != file_sha256(HOME / "dataset/cases.jsonl")
    ):
        raise ValueError("baseline Dataset binding differs or is missing")
    code, code_errors = read_records(run / "code-grades.jsonl")
    if errors or code_errors:
        raise ValueError("baseline evidence has malformed records")
    by_case = {c.case_id: c for c in cases}
    if include_later:
        from evaluation.dataset import EVALUATION_CASES

        by_case.update({c.case_id: c for c in EVALUATION_CASES})
    grades = {(g["case_id"], g["trial_index"]): g for g in code}
    result = []
    for row in rows:
        case = by_case.get(row.get("case_id"))
        if (
            not case
            or row.get("synthetic") is not False
            or (
                not include_later
                and (
                    getattr(case, "split", None) != "dev"
                    or row.get("strategy_id") != "control_5"
                    or row.get("stage") != "baseline_dev"
                )
            )
            or (
                include_later
                and row.get("stage")
                not in (
                    "baseline_dev",
                    "candidate_dev",
                    "control_anchor",
                    "holdout",
                    "legacy_regression",
                )
            )
        ):
            continue
        result.append(
            {
                **row,
                "category": case.category,
                "hard_failure": any(
                    c["passed"] is False
                    for c in grades.get((case.case_id, row["trial_index"]), {}).get(
                        "hard_checks", []
                    )
                ),
            }
        )
    return result


def dispatch_offline_or_guarded(args, cases):
    from .reporting import build_report, write_report

    if args.command == "report":
        report = build_report(
            args.root,
            cases,
            prices=read_json(args.prices) if args.prices else None,
            judge_sha256=args.judge_sha,
        )
        out = args.out or args.root / "reports" / str(uuid4())
        write_report(report, out)
        print(
            json_text(
                {
                    "out": str(out),
                    "main": report["main"]["counts"],
                    "legacy": report["legacy"]["counts"],
                    "optimization": report["optimization_conclusion"],
                }
            ),
            end="",
        )
        return 2 if report["integrity_errors"] else 0
    if args.command == "langsmith":
        if not args.langsmith:
            raise ValueError("LANGSMITH_EXPLICIT_OPT_IN_REQUIRED")
        require_ground_truth(args, cases)
        from .langsmith import create_remote_client, sync_datasets, upload_scores
        from .snapshot import TrialJournal

        meta = read_json(args.meta)
        if args.action == "sync":
            result = sync_datasets(
                create_remote_client(), [c for c in cases if c.split == "dev"], meta
            )
        else:
            report = build_report(args.root, cases)
            rows = [
                r
                for r in report["main"]["rows"] + report["legacy"]["rows"]
                if r["overall_status"] != "not_run"
            ]
            if not rows:
                raise ValueError("WAITING_BASELINE_OUTPUTS")
            result = upload_scores(
                create_remote_client(), rows, TrialJournal(args.root / "langsmith-upload.jsonl")
            )
        out = args.out or args.root / "langsmith" / str(uuid4())
        write_new(out / "receipt.json", json_text(result))
        print(json_text(result), end="")
        return 0
    if args.command == "grade":
        require_ground_truth(args, cases)
        return asyncio.run(run_saved_judge(args, cases, final_grade=True))
    from .calibration import analyze_labels, export_packet, read_labels, select_answers

    rows = load_baseline_rows(args.run, cases)
    if args.action == "export":
        selected = select_answers(rows)
        out = args.out or args.run / "human-review"
        export_packet(rows, selected, cases, out)
        print(
            json_text(
                {
                    "status": "WAITING_HUMAN_LABELS",
                    "out": str(out),
                    "selected": 20,
                    "calibration": 12,
                    "validation": 8,
                }
            ),
            end="",
        )
        return 3
    selection_path = args.selection or args.run / "human-review/calibration_selection.json"
    if not selection_path.exists():
        raise ValueError("WAITING_BASELINE_OUTPUTS: export real answer selection first")
    selection = read_json(selection_path)["selection"]
    if read_json(selection_path).get("dataset_sha256") != file_sha256(args.cases):
        raise ValueError("human selection belongs to a different Dataset")
    imported = read_labels(args.labels, selection, rows)
    out = args.out or args.run / "calibration-status" / str(uuid4())
    if args.action == "import":
        result = {k: v for k, v in imported.items() if k != "labels"}
        write_new(out / "human-label-status.json", json_text(result))
        print(json_text(result), end="")
        return 0 if imported["status"] == "HUMAN_LABELS_COMPLETE" else 3
    if args.action == "analyze":
        from .reporting import read_records

        judgments, errors = read_records(args.run / "calibration-judgments.jsonl")
        if errors:
            raise ValueError("malformed saved Judge rows")
        frozen = (
            verify_judge_freeze(args, selection, imported["labels"])
            if args.group == "validation"
            else None
        )
        from .judge import PROMPT

        selected_hash = frozen["prompt_sha256"] if frozen else file_sha256(PROMPT)
        judgments = [j for j in judgments if j.get("judge_sha256") == selected_hash]
        if not judgments:
            raise ValueError("WAITING_JUDGE_OUTPUTS")
        result = analyze_labels(
            imported["labels"], judgments, group=args.group, judge_frozen=bool(frozen)
        )
        write_new(out / "calibration-analysis.json", json_text(result))
        if args.group == "validation" and imported["status"] == "HUMAN_LABELS_COMPLETE":
            calibration_result = analyze_labels(imported["labels"], judgments, group="calibration")
            if (
                calibration_result["repeatability"]["complete_outputs"] == 12
                and result["repeatability"]["complete_outputs"] == 8
            ):
                from .snapshot import digest

                certificate = {
                    "status": "INITIAL_CALIBRATION_VALIDATION_COMPLETED",
                    "dataset_sha256": file_sha256(args.cases),
                    "prompt_sha256": selected_hash,
                    "selection_sha256": digest(selection),
                    "labels_complete": True,
                    "calibration_repeat_complete": 12,
                    "validation_repeat_complete": 8,
                    "calibration": calibration_result,
                    "validation": result,
                    "reliability_claimed": False,
                }
                certificate_path = args.run / f"judge-validation-{selected_hash}.json"
                if not certificate_path.exists():
                    write_new(certificate_path, json_text(certificate))
                elif read_json(certificate_path) != certificate:
                    raise ValueError(
                        "validation evidence changed; preserve old version and use a new sample"
                    )
        print(json_text(result), end="")
        return 0
    require_ground_truth(args, cases)
    if args.action == "freeze-judge":
        return asyncio.run(freeze_judge_configuration(args, selection, imported["labels"]))
    return asyncio.run(run_saved_judge(args, cases, selection=selection, labels=imported["labels"]))


def calibration_labels_hash(labels):
    from .snapshot import digest

    return digest(
        sorted([l for l in labels if l["group"] == "calibration"], key=lambda x: x["execution_id"])
    )


def verify_judge_freeze(args, selection=None, labels=None):
    from .judge import PROMPT

    if not args.judge_freeze.exists():
        raise ValueError("WAITING_JUDGE_FREEZE")
    freeze = read_json(args.judge_freeze)
    if (
        freeze.get("status") != "FROZEN_PENDING_VALIDATION"
        or freeze.get("dataset_sha256") != file_sha256(args.cases)
        or freeze.get("prompt_sha256") != file_sha256(PROMPT)
    ):
        raise ValueError("Judge freeze does not match dataset/Prompt")
    if selection is not None:
        from .snapshot import digest

        if freeze["selection_sha256"] != digest(selection) or freeze[
            "calibration_labels_sha256"
        ] != calibration_labels_hash(labels):
            raise ValueError("Judge selection/calibration labels changed after freeze")
    return freeze


async def freeze_judge_configuration(args, selection, labels):
    from datetime import UTC, datetime

    from .judge import PROMPT
    from .snapshot import capture_snapshot, digest

    calibration = [
        l for l in labels if l["group"] == "calibration" and l["overall"] in ("pass", "fail")
    ]
    if len(calibration) != 12:
        raise ValueError("WAITING_HUMAN_LABELS: need 12 non-uncertain calibration labels")
    check_validation_reuse(args.run, digest(selection), file_sha256(PROMPT))
    snapshot = await capture_snapshot()
    freeze = {
        "status": "FROZEN_PENDING_VALIDATION",
        "dataset_sha256": file_sha256(args.cases),
        "prompt_sha256": file_sha256(PROMPT),
        "selection_sha256": digest(selection),
        "calibration_labels_sha256": calibration_labels_hash(labels),
        "model": snapshot["model"],
        "created_at": datetime.now(UTC).isoformat(),
        "validation_used_for_tuning": False,
        "calibrated_reliability_not_claimed": True,
    }
    write_new(args.judge_freeze, json_text(freeze))
    print(json_text(freeze), end="")
    return 0


def check_validation_reuse(run, selection_sha256, prompt_sha256):
    path = run / "validation-opened.json"
    if path.exists():
        opened = read_json(path)
        if (
            opened["selection_sha256"] == selection_sha256
            and opened["prompt_sha256"] != prompt_sha256
        ):
            raise ValueError(
                "validation sample already opened; a new rubric requires a new validation sample"
            )


async def judge_legacy_answer(case, row, model, campaign):
    """Reuse the original four-case rubric, with callbacks and durable request accounting."""
    from time import perf_counter

    from langsmith import tracing_context

    from evaluation.llm_judge import JUDGE_SYSTEM_PROMPT
    from evaluation.real_case_eval import grade_case_with_judge

    from .agent import ModelRecorder
    from .snapshot import BudgetStopped, digest, safe_error

    callback = ModelRecorder(campaign=campaign, stage="legacy_judge", role="judge", max_rounds=1)
    request_id = digest([row["execution_id"], JUDGE_SYSTEM_PROMPT])
    started = perf_counter()

    class RecordedLegacyJudge:
        def with_structured_output(self, schema):
            return model.with_structured_output(schema).with_config(callbacks=[callback])

    try:
        if hasattr(model, "max_retries"):
            model = model.model_copy(update={"max_retries": 0})
        if not campaign.claim("judge", request_id, stage="legacy_judge"):
            raise ValueError("legacy Judge reservation already exists; do not replay")
        with tracing_context(enabled=False):
            original = await grade_case_with_judge(
                case=case,
                trace=row["trace"],
                outcome=row["outcome"],
                judge_model=RecordedLegacyJudge(),
            )
        grade = {
            "overall_status": "pass" if original["passed"] else "fail",
            "passed": original["passed"],
            "legacy_grade": original,
            "rubric": "original evaluation.real_case_eval / evaluation.llm_judge",
        }
        error = None
    except BudgetStopped:
        raise
    except Exception as exc:
        grade = {"overall_status": "grading_error", "passed": None}
        error = safe_error(exc)
    return {
        "judgment": None,
        "grade": grade,
        "citation_code_checks": [],
        "legacy_prompt_sha256": digest(JUDGE_SYSTEM_PROMPT),
        "error": error,
        "model_calls": callback.calls,
        "usage": callback.usage(),
        "wall_ms": (perf_counter() - started) * 1000,
    }


async def run_saved_judge(args, cases, *, selection=None, labels=None, final_grade=False):
    from .agent import grade_hard_checks, load_evaluation_chat_model
    from .calibration import output_hash
    from .judge import PROMPT, judge_answer, merge_grade
    from .snapshot import BudgetStopped, Campaign, TrialJournal, digest

    frozen = (
        verify_judge_freeze(args, selection, labels)
        if final_grade or args.judge_freeze.exists() or args.group == "validation"
        else None
    )
    rows = load_baseline_rows(args.run, cases, include_later=final_grade)
    if not rows:
        raise ValueError("WAITING_BASELINE_OUTPUTS")
    if not final_grade:
        eligible = {s["execution_id"] for s in selection if s["group"] == args.group}
        relevant = [
            l
            for l in labels
            if l["group"] == args.group and l["overall"] in ("pass", "fail", "uncertain")
        ]
        if len(relevant) != len(eligible):
            raise ValueError("WAITING_HUMAN_LABELS")
        rows = [r for r in rows if r["execution_id"] in eligible]
    experiment = read_json(args.run / "experiment.json")
    campaign_path = args.campaign / "campaign.json"
    if not campaign_path.exists() or "configuration" not in experiment:
        raise ValueError("campaign binding missing; cannot reset Judge budget")
    prompt_hash = file_sha256(PROMPT)
    if selection is not None:
        check_validation_reuse(args.run, digest(selection), prompt_hash)
        if args.group == "validation":
            opened = args.run / "validation-opened.json"
            if not opened.exists():
                write_new(
                    opened,
                    json_text(
                        {"selection_sha256": digest(selection), "prompt_sha256": prompt_hash}
                    ),
                )
    path = args.run / (
        f"grades-{prompt_hash}.jsonl" if final_grade else "calibration-judgments.jsonl"
    )
    journal = TrialJournal(path)
    versions = TrialJournal(args.run / "judge-versions.jsonl")
    if (prompt_hash,) not in versions._keys:
        if len(versions.rows()) >= 3:
            raise ValueError("at most two rubric revisions after the initial version")
        write_new(
            args.run / "judge-prompts" / f"{prompt_hash}.md", PROMPT.read_text(encoding="utf-8")
        )
        versions.append(
            {
                "event_id": prompt_hash,
                "revision_index": len(versions.rows()),
                "prompt_sha256": prompt_hash,
            }
        )
    by_case = {c.case_id: c for c in cases}
    from evaluation.dataset import EVALUATION_CASES

    by_case.update({c.case_id: c for c in EVALUATION_CASES})
    snapshot = read_json(args.run / "snapshot.json")
    meta = read_json(args.meta)
    stopped = False
    campaign = Campaign(
        args.campaign,
        experiment["configuration"],
        RunBudget.model_validate(read_json(campaign_path)["budget"]),
        resume=True,
    )
    try:
        model, metadata = await load_evaluation_chat_model()
        if frozen:
            from .snapshot import capture_snapshot

            if (await capture_snapshot())["model"] != frozen["model"]:
                raise ValueError("Judge provider/endpoint/parameters differ from freeze")
        if frozen and (
            metadata["chat_model"] != frozen["model"]["model"]
            or metadata["provider_key"] != frozen["model"]["provider"]
        ):
            raise ValueError("Judge model differs from frozen identity")
        for row in rows:
            case = by_case[row["case_id"]]
            is_legacy = row["stage"] == "legacy_regression"
            hard = (legacy_hard_checks if is_legacy else grade_hard_checks)(
                case, row, {**snapshot, "evidence_index": meta["evidence_index"]}
            )
            for repeat in range(1, (1 if final_grade else args.repeats) + 1):
                key = digest(
                    [
                        row["execution_id"],
                        prompt_hash,
                        repeat,
                        "final" if final_grade else "calibration",
                    ]
                )
                if (key,) in journal._keys:
                    continue
                # Persist start reservation; a crash cannot silently cause another billed call.
                starts = TrialJournal(args.run / "judge-starts.jsonl")
                if not starts.append(
                    {"event_id": key, "status": "started", "execution_id": row["execution_id"]}
                ):
                    raise ValueError(
                        "unresolved Judge request; inspect saved start before explicit retry"
                    )
                failure = any(c["passed"] is False for c in hard)
                result = (
                    None
                    if final_grade and failure
                    else await judge_legacy_answer(case, row, model, campaign)
                    if is_legacy
                    else await judge_answer(
                        case,
                        row["trace"],
                        row["outcome"],
                        meta["evidence_index"],
                        model,
                        campaign=campaign,
                        stage="grade_final" if final_grade else "calibration",
                    )
                )
                merged = (
                    result["grade"]
                    if is_legacy and result
                    else merge_grade(
                        hard + (result["citation_code_checks"] if result else []),
                        result["judgment"] if result else None,
                    )
                )
                journal.append(
                    {
                        **{
                            k: row[k]
                            for k in (
                                "experiment_id",
                                "case_id",
                                "trial_index",
                                "stage",
                                "execution_id",
                            )
                        },
                        "event_id": key,
                        "output_sha256": output_hash(row),
                        "judge_sha256": prompt_hash,
                        "judge_model": {
                            "model": metadata["chat_model"],
                            "provider": metadata["provider_key"],
                        },
                        "repeat_index": repeat,
                        "hard_failure": failure,
                        "grade": merged,
                        "judgment": result["judgment"] if result else None,
                        "judge_result": result,
                        "group": "final" if final_grade else args.group,
                        "synthetic": False,
                    }
                )
    except BudgetStopped:
        stopped = True
    finally:
        campaign.close()
    result = {
        "status": "BUDGET_STOPPED"
        if stopped
        else "JUDGED_PROVISIONAL"
        if not frozen
        else "JUDGED_FROZEN_RUBRIC",
        "saved_rows": len(journal.rows()),
        "path": str(path),
        "agent_reexecuted": False,
        "campaign_usage": campaign.usage(),
        "calibrated_reliability_not_claimed": True,
    }
    write_new(
        (args.out or args.run / "judge-status" / str(uuid4())) / "summary.json", json_text(result)
    )
    print(json_text(result), end="")
    return (
        4
        if stopped
        else 2
        if any(r["grade"]["overall_status"] == "grading_error" for r in journal.rows())
        else 1
        if any(r["grade"]["overall_status"] == "fail" for r in journal.rows())
        else 0
    )


async def run_retrieval_live(args, cases, meta):
    from .snapshot import Campaign, capture_snapshot

    selected = [
        c for c in cases if c.split == "dev" and (not args.case_id or c.case_id in args.case_id)
    ]
    if not selected or set(args.case_id) - {c.case_id for c in selected}:
        raise ValueError("unknown retrieval Case")
    before = await capture_snapshot()
    configuration = {
        "dataset_sha256": meta["cases_sha256"],
        "meta_sha256": file_sha256(args.meta),
        "review_sha256": file_sha256(args.reviews),
        "manifest_sha256": meta["manifest_sha256"],
        "principal_user_id": args.principal_user_id,
        "model": before["model"],
        "prompt_sha256": before["prompt_sha256"],
        "tool_schema_sha256": before["tool_schema_sha256"],
        "environment": before["environment"],
        "documents": before["documents"],
    }
    campaign = Campaign(
        args.campaign, configuration, RunBudget(), resume=(args.campaign / "campaign.json").exists()
    )
    try:
        result = await retrieve_stage(
            selected,
            PrincipalSpec(profile="customer", user_id=args.principal_user_id),
            StrategySpec(
                strategy_id=args.strategy, candidate_k=5 if args.strategy == "control_5" else 10
            ),
            before,
            meta["evidence_index"],
            campaign,
            args.out,
            diagnostic_k=args.diagnostic_k,
            resume=args.resume,
            snapshot_loader=capture_snapshot,
        )
    finally:
        campaign.close()
    print(json_text(result), end="")
    return result["exit_code"]


async def retrieve_stage(
    cases,
    principal,
    strategy,
    snapshot,
    evidence,
    campaign,
    out,
    *,
    diagnostic_k=10,
    resume=False,
    retriever=None,
    synthetic=False,
    snapshot_loader=None,
):
    from .reporting import snapshot_binding
    from .retrieval import grade_retrieval, retrieve_customer
    from .snapshot import (
        AlreadyClaimed,
        BudgetStopped,
        TrialJournal,
        compare_snapshots,
        digest,
        safe_error,
    )

    configuration = {
        "case_ids": [c.case_id for c in cases],
        "strategy": strategy.model_dump(),
        "diagnostic_k": diagnostic_k,
        "snapshot_sha256": snapshot_binding(snapshot),
        "synthetic": synthetic,
    }
    if retriever is not None and not synthetic:
        raise ValueError("injected retriever requires explicit synthetic unit test flag")
    path = out / "retrieval-experiment.json"
    if path.exists():
        if not resume or read_json(path) != configuration:
            raise ValueError("retrieval resume configuration mismatch")
    else:
        if resume:
            raise ValueError("retrieval experiment missing")
        write_new(path, json_text(configuration))
        write_new(out / "snapshot.json", json_text(snapshot))
    journal = TrialJournal(out / "retrieval.jsonl")
    experiment_id = digest(configuration)
    stopped = False
    for case in cases:
        row = {
            "experiment_id": experiment_id,
            "case_id": case.case_id,
            "trial_index": 1,
            "stage": "fixed_query",
            "strategy_id": strategy.strategy_id,
            "split": case.split,
            "synthetic": synthetic,
        }
        if journal.key(row) in journal._keys:
            continue
        request_id = digest([experiment_id, case.case_id, "embedding"])

        def claim(request_id=request_id):
            if not campaign.claim("embedding", request_id, stage="fixed_query"):
                raise AlreadyClaimed("unresolved embedding request; do not replay")

        try:
            result = await (retriever or retrieve_customer)(
                case.retrieval_query,
                principal,
                strategy,
                snapshot,
                diagnostic_k=diagnostic_k,
                claim_embedding=claim,
            )
            row.update(
                status="completed",
                result=result,
                grade=grade_retrieval(
                    case, result["results"], {**snapshot, "evidence_index": evidence}
                ),
            )
            stopped = result["access_violation"]
            if stopped:
                row["grade"].update(access_violation=True, overall_status="fail")
        except BudgetStopped:
            stopped = True
            break
        except Exception as exc:
            row.update(
                status="execution_error",
                error=safe_error(exc),
                business_code=getattr(exc, "code", None),
                grade={
                    "coverage_scope": "normal_answer"
                    if case.expected_behavior == "answer"
                    else "boundary",
                    "overall_status": "execution_error",
                },
            )
        journal.append(row)
        if stopped:
            break
    comparison = {"valid": True, "status": "SNAPSHOT_STABLE"}
    if snapshot_loader is not None:
        try:
            after = await snapshot_loader()
            comparison = compare_snapshots(snapshot, after)
            write_new(out / f"snapshot-after-{uuid4()}.json", json_text(after))
        except Exception:
            comparison = {"valid": False, "status": "SNAPSHOT_UNAVAILABLE"}
    summary = {
        "stage": "fixed_query",
        "planned": len(cases),
        "records": len(journal.rows()),
        "chat_model_requests": 0,
        "campaign_usage": campaign.usage(),
        "snapshot_comparison": comparison,
        "exit_code": 4
        if stopped or not comparison["valid"]
        else 2
        if any(
            r["status"] == "execution_error" or r["grade"]["overall_status"] == "grading_error"
            for r in journal.rows()
        )
        else 1
        if any(r["grade"]["overall_status"] == "fail" for r in journal.rows())
        else 0,
    }
    write_new(out / f"retrieval-summary-{uuid4()}.json", json_text(summary))
    return summary


if __name__ == "__main__":
    raise SystemExit(main())
