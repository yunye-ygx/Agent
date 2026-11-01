from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from time import perf_counter
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.business.principal import Principal
from app.chat.agent import build_agent, stream_agent
from app.tools.catalog import TOOL_SPECS
from evaluation.dataset import EvaluationCase, PrincipalSpec
from evaluation.real_case_eval import RUBRIC, build_run_evidence, grade_case_with_judge
from evaluation.real_model_eval import load_default_chat_model

TrialExecutor = Callable[[EvaluationCase, int], Awaitable[dict[str, Any]]]


async def run_experiment(
    *,
    cases: Sequence[EvaluationCase],
    trials_per_case: int,
    experiment_name: str,
    trial_executor: TrialExecutor,
    output_path: Path,
) -> list[dict[str, Any]]:
    if trials_per_case < 1:
        raise ValueError("trials_per_case 必须大于等于 1")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    with output_path.open("w", encoding="utf-8") as output:
        for case in cases:
            for trial_index in range(1, trials_per_case + 1):
                base = {
                    "experiment_name": experiment_name,
                    "case_id": case.case_id,
                    "category": case.category,
                    "trial_index": trial_index,
                }
                try:
                    result = await trial_executor(case, trial_index)
                    record = {**base, **result}
                except Exception as exc:
                    record = {
                        **base,
                        "grade": {
                            "passed": False,
                            "score": 0,
                            "max_score": 100,
                            "criteria": [],
                        },
                        "latency_ms": 0.0,
                        "error": {
                            "type": type(exc).__name__,
                            "message": str(exc),
                        },
                    }
                records.append(record)
                output.write(json.dumps(record, ensure_ascii=False) + "\n")
                output.flush()
    return records


async def run_real_trial(
    *,
    case: EvaluationCase,
    model,
    model_metadata: dict[str, Any],
    prompt_variant: str,
    extra_system_prompt: str | None,
) -> dict[str, Any]:
    execution = await execute_real_agent(
        user_input=case.input,
        principal_spec=case.principal,
        model=model,
        model_metadata=model_metadata,
        prompt_variant=prompt_variant,
        extra_system_prompt=extra_system_prompt,
    )
    trace = execution["trace"]
    outcome = execution["outcome"]
    grade = await grade_case_with_judge(
        case=case,
        trace=trace,
        outcome=outcome,
        judge_model=model,
    )
    return {
        "task": case.model_dump(mode="json"),
        **execution,
        "rubric": RUBRIC,
        "grade": grade,
        "judge": {"type": "llm_as_judge", "model": "same_as_agent"},
    }


async def execute_real_agent(
    *,
    user_input: str,
    principal_spec: PrincipalSpec,
    model,
    model_metadata: dict[str, Any],
    prompt_variant: str,
    extra_system_prompt: str | None,
) -> dict[str, Any]:
    """Execute the project Agent once and return evidence without grading it."""
    principal = Principal.for_user(**principal_spec.model_dump())
    agent = build_agent(model, principal, specs=TOOL_SPECS)
    messages = []
    if extra_system_prompt:
        messages.append(SystemMessage(content=extra_system_prompt))
    messages.append(HumanMessage(content=user_input))

    started = perf_counter()
    events = [event async for event in stream_agent(agent, messages)]
    trace, outcome = build_run_evidence(events)
    return {
        "trace": trace,
        "outcome": outcome,
        "model": model_metadata,
        "prompt_variant": prompt_variant,
        "latency_ms": round((perf_counter() - started) * 1000, 2),
    }


async def run_real_experiment(
    *,
    cases: Sequence[EvaluationCase],
    trials_per_case: int,
    experiment_name: str,
    output_path: Path,
    prompt_variant: str = "baseline",
    extra_system_prompt: str | None = None,
    model_loader=load_default_chat_model,
) -> list[dict[str, Any]]:
    model, model_metadata = await model_loader()

    async def execute(case: EvaluationCase, trial_index: int):
        return await run_real_trial(
            case=case,
            model=model,
            model_metadata=model_metadata,
            prompt_variant=prompt_variant,
            extra_system_prompt=extra_system_prompt,
        )

    return await run_experiment(
        cases=cases,
        trials_per_case=trials_per_case,
        experiment_name=experiment_name,
        trial_executor=execute,
        output_path=output_path,
    )
