"""Offline descriptive reports. Files are facts; missing results never become passes."""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from .contracts import HOME, file_sha256, json_text, read_json, review_status, write_new
from .snapshot import digest

STATUSES = ("pass", "fail", "execution_error", "grading_error", "not_run")
FORMAL_STAGES = {"baseline_dev", "candidate_dev", "holdout", "legacy_regression"}


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def aggregate_statuses(statuses):
    if any(s not in STATUSES for s in statuses):
        raise ValueError("unknown overall status")
    counts = Counter(statuses)
    planned = len(statuses)
    attempted = planned - counts["not_run"]
    executed = attempted - counts["execution_error"]
    graded = counts["pass"] + counts["fail"]
    return {
        "planned": planned,
        "attempted": attempted,
        "executed": executed,
        "graded": graded,
        **{s: counts[s] for s in STATUSES},
        "business_pass_rate": ratio(counts["pass"], graded),
        "conservative_completion": ratio(counts["pass"], planned),
        "execution_error_rate": ratio(counts["execution_error"], attempted),
        "grading_coverage": ratio(graded, executed),
    }


def case_stability(statuses):
    vector = [True if s == "pass" else False if s == "fail" else None for s in statuses]
    complete = len(vector) == 3 and all(x is not None for x in vector)
    return {
        "pass_vector": vector,
        "pass_count": sum(x is True for x in vector),
        "graded_count": sum(x is not None for x in vector),
        "trial_count": sum(s != "not_run" for s in statuses),
        "complete": complete,
        "all_3_pass": all(vector) if complete else None,
        "any_3_pass": any(vector) if complete else None,
        "note": "any_3_pass is descriptive, not one-request success rate or unbiased pass@k",
    }


def retrieval_metrics(rows):
    result = {}
    for scope in ("normal_answer", "boundary"):
        group = [r for r in rows if r.get("coverage_scope") == scope]
        metrics = {}
        for metric in (
            "hit_at_5",
            "evidence_group_recall_at_5",
            "all_evidence_at_5",
            "reciprocal_rank",
        ):
            values = [r[metric] for r in group if r.get(metric) is not None]
            metrics[metric] = {
                "mean": sum(values) / len(values) if values else None,
                "n": len(values),
                "executed": len(group),
                "applicable_executed": sum(
                    r.get("coverage_applicable", r.get("coverage_scope") == "normal_answer")
                    for r in group
                ),
                "execution_errors": sum(
                    r.get("overall_status") == "execution_error" for r in group
                ),
                "grading_errors": sum(r.get("overall_status") == "grading_error" for r in group),
            }
        result[scope] = metrics
    return result


def latency_stats(values, *, expected):
    known = sorted(x for x in values if type(x) in (int, float) and math.isfinite(x) and x >= 0)

    def percentile(q):
        if not known:
            return None
        position = (len(known) - 1) * q
        lower = int(position)
        return known[lower] + (known[min(lower + 1, len(known) - 1)] - known[lower]) * (
            position - lower
        )

    return {
        "n": len(known),
        "expected": expected,
        "coverage": ratio(len(known), expected),
        "p50": percentile(0.5),
        "p95": percentile(0.95),
        "method": "linear interpolation; descriptive small-sample percentiles",
    }


def cost_report(requests, prices):
    if prices is not None and not all(
        prices.get(k) for k in ("currency", "effective_date", "source", "models")
    ):
        raise ValueError("price table requires currency/effective_date/source/models")
    result = {}
    for role in ("agent", "judge", "embedding"):
        rows = [r for r in requests if r.get("role") == role]
        known_costs, tokens = [], []
        for row in rows:
            entry = (prices or {}).get("models", {}).get(row.get("model"))
            input_tokens, output_tokens = row.get("input_tokens"), row.get("output_tokens")
            cached = row.get("cached_input_tokens")
            if type(input_tokens) is int and type(output_tokens) is int:
                tokens.append((input_tokens, output_tokens))
            if not entry or type(input_tokens) is not int or type(output_tokens) is not int:
                continue
            if cached is None or type(cached) is not int or not 0 <= cached <= input_tokens:
                continue
            if cached and "cached_input_per_million" not in entry:
                continue
            known_costs.append(
                (
                    (input_tokens - cached) * entry["input_per_million"]
                    + cached * entry.get("cached_input_per_million", 0)
                    + output_tokens * entry["output_per_million"]
                )
                / 1_000_000
            )
        complete = bool(rows) and len(known_costs) == len(rows)
        result[role] = {
            "requests_observed": len(rows),
            "usage_observed_requests": len(tokens),
            "usage_coverage": ratio(len(tokens), len(rows)),
            "cost_coverage": ratio(len(known_costs), len(rows)),
            "input_tokens_known": sum(t[0] for t in tokens) if tokens else None,
            "output_tokens_known": sum(t[1] for t in tokens) if tokens else None,
            "known_subtotal": sum(known_costs) if known_costs else None,
            "cost": sum(known_costs) if complete else None,
            "status": "known" if complete else "partial" if known_costs else "unknown",
            "currency": (prices or {}).get("currency"),
        }
    result["price_source"] = (
        {k: prices.get(k) for k in ("source", "effective_date", "currency")} if prices else None
    )
    return result


def performance_groups(trials, requests, judge_events, prices):
    """Separate formal/extra scopes, strategy, split, scenario and execution stage."""
    fields = ("scope", "strategy_id", "split", "category", "stage")

    def key(row):
        return tuple(row.get(name, "unknown") for name in fields)

    buckets = defaultdict(lambda: {"trials": [], "requests": [], "judges": []})
    for values, label in ((trials, "trials"), (requests, "requests"), (judge_events, "judges")):
        for row in values:
            buckets[key(row)][label].append(row)
    result = []
    for group, data in sorted(buckets.items()):
        intervals = {
            "wall": [],
            "model": [],
            "tool": [],
            "retrieval": [],
            "selection": [],
            "judge_wall": [],
            "judge_model": [],
        }
        for row in data["trials"]:
            intervals["wall"].append(row.get("timing", {}).get("wall_ms"))
            for field, name in (("model_calls", "model"), ("tool_executions", "tool")):
                for call in row.get("trace", {}).get(field, []):
                    intervals[name].append(
                        (call["ended"] - call["started"]) * 1000
                        if call.get("ended") is not None
                        else None
                    )
            for diagnostic in row.get("trace", {}).get("retrieval_diagnostics", []):
                intervals["retrieval"].append(
                    diagnostic.get("timing", {}).get("customer_retrieval_ms")
                )
                intervals["selection"].append(diagnostic.get("timing", {}).get("selection_ms"))
        for row in data["judges"]:
            intervals["judge_wall"].append(row.get("wall_ms"))
            for call in row.get("model_calls", []):
                intervals["judge_model"].append(
                    (call["ended"] - call["started"]) * 1000
                    if call.get("ended") is not None
                    else None
                )
        result.append(
            {
                **dict(zip(fields, group, strict=True)),
                "timing": {
                    name: latency_stats(values, expected=len(values))
                    for name, values in intervals.items()
                },
                "cost": cost_report(data["requests"], prices),
                "note": "nested intervals are not added; no-call and unknown remain distinguishable",
            }
        )
    return result


def compare_paired(baseline, candidate, baseline_bindings, candidate_bindings):
    required = ("dataset_sha256", "judge_sha256", "snapshot_sha256")
    if any(
        not baseline_bindings.get(k) or baseline_bindings[k] != candidate_bindings.get(k)
        for k in required
    ):
        return {
            "status": "not_comparable",
            "reason": "dataset/Judge/snapshot missing or different",
            "improved": [],
            "regressed": [],
            "unchanged": [],
            "not_comparable": [],
        }

    def keyed(rows):
        result = {}
        for row in rows:
            key = row["case_id"], row["trial_index"]
            if key in result:
                raise ValueError("duplicate paired trial")
            result[key] = row
        return result

    left, right = keyed(baseline), keyed(candidate)
    result = {
        "status": "descriptive_comparison",
        "improved": [],
        "regressed": [],
        "unchanged": [],
        "not_comparable": [],
    }
    for key in sorted(left.keys() | right.keys()):
        a, b = left.get(key), right.get(key)
        item = {"case_id": key[0], "trial_index": key[1], "baseline": a, "candidate": b}
        if (
            not a
            or not b
            or a["overall_status"] not in ("pass", "fail")
            or b["overall_status"] not in ("pass", "fail")
        ):
            group = "not_comparable"
        elif a["overall_status"] == b["overall_status"]:
            group = "unchanged"
        else:
            group = "improved" if b["overall_status"] == "pass" else "regressed"
        result[group].append(item)
    return result


def read_records(path: Path):
    """Read-only inspection; never rewrite or delete corrupt historical rows."""
    records, errors = [], []
    if path.exists():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise TypeError("row not object")
                records.append(row)
            except (ValueError, TypeError):
                errors.append({"path": str(path), "line": number, "error": "invalid_jsonl_record"})
    return records, errors


def snapshot_binding(snapshot):
    return digest(
        {
            k: snapshot.get(k)
            for k in (
                "documents",
                "model",
                "environment",
                "manifest_sha256",
                "prompt_sha256",
                "tool_schema_sha256",
            )
        }
    )


def judge_progress(root, dataset_sha256, judge_sha256=None):
    valid = []
    for path in sorted(root.rglob("judge-validation-*.json")):
        marker = read_json(path)
        if (
            marker.get("status") == "INITIAL_CALIBRATION_VALIDATION_COMPLETED"
            and marker.get("dataset_sha256") == dataset_sha256
            and marker.get("calibration_repeat_complete") == 12
            and marker.get("validation_repeat_complete") == 8
            and marker.get("labels_complete") is True
            and (not judge_sha256 or marker.get("prompt_sha256") == judge_sha256)
        ):
            valid.append(marker)
    if len(valid) == 1:
        return {
            "sha256": valid[0]["prompt_sha256"],
            "calibrated": True,
            "status": "INITIAL_CALIBRATION_VALIDATION_COMPLETED",
            "reliability_claimed": False,
        }
    return {
        "sha256": judge_sha256,
        "calibrated": False,
        "status": "WAITING_HUMAN_LABELS_AND_VALIDATION" if not valid else "AMBIGUOUS_JUDGE_VERSION",
        "reliability_claimed": False,
    }


def build_report(root: Path, cases, *, prices=None, judge_sha256=None):
    from evaluation.dataset import EVALUATION_CASES

    formal, extra, retrieval, autonomous_retrieval, requests, integrity = {}, [], [], [], [], []
    bindings, raw_trials, judge_walls, judge_intervals = defaultdict(list), [], [], []
    resource_trials, judge_events = [], []
    case_map = {c.case_id: c for c in cases}
    legacy_ids = {c.case_id for c in EVALUATION_CASES}
    legacy_map = {c.case_id: c for c in EVALUATION_CASES}

    def context(row):
        case = case_map.get(row.get("case_id")) or legacy_map.get(row.get("case_id"))
        stage = row.get("stage", "unknown")
        scope = (
            ("legacy" if row.get("case_id") in legacy_ids else "main")
            if stage in FORMAL_STAGES and not row.get("attempt_id")
            else "extra"
        )
        return {
            "scope": scope,
            "stage": stage,
            "strategy_id": row.get("strategy_id", "unknown"),
            "split": getattr(case, "split", "legacy"),
            "category": getattr(case, "category", "legacy"),
        }

    for experiment_path in sorted(root.rglob("experiment.json")):
        directory = experiment_path.parent
        experiment = read_json(experiment_path)
        if "case_ids" not in experiment or experiment.get("synthetic") is True:
            continue
        rows, errors = read_records(directory / "trials.jsonl")
        integrity.extend(errors)
        starts, errors = read_records(directory / "starts.jsonl")
        integrity.extend(errors)
        code_grades, errors = read_records(directory / "code-grades.jsonl")
        integrity.extend(errors)
        final_paths = sorted(directory.glob(f"grades-{judge_sha256 or '*'}.jsonl"))
        if len(final_paths) > 1:
            integrity.append(
                {
                    "path": str(directory),
                    "error": "multiple_judge_versions_require_explicit_selection",
                }
            )
            final_paths = []
        final_grades = []
        for path in final_paths:
            values, errors = read_records(path)
            final_grades.extend(values)
            integrity.extend(errors)

        def grade_key(row):
            return (
                row.get("experiment_id"),
                row.get("case_id"),
                row.get("trial_index"),
                row.get("stage"),
            )

        grades = {}
        for saved_grade in code_grades + final_grades:
            key = grade_key(saved_grade)
            grades[key] = {**grades.get(key, {}), **saved_grade.get("grade", saved_grade)}
        snap_path = directory / "snapshot.json"
        snap = read_json(snap_path) if snap_path.exists() else None
        by_execution = {r.get("execution_id"): r for r in rows}
        for judge_path in [
            directory / "calibration-judgments.jsonl",
            *sorted(directory.glob("grades-*.jsonl")),
        ]:
            judged_rows, errors = read_records(judge_path)
            integrity.extend(errors)
            for judged in judged_rows:
                if judged.get("synthetic") is not False or not judged.get("judge_result"):
                    continue
                result = judged["judge_result"]
                resource_context = context(by_execution.get(judged.get("execution_id"), judged))
                judge_events.append({**resource_context, **result})
                judge_walls.append(result.get("wall_ms"))
                for call in result.get("model_calls", []):
                    requests.append(
                        {
                            **call,
                            **resource_context,
                            "role": "judge",
                            "model": (call.get("response") or {}).get("model_name")
                            or judged.get("judge_model", {}).get("model"),
                        }
                    )
                    judge_intervals.append(
                        (call["ended"] - call["started"]) * 1000
                        if call.get("ended") is not None
                        else None
                    )
        for row in rows:
            if row.get("synthetic") is not False:
                continue
            case_id, strategy = row["case_id"], row["strategy_id"]
            resource_context = context(row)
            resource_trials.append({**row, **resource_context})
            model_name = (snap or {}).get("model", {}).get("model")
            for call in row["trace"].get("model_calls", []):
                requests.append(
                    {
                        **call,
                        **resource_context,
                        "model": (call.get("response") or {}).get("model_name") or model_name,
                        "stage": row["stage"],
                        **resource_context,
                    }
                )
            for diagnostic in row["trace"].get("retrieval_diagnostics", []):
                requests.append(
                    {
                        "role": "embedding",
                        "input_tokens": None,
                        "output_tokens": None,
                        "model": None,
                        "cached_input_tokens": None,
                        "stage": row["stage"],
                    }
                )
            if row["stage"] not in FORMAL_STAGES or row.get("attempt_id"):
                extra.append(
                    {
                        "case_id": case_id,
                        "stage": row["stage"],
                        "execution_id": row["execution_id"],
                        "path": str(directory),
                    }
                )
                continue
            if case_id not in case_map and case_id not in legacy_ids:
                integrity.append({"path": str(directory), "error": "unknown_formal_case"})
                continue
            key = case_id, strategy, row["trial_index"]
            if key in formal:
                integrity.append(
                    {"path": str(directory), "error": "duplicate_formal_slot", "case_id": case_id}
                )
                formal[key]["overall_status"] = "grading_error"
                continue
            grade = grades.get(grade_key(row), {})
            autonomous_retrieval.extend(
                item["grade"] for item in grade.get("autonomous_retrieval", [])
            )
            status = (
                "execution_error"
                if row["status"] != "completed"
                else grade.get("overall_status") or "grading_error"
            )
            normalized = {
                "case_id": case_id,
                "strategy_id": strategy,
                "trial_index": row["trial_index"],
                "overall_status": status,
                "execution_id": row["execution_id"],
                "evidence_path": str(directory / "trials.jsonl"),
                "grade": grade,
                "grading_pending": row["status"] == "completed" and not grade.get("overall_status"),
            }
            formal[key] = normalized
            raw_trials.append(row)
            bindings[strategy].append(
                {
                    "dataset_sha256": experiment.get("bindings", {}).get("dataset_sha256"),
                    "judge_sha256": judge_sha256
                    or (final_paths[0].stem.removeprefix("grades-") if final_paths else None),
                    "snapshot_sha256": snapshot_binding(snap) if snap else None,
                }
            )
        raw_keys = {(r["case_id"], r["trial_index"], r["stage"]) for r in rows}
        for started in starts:
            if (
                started["case_id"],
                started["trial_index"],
                started["stage"],
            ) not in raw_keys and started["stage"] in FORMAL_STAGES:
                strategy = experiment.get("strategy", {}).get("strategy_id")
                if strategy not in ("control_5", "diverse_10"):
                    integrity.append(
                        {"path": str(directory), "error": "unresolved_start_without_strategy"}
                    )
                    continue
                key = started["case_id"], strategy, started["trial_index"]
                if key in formal:
                    integrity.append(
                        {"path": str(directory), "error": "duplicate_unresolved_start"}
                    )
                else:
                    formal[key] = {
                        "case_id": key[0],
                        "strategy_id": key[1],
                        "trial_index": key[2],
                        "overall_status": "execution_error",
                        "unresolved_execution": True,
                        "evidence_path": str(directory / "starts.jsonl"),
                    }
    # Fixed query retrieval is a separate view, including its separate errors/coverage.
    for path in sorted(root.rglob("retrieval.jsonl")):
        rows, errors = read_records(path)
        integrity.extend(errors)
        retrieval.extend(r.get("grade", {}) for r in rows if r.get("synthetic") is False)
        requests.extend(
            {
                "role": "embedding",
                "model": None,
                "input_tokens": None,
                "output_tokens": None,
                "cached_input_tokens": None,
                **context(r),
                "scope": "extra",
                "stage": "fixed_query",
            }
            for r in rows
            if r.get("synthetic") is False
        )
    planned_main, planned_legacy = [], []
    for collection, ids in ((planned_main, list(case_map)), (planned_legacy, sorted(legacy_ids))):
        for case_id in ids:
            for strategy in ("control_5", "diverse_10"):
                for index in range(1, 4):
                    collection.append(
                        formal.get(
                            (case_id, strategy, index),
                            {
                                "case_id": case_id,
                                "strategy_id": strategy,
                                "trial_index": index,
                                "overall_status": "not_run",
                            },
                        )
                    )

    def summarize(rows):
        groups = {}
        for name in ("strategy_id", "split", "category", "risk"):
            buckets = defaultdict(list)
            for row in rows:
                case = case_map.get(row["case_id"])
                value = (
                    row["strategy_id"] if name == "strategy_id" else getattr(case, name, "legacy")
                )
                buckets[value].append(row["overall_status"])
            groups[name] = {k: aggregate_statuses(v) for k, v in buckets.items()}
        stability = {}
        for row in rows:
            key = row["case_id"] + ":" + row["strategy_id"]
            stability.setdefault(key, []).append(row["overall_status"])
        return {
            "counts": aggregate_statuses([r["overall_status"] for r in rows]),
            "groups": groups,
            "case_stability": {k: case_stability(v) for k, v in stability.items()},
            "rows": rows,
        }

    def single_binding(strategy):
        values = bindings[strategy]
        return values[0] if values and len({digest(x) for x in values}) == 1 else {}

    comparison = compare_paired(
        [r for r in planned_main if r["strategy_id"] == "control_5"],
        [r for r in planned_main if r["strategy_id"] == "diverse_10"],
        single_binding("control_5"),
        single_binding("diverse_10"),
    )
    wall = [r.get("timing", {}).get("wall_ms") for r in raw_trials]
    intervals = {"model": [], "tool": [], "retrieval": [], "selection": []}
    for row in raw_trials:
        for name, field in (("model", "model_calls"), ("tool", "tool_executions")):
            for interval in row["trace"].get(field, []):
                intervals[name].append(
                    (interval["ended"] - interval["started"]) * 1000
                    if interval.get("ended") is not None
                    else None
                )
        for diagnostic in row["trace"].get("retrieval_diagnostics", []):
            intervals["retrieval"].append(diagnostic.get("timing", {}).get("customer_retrieval_ms"))
            intervals["selection"].append(diagnostic.get("timing", {}).get("selection_ms"))
    dataset = {
        "cases_sha256": file_sha256(HOME / "dataset/cases.jsonl"),
        **review_status(cases, HOME / "reviews/ground_truth.jsonl"),
    }
    freeze_path = HOME / "dataset/freeze.json"
    if freeze_path.exists():
        from .contracts import MANIFEST, verify_freeze

        try:
            verify_freeze(
                read_json(freeze_path),
                HOME / "dataset/cases.jsonl",
                HOME / "reviews/ground_truth.jsonl",
                MANIFEST,
            )
            dataset["dataset_status"] = "FROZEN"
            dataset["freeze_sha256"] = file_sha256(freeze_path)
        except ValueError:
            integrity.append({"path": str(freeze_path), "error": "dataset_freeze_invalid"})
            dataset["dataset_status"] = "FREEZE_INVALID"
    return {
        "schema_version": 1,
        "status": "REPORT_INCOMPLETE" if integrity else "REPORT_GENERATED",
        "main": summarize(planned_main),
        "legacy": summarize(planned_legacy),
        "retrieval": retrieval_metrics(retrieval),
        "autonomous_retrieval": retrieval_metrics(autonomous_retrieval),
        "retrieval_applicability_per_strategy": {
            "normal_answer": sum(c.expected_behavior == "answer" for c in cases),
            "boundary_with_required_public_evidence": sum(
                c.expected_behavior != "answer" and bool(c.required_evidence_groups) for c in cases
            ),
        },
        "extra_trials": extra,
        "comparison": comparison,
        "optimization_conclusion": "not_evaluated"
        if not formal
        else "not_comparable"
        if comparison["status"] == "not_comparable"
        else "descriptive_only",
        "timing": {
            "wall": latency_stats(wall, expected=len(raw_trials)),
            "judge_wall": latency_stats(judge_walls, expected=len(judge_walls)),
            "judge_model": latency_stats(judge_intervals, expected=len(judge_intervals)),
            **{k: latency_stats(v, expected=len(v)) for k, v in intervals.items()},
            "note": "tool/retrieval/selection are nested in target wall; do not sum nested intervals",
        },
        "cost": cost_report(requests, prices),
        "performance_groups": performance_groups(resource_trials, requests, judge_events, prices),
        "integrity_errors": integrity,
        "dataset": dataset,
        "judge": judge_progress(root, file_sha256(HOME / "dataset/cases.jsonl"), judge_sha256),
        "limitations": [
            "40 synthetic business tasks, three trials: descriptive small experiment, not production SLA",
            "missing Judge grades are grading_error/pending, never task pass or business fail",
            "unknown prices/usage/internal embedding retries remain unknown; no local character-count billing",
            "no browser/HTTP-SSE/MQ/write-operation evaluation",
            "Candidate changes candidate budget plus section selection together; cannot attribute separately",
        ],
    }


def write_report(report, out: Path):
    targets = ("summary.json", "report.md", "comparison.json", "comparison.md")
    if any((out / x).exists() for x in targets):
        raise FileExistsError("report exists; use a fresh output directory")
    write_new(out / targets[0], json_text(report))
    write_new(out / targets[2], json_text(report["comparison"]))
    main, legacy = report["main"]["counts"], report["legacy"]["counts"]
    lines = [
        "# 企业评测结果（离线读取）",
        "",
        f"报告状态：{report['status']}",
        f"Ground Truth：{report['dataset']['dataset_status']}；accepted={report['dataset']['accepted']}/40。",
        f"Judge：{report['judge']['status']}。",
        "",
        "## 计数与分母",
        "",
        "|范围|planned|attempted|executed|graded|pass|fail|execution_error|grading_error|not_run|",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, counts in (("新40题", main), ("原4题回归", legacy)):
        lines.append(
            "|"
            + name
            + "|"
            + "|".join(
                str(counts[k]) for k in ("planned", "attempted", "executed", "graded", *STATUSES)
            )
            + "|"
        )
    lines += [
        "",
        "业务通过率=pass/(pass+fail)，执行错误率=execution_error/attempted，评分覆盖率=graded/executed；分母0为null。",
        "",
        f"优化结论：{report['optimization_conclusion']}。没有可比数据不能判断dev/holdout是否改善、退化或值得扩大实验。",
        "",
        "## 分类、逐题、检索、时长与成本",
        "",
        "完整数据及每条证据路径见 summary.json；不完整向量不会填 all_3_pass=true。",
        "固定Query检索与Agent自主检索分开保存；边界空证据相关性指标为null。",
        "时长/Token/成本均带n/coverage，缺失值不是0；工具/检索/选择耗时嵌套，不能相加。",
        "",
        "```json",
        json.dumps(
            {"timing": report["timing"], "cost": report["cost"]}, ensure_ascii=False, indent=2
        ),
        "```",
        "",
        "分策略/划分/场景与额外调用的资源明细见 summary.json 的 performance_groups；冒烟不混入正式时长分布。",
        "",
        "## 改善、退化与无法比较",
        "",
        "见comparison.json / comparison.md，失败记录和不可比项均保留。",
        "",
        "## 限制",
        "",
        *["- " + x for x in report["limitations"]],
    ]
    write_new(out / targets[1], "\n".join(lines) + "\n")
    write_new(
        out / targets[3],
        "# Baseline/Candidate 比较\n\n```json\n"
        + json.dumps(report["comparison"], ensure_ascii=False, indent=2)
        + "\n```\n",
    )
